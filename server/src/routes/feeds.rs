//! Imports saved feeds into the same evidence store as individual snapshots.

use std::sync::Arc;

use axum::{
    Extension, Json,
    extract::{Path, State},
    http::StatusCode,
};
use extraction::{
    DocumentVersion, Extraction, Extractor,
    feeds::{
        FeedEntry, FeedError, FeedField, FeedKind, FeedLink, FeedRetention, ParsedFeed, feed_base,
        parse_feed, parse_hacker_news_rss,
    },
    hacker_news::parse_front_page,
};
use serde::{Deserialize, Serialize};
use sqlx::SqlitePool;
use uuid::Uuid;

use crate::{
    db,
    error::AppError,
    live::{AcquisitionTrace, CapturedTitles, Channel, HackerNews},
    retention::Deadline,
};

use super::documents::persist_document;

const MAX_CANDIDATES_PER_IMPORT: usize = 5_000;

#[derive(Debug, Deserialize)]
pub(crate) struct FeedImportRequest {
    source_id: String,
    content: String,
    base_url: Option<String>,
    #[serde(default)]
    retention: FeedRetention,
    retain_until: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct HackerNewsImportRequest {}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) struct FeedImport {
    attempt_id: String,
    source_id: String,
    base_url: Option<String>,
    retention: FeedRetention,
    disposition: String,
    reason: Option<String>,
    kind: Option<FeedKind>,
    feed_sha256: Option<String>,
    entries_seen: usize,
    entries_truncated: bool,
    pagination: Vec<FeedLink>,
    entries: Vec<EntryReceipt>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    acquisition: Option<AcquisitionTrace>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    retain_until_unix: Option<i64>,
}

#[derive(Debug, Deserialize, Serialize)]
struct EntryReceipt {
    position: usize,
    item_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    item_id_locator: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    title_locator: Option<String>,
    published_at: Option<String>,
    updated_at: Option<String>,
    links: Vec<FeedLink>,
    fields: Vec<FieldReceipt>,
    fields_omitted: Vec<FeedField>,
}

#[derive(Debug, Deserialize, Serialize)]
struct FieldReceipt {
    locator: FeedField,
    document_version_id: String,
    candidates_stored: usize,
    candidates_truncated: bool,
}

impl FeedImport {
    fn new(source_id: String, base_url: Option<String>, retention: FeedRetention) -> Self {
        Self {
            attempt_id: Uuid::new_v4().to_string(),
            source_id,
            base_url,
            retention,
            disposition: "skipped".to_owned(),
            reason: None,
            kind: None,
            feed_sha256: None,
            entries_seen: 0,
            entries_truncated: false,
            pagination: Vec::new(),
            entries: Vec::new(),
            acquisition: None,
            retain_until_unix: None,
        }
    }

    fn expire(&mut self) {
        self.disposition = "skipped".to_owned();
        self.reason = Some("retention_expired".to_owned());
        self.retention = FeedRetention::MetadataOnly;
        self.feed_sha256 = None;
        self.pagination.clear();
        self.entries.clear();
    }

    fn prepare(
        mut self,
        feed: Result<ParsedFeed, FeedError>,
    ) -> Result<(Self, Vec<(DocumentVersion, Extraction)>), AppError> {
        let feed = match feed {
            Ok(feed) => feed,
            Err(error) => {
                self.reason = Some(error.code().to_owned());
                return Ok((self, Vec::new()));
            }
        };
        self.kind = Some(feed.kind);
        self.feed_sha256 = feed.feed_sha256;
        self.entries_seen = feed.entries_seen;
        self.pagination = feed.pagination;
        if self.retention == FeedRetention::MetadataOnly {
            self.reason = Some("metadata_only".to_owned());
            return Ok((self, Vec::new()));
        }
        self.entries_truncated = feed.entries_truncated;
        self.prepare_entries(feed.entries)
    }

    fn prepare_entries(
        mut self,
        entries: Vec<FeedEntry>,
    ) -> Result<(Self, Vec<(DocumentVersion, Extraction)>), AppError> {
        let extractor = Extractor::new().map_err(|_| AppError::Internal)?;
        let mut remaining = MAX_CANDIDATES_PER_IMPORT;
        let mut documents = Vec::new();
        let deadline = Deadline(self.retain_until_unix);
        for entry in entries {
            let mut fields = Vec::new();
            let mut fields_omitted = Vec::new();
            for (locator, mut document) in entry.fields {
                if let Some(limit) = deadline.0 {
                    document = document.with_retention_deadline(limit);
                }
                let extraction = extractor
                    .extract(&document)
                    .map_err(|_| AppError::Internal)?;
                if extraction.candidates.len() > remaining {
                    fields_omitted.push(locator);
                    continue;
                }
                remaining -= extraction.candidates.len();
                fields.push(FieldReceipt {
                    locator,
                    document_version_id: document.id().to_owned(),
                    candidates_stored: extraction.candidates.len(),
                    candidates_truncated: extraction.truncated,
                });
                documents.push((document, extraction));
            }
            self.entries.push(EntryReceipt {
                position: entry.position,
                item_id: entry.item_id,
                item_id_locator: entry.item_id_locator.map(str::to_owned),
                title_locator: entry.title_locator,
                published_at: entry.published_at,
                updated_at: entry.updated_at,
                links: entry.links,
                fields,
                fields_omitted,
            });
        }
        if !documents.is_empty() {
            self.disposition = "accepted".to_owned();
        } else {
            self.reason = Some(
                if self.entries_seen == 0 {
                    "no_feed_entries"
                } else {
                    "no_usable_feed_fields"
                }
                .to_owned(),
            );
        }
        Ok((self, documents))
    }
}

pub(crate) async fn import(
    State(pool): State<SqlitePool>,
    Json(request): Json<FeedImportRequest>,
) -> Result<(StatusCode, Json<FeedImport>), AppError> {
    let source_id = request.source_id.trim().to_owned();
    if source_id.is_empty() || source_id.len() > 512 || source_id.chars().any(char::is_control) {
        return Err(AppError::BadRequest(
            "source_id must be 1 to 512 bytes without control characters",
        ));
    }
    let base_url = request
        .base_url
        .as_deref()
        .map(feed_base)
        .transpose()
        .map_err(|_| {
            AppError::BadRequest("base_url must be an HTTP(S) URL without a query or credentials")
        })?;

    let deadline = Deadline::parse(request.retain_until.as_deref())?;
    let (receipt, documents) = tokio::task::spawn_blocking(move || {
        let mut receipt = FeedImport::new(source_id, base_url, request.retention);
        receipt.retain_until_unix = deadline.0;
        if deadline.expired() {
            receipt.expire();
            return Ok((receipt, Vec::new()));
        }
        let feed = parse_feed(
            &receipt.source_id,
            &request.content,
            receipt.base_url.as_deref(),
            request.retention,
        );
        receipt.prepare(feed)
    })
    .await
    .map_err(|_| AppError::Internal)??;

    persist_import(&pool, receipt, documents).await
}

pub(crate) async fn import_hacker_news(
    State(pool): State<SqlitePool>,
    Extension(source): Extension<Arc<HackerNews>>,
    Path(channel): Path<Channel>,
    Json(_): Json<HackerNewsImportRequest>,
) -> Result<(StatusCode, Json<FeedImport>), AppError> {
    tokio::spawn(import_live(pool, source, channel))
        .await
        .map_err(|_| AppError::Internal)?
}

async fn import_live(
    pool: SqlitePool,
    source: Arc<HackerNews>,
    channel: Channel,
) -> Result<(StatusCode, Json<FeedImport>), AppError> {
    let capture = source.capture(&pool, channel).await?;
    let mut receipt = FeedImport::new(
        channel.url().to_owned(),
        Some(channel.url().to_owned()),
        FeedRetention::TitleOnly,
    );
    receipt.acquisition = Some(capture.trace);
    let (receipt, documents) = if let Some(content) = capture.content {
        tokio::task::spawn_blocking(move || match (channel, content) {
            (Channel::Rss, CapturedTitles::Body(body)) => {
                receipt.prepare(parse_hacker_news_rss(&body))
            }
            (Channel::Page, CapturedTitles::Body(body)) => match parse_front_page(&body, 31) {
                Ok(mut entries) => {
                    receipt.entries_seen = entries.len();
                    receipt.entries_truncated = entries.len() > 30;
                    entries.truncate(30);
                    receipt.prepare_entries(entries)
                }
                Err(reason) => {
                    receipt.reason = Some(reason.to_owned());
                    Ok((receipt, Vec::new()))
                }
            },
            (
                Channel::Api,
                CapturedTitles::Api {
                    entries,
                    items_inspected,
                    limited,
                    stop_reason,
                },
            ) => {
                receipt.entries_seen = items_inspected;
                receipt.entries_truncated = limited;
                receipt.reason = stop_reason.map(str::to_owned);
                receipt.prepare_entries(entries)
            }
            _ => Err(AppError::Internal),
        })
        .await
        .map_err(|_| AppError::Internal)??
    } else {
        receipt.disposition = capture.disposition.to_owned();
        receipt.reason = capture.reason.map(str::to_owned);
        (receipt, Vec::new())
    };
    persist_import(&pool, receipt, documents).await
}

async fn persist_import(
    pool: &SqlitePool,
    mut receipt: FeedImport,
    mut documents: Vec<(DocumentVersion, Extraction)>,
) -> Result<(StatusCode, Json<FeedImport>), AppError> {
    let mut tx = pool.begin_with("BEGIN IMMEDIATE").await?;
    let deadline = Deadline(receipt.retain_until_unix);
    let expired_at_start = deadline.expired();
    if expired_at_start {
        receipt.expire();
        documents.clear();
    }
    let receipt_json = serde_json::to_string(&receipt).map_err(|_| AppError::Internal)?;
    sqlx::query(
        "INSERT INTO acquisition_attempts (id, source_id, format, disposition, reason, metadata_only, retain_until_unix) \
         VALUES (?, ?, 'feed', ?, ?, ?, ?)",
    )
    .bind(&receipt.attempt_id)
    .bind(&receipt.source_id)
    .bind(&receipt.disposition)
    .bind(&receipt.reason)
    .bind(receipt.retention == FeedRetention::MetadataOnly)
    .bind(deadline.0)
    .execute(&mut *tx)
    .await?;
    for (document, extraction) in documents {
        persist_document(&mut tx, &document, &extraction, deadline).await?;
    }
    sqlx::query("INSERT INTO feed_imports (attempt_id, receipt_json) VALUES (?, ?)")
        .bind(&receipt.attempt_id)
        .bind(&receipt_json)
        .execute(&mut *tx)
        .await?;
    for entry in &receipt.entries {
        for field in &entry.fields {
            sqlx::query(
                "INSERT INTO feed_document_locations (attempt_id, document_version_id, entry_position, locator) \
                 VALUES (?, ?, ?, ?)",
            )
            .bind(&receipt.attempt_id)
            .bind(&field.document_version_id)
            .bind(i64::try_from(entry.position).map_err(|_| AppError::Internal)?)
            .bind(field.locator.as_str())
            .execute(&mut *tx)
            .await?;
        }
    }
    if deadline.expired() && !expired_at_start {
        db::purge_in(&mut tx).await?;
    }
    tx.commit().await?;
    if deadline.expired() {
        receipt.expire();
    }
    Ok((StatusCode::CREATED, Json(receipt)))
}

pub(crate) async fn get(
    State(pool): State<SqlitePool>,
    Path(id): Path<String>,
) -> Result<Json<FeedImport>, AppError> {
    let receipt: String =
        sqlx::query_scalar("SELECT receipt_json FROM feed_imports WHERE attempt_id = ?")
            .bind(id)
            .fetch_optional(&pool)
            .await?
            .ok_or(AppError::NotFound)?;
    let mut receipt: FeedImport = serde_json::from_str(&receipt).map_err(|_| AppError::Internal)?;
    if Deadline(receipt.retain_until_unix).expired() {
        receipt.expire();
    }
    Ok(Json(receipt))
}
