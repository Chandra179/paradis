//! Document extraction, listing, detail inspection, and evidence review endpoints.

use std::collections::{BTreeMap, HashMap, HashSet};

use axum::{
    Json,
    extract::{Path, State},
    http::StatusCode,
};
use extraction::{
    ArgumentEvidence, CandidateValue, DocumentVersion, Extraction, Extractor, InputFormat,
    PageDecision, PageScreening,
};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sqlx::{FromRow, SqliteConnection, SqlitePool};
use uuid::Uuid;

use crate::{db, error::AppError, retention::Deadline};

use super::reporting::{self, LineageReview, ReportingRevision, ReportingStatus};

const MAX_PAYLOAD_BYTES: usize = 2 * 1024 * 1024;

/// Request payload for `POST /documents/extract`.
#[derive(Debug, Deserialize)]
pub struct ExtractRequest {
    /// Stable source identifier.
    pub source_id: String,
    /// Input format: `"html"`, `"html_body"`, or `"text"`.
    pub format: String,
    /// UTF-8 snapshot content.
    pub content: String,
    /// When true, withhold normalized text and candidates from storage and response.
    #[serde(default)]
    pub metadata_only: bool,
    /// Optional declaration for an original report, a copy, or a correction.
    pub reporting: Option<ReportingRevision>,
    /// Optional RFC 3339 deadline for content retention.
    pub retain_until: Option<String>,
}

/// Stored or returned acquisition attempt record.
#[derive(Debug, Serialize)]
pub struct AttemptSummary {
    /// Attempt UUID.
    pub id: String,
    /// Source identifier.
    pub source_id: String,
    /// Input format string.
    pub format: String,
    /// Disposition (`accepted`, `skipped`, `uncertain`).
    pub disposition: String,
    /// Optional withholding reason.
    pub reason: Option<String>,
    /// Linked document version ID when accepted and retained.
    pub document_version_id: Option<String>,
    /// Page screening output when available.
    pub page_screening: Option<Value>,
    /// Local HTML metadata when available.
    pub metadata: Option<Value>,
    /// Whether retention was restricted to metadata only.
    pub metadata_only: bool,
    /// UTC creation timestamp.
    pub created_at: String,
    /// Content retention deadline in Unix seconds, when configured.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub retain_until_unix: Option<i64>,
}

/// Stored document version summary for list views.
#[derive(Debug, Serialize, FromRow)]
pub struct DocumentSummary {
    /// Document version ID (SHA-256).
    pub id: String,
    /// Source identifier.
    pub source_id: String,
    /// Normalizer version identifier.
    pub normalizer_version: String,
    /// Normalized text digest.
    pub normalized_text_sha256: String,
    /// UTC creation timestamp.
    pub created_at: String,
    /// Content retention deadline in Unix seconds, when configured.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub retain_until_unix: Option<i64>,
    /// Number of stored candidates.
    pub candidate_count: i64,
}

/// Stored candidate row returned by the API.
#[derive(Debug, Serialize)]
pub struct StoredCandidate {
    /// Candidate UUID.
    pub id: String,
    /// Extractor version.
    pub extractor_version: String,
    /// Rule identifier.
    pub rule_id: String,
    /// Candidate kind (`date`, `quantity`, `quantity_range`, `relationship`).
    pub kind: String,
    /// Parsed structured value.
    pub value: Value,
    /// Inclusive UTF-8 start byte.
    pub start_byte: i64,
    /// Exclusive UTF-8 end byte.
    pub end_byte: i64,
    /// Exact evidence quote.
    pub quote: String,
    /// Optional argument spans for relationships.
    pub argument_evidence: Option<Value>,
}

/// Full document detail response.
#[derive(Debug, Serialize)]
pub struct DocumentDetail {
    /// Document version ID.
    pub id: String,
    /// Source identifier.
    pub source_id: String,
    /// Normalizer version.
    pub normalizer_version: String,
    /// Raw payload SHA-256.
    pub payload_sha256: String,
    /// Normalized text SHA-256.
    pub normalized_text_sha256: String,
    /// Normalized text.
    pub normalized_text: String,
    /// UTC creation timestamp.
    pub created_at: String,
    /// Content retention deadline in Unix seconds, when configured.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub retain_until_unix: Option<i64>,
    /// Local HTML metadata from the linked attempt, when available.
    pub metadata: Option<Value>,
    /// Declared reporting revision and whether it has been superseded.
    pub reporting: Option<ReportingStatus>,
    /// Recent saved feed captures that observed this exact field version.
    pub feed_locations: Vec<FeedLocation>,
    /// Candidates in document order, including earlier extractor versions.
    pub candidates: Vec<StoredCandidate>,
}

/// Locator for a versioned document field within a saved feed import.
#[derive(Debug, Serialize, FromRow)]
pub struct FeedLocation {
    /// Feed acquisition attempt with the saved receipt.
    pub attempt_id: String,
    /// One-based position of the item in that capture.
    pub entry_position: i64,
    /// Title, summary, or content field.
    pub locator: String,
}

/// Response for `POST /documents/extract`.
#[derive(Debug, Serialize)]
pub struct ExtractResponse {
    /// Recorded attempt disposition.
    pub attempt: AttemptSummary,
    /// Stored document detail with the candidates produced by this extraction.
    pub document: Option<DocumentDetail>,
}

/// Selection item for `POST /reviews`.
#[derive(Debug, Deserialize)]
pub struct ReviewSelection {
    /// Document version ID.
    pub document_version_id: String,
    /// Exact evidence quote.
    pub quote: String,
    /// Optional UTF-8 start byte to disambiguate repeated quotes.
    pub start_byte: Option<usize>,
    /// Extraction method and rule to select a typed candidate at the quote.
    pub method: Option<CandidateMethod>,
    /// Optional reviewer assessment of this passage for the question.
    pub assessment: Option<EvidenceAssessment>,
}

/// The reviewer's assessment, separate from mechanical quote verification.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceAssessment {
    /// The reviewer selected the passage as support for its reported value.
    #[default]
    Supports,
    /// The passage refers to a different subject than the review question.
    DifferentSubject,
    /// The passage has too little context to assess support.
    InsufficientContext,
}

/// Identifies the extraction method behind a selected candidate.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Deserialize, Serialize)]
pub struct CandidateMethod {
    /// Version of the extractor that emitted the candidate.
    pub extractor_version: String,
    /// Identifier of the extraction rule.
    pub rule_id: String,
}

/// Typed interpretation of a verified span, retained with the review.
#[derive(Debug, Deserialize, Serialize)]
pub struct ReviewedCandidate {
    /// The selected date, quantity, quantity range, or relationship.
    pub value: CandidateValue,
    /// The extraction method that produced it.
    pub method: CandidateMethod,
    /// Field-level spans, when the method supplies them.
    pub argument_evidence: Option<ArgumentEvidence>,
}

/// Document digests used to identify shared content in an evidence review.
#[derive(Debug, Deserialize, Serialize)]
pub struct ReviewContentHashes {
    /// SHA-256 digest of the bytes supplied to normalization.
    pub payload_sha256: String,
    /// SHA-256 digest of the exact normalized text.
    pub normalized_text_sha256: String,
}

/// Request payload for `POST /reviews`.
#[derive(Debug, Deserialize)]
pub struct ReviewRequest {
    /// Review question.
    pub question: String,
    /// Selected evidence quotes to verify and tally.
    pub selections: Vec<ReviewSelection>,
}

/// Verified item in `POST /reviews` and `GET /reviews`.
#[derive(Debug, Deserialize, Serialize)]
pub struct VerifiedSelection {
    /// Document version ID.
    pub document_version_id: String,
    /// Source ID.
    pub source_id: String,
    /// Verified quote.
    pub quote: String,
    /// Verified start byte.
    pub start_byte: usize,
    /// Verified end byte.
    pub end_byte: usize,
    /// Assessment recorded by the reviewer, when supplied.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub assessment: Option<EvidenceAssessment>,
    /// Selected typed candidate, if a method was supplied.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub candidate: Option<ReviewedCandidate>,
    /// Reporting status at the time the review was saved.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub reporting: Option<ReportingStatus>,
    /// The exact content digests used for a typed candidate's support calculation.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub content_hashes: Option<ReviewContentHashes>,
}

/// Persisted response for `POST /reviews` and `GET /reviews`.
#[derive(Debug, Serialize)]
pub struct ReviewResponse {
    /// Review UUID.
    pub id: String,
    /// Review question.
    pub question: String,
    /// Number of verified selections.
    pub total_verified: usize,
    /// Number of distinct submitted sources per supporting quote.
    pub tallies: BTreeMap<String, usize>,
    /// Current typed values grouped by declared reporting lineage.
    pub lineage_review: Option<LineageReview>,
    /// Verified selection details.
    pub verified: Vec<VerifiedSelection>,
    /// Selection failures or ambiguous quotes.
    pub unresolved: Vec<String>,
    /// UTC creation timestamp.
    pub created_at: String,
    /// Content retention deadline in Unix seconds, when configured.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub retain_until_unix: Option<i64>,
    /// Whether the review was redacted after its evidence expired.
    pub retention_expired: bool,
}

#[derive(FromRow)]
struct DocumentRow {
    id: String,
    source_id: String,
    normalizer_version: String,
    payload_sha256: String,
    normalized_text_sha256: String,
    normalized_text: String,
    created_at: String,
    retain_until_unix: Option<i64>,
}

#[derive(FromRow)]
struct CandidateRow {
    id: String,
    extractor_version: String,
    rule_id: String,
    kind: String,
    value_json: String,
    start_byte: i64,
    end_byte: i64,
    quote: String,
    argument_evidence_json: Option<String>,
}

#[derive(FromRow)]
struct AttemptRow {
    id: String,
    source_id: String,
    format: String,
    disposition: String,
    reason: Option<String>,
    document_version_id: Option<String>,
    page_screening_json: Option<String>,
    metadata_json: Option<String>,
    metadata_only: i64,
    created_at: String,
    retain_until_unix: Option<i64>,
}

#[derive(FromRow)]
struct ReviewRow {
    id: String,
    question: String,
    total_verified: i64,
    tallies_json: String,
    verified_json: String,
    unresolved_json: String,
    lineage_review_json: Option<String>,
    created_at: String,
    retain_until_unix: Option<i64>,
    retention_expired: bool,
}

fn parse_optional_json(raw: Option<&str>) -> Result<Option<Value>, AppError> {
    raw.map(serde_json::from_str)
        .transpose()
        .map_err(|_| AppError::Internal)
}

/// Extracts and persists a saved UTF-8 snapshot respecting `metadata_only`.
pub async fn extract(
    State(pool): State<SqlitePool>,
    Json(payload): Json<ExtractRequest>,
) -> Result<(StatusCode, Json<ExtractResponse>), AppError> {
    let source_id = payload.source_id.trim().to_owned();
    if source_id.is_empty() {
        return Err(AppError::BadRequest("source_id is required"));
    }
    if payload.content.len() > MAX_PAYLOAD_BYTES {
        return Err(AppError::BadRequest("content exceeds 2 MiB limit"));
    }
    if let Some(reporting) = &payload.reporting {
        reporting.validate()?;
    }
    let format = match payload.format.as_str() {
        "html" => InputFormat::Html,
        "html_body" => InputFormat::HtmlBody,
        "text" => InputFormat::Text,
        _ => return Err(AppError::BadRequest("unsupported format")),
    };

    let deadline = Deadline::parse(payload.retain_until.as_deref())?;
    let content = payload.content;
    let metadata_only = payload.metadata_only;
    let source_id_task = source_id.clone();
    let (inspection, extraction) = tokio::task::spawn_blocking(move || {
        if deadline.expired() {
            return Ok::<_, AppError>((None, None));
        }
        let mut inspection = format
            .inspect(&source_id_task, &content)
            .map_err(|_| AppError::BadRequest("invalid input content"))?;
        if let Some(limit) = deadline.0 {
            inspection.document = inspection
                .document
                .map(|document| document.with_retention_deadline(limit));
        }
        let extraction = if !metadata_only
            && let Some(doc) = inspection.document.as_ref()
            && !matches!(
                inspection
                    .page_screening
                    .as_ref()
                    .map(PageScreening::decision),
                Some(PageDecision::Skipped(_) | PageDecision::Uncertain(_))
            ) {
            let extractor = Extractor::new().map_err(|_| AppError::Internal)?;
            Some(extractor.extract(doc).map_err(|_| AppError::Internal)?)
        } else {
            None
        };
        Ok::<_, AppError>((Some(inspection), extraction))
    })
    .await
    .map_err(|_| AppError::Internal)??;

    let mut tx = pool.begin_with("BEGIN IMMEDIATE").await?;
    let inspection = inspection.filter(|_| !deadline.expired());
    let page_screening = inspection
        .as_ref()
        .and_then(|value| value.page_screening.as_ref());
    let document = inspection
        .as_ref()
        .and_then(|value| value.document.as_ref());
    let screening_json = page_screening
        .map(serde_json::to_value)
        .transpose()
        .map_err(|_| AppError::Internal)?;
    let metadata_json = inspection
        .as_ref()
        .and_then(|value| value.metadata.as_ref())
        .map(serde_json::to_value)
        .transpose()
        .map_err(|_| AppError::Internal)?;

    let retention_expired = inspection.is_none();
    let (disposition, reason) = if retention_expired {
        ("skipped", Some("retention_expired"))
    } else {
        decide_disposition(page_screening, document.is_some(), metadata_only)
    };
    let metadata_only = metadata_only || retention_expired;

    let attempt_id = Uuid::new_v4().to_string();
    let mut stored_doc: Option<DocumentDetail> = None;
    let mut doc_id_for_attempt: Option<String> = None;
    if disposition == "accepted"
        && !metadata_only
        && let (Some(doc), Some(extraction)) = (document, extraction.as_ref())
    {
        let doc_id = doc.id().to_owned();
        doc_id_for_attempt = Some(doc_id.clone());

        let stored_candidates = persist_document(&mut tx, doc, extraction, deadline).await?;
        if let Some(reporting) = &payload.reporting {
            reporting.attach(&mut tx, &doc_id).await?;
        }
        let reporting = reporting::status(&mut tx, &doc_id).await?;

        let created_at: String =
            sqlx::query_scalar("SELECT created_at FROM document_versions WHERE id = ?")
                .bind(&doc_id)
                .fetch_one(&mut *tx)
                .await?;

        stored_doc = Some(DocumentDetail {
            id: doc_id,
            source_id: doc.source_id().to_owned(),
            normalizer_version: doc.normalizer_version().to_owned(),
            payload_sha256: doc.payload_sha256().to_owned(),
            normalized_text_sha256: doc.normalized_text_sha256().to_owned(),
            normalized_text: doc.text().to_owned(),
            created_at,
            metadata: metadata_json.clone(),
            retain_until_unix: deadline.0,
            reporting,
            feed_locations: Vec::new(),
            candidates: stored_candidates,
        });
    }

    let screening_text = screening_json
        .as_ref()
        .map(serde_json::to_string)
        .transpose()
        .map_err(|_| AppError::Internal)?;
    let metadata_text = metadata_json
        .as_ref()
        .map(serde_json::to_string)
        .transpose()
        .map_err(|_| AppError::Internal)?;

    sqlx::query(
        "INSERT INTO acquisition_attempts \
         (id, source_id, format, disposition, reason, document_version_id, page_screening_json, metadata_json, metadata_only, retain_until_unix) \
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&attempt_id)
    .bind(&source_id)
    .bind(&payload.format)
    .bind(disposition)
    .bind(reason)
    .bind(&doc_id_for_attempt)
    .bind(&screening_text)
    .bind(&metadata_text)
    .bind(i64::from(metadata_only))
    .bind(deadline.0)
    .execute(&mut *tx)
    .await?;

    let attempt_created_at: String =
        sqlx::query_scalar("SELECT created_at FROM acquisition_attempts WHERE id = ?")
            .bind(&attempt_id)
            .fetch_one(&mut *tx)
            .await?;
    if deadline.expired() && !retention_expired {
        db::purge_in(&mut tx).await?;
    }
    tx.commit().await?;
    let mut attempt = AttemptSummary {
        id: attempt_id,
        source_id,
        format: payload.format,
        disposition: disposition.to_owned(),
        reason: reason.map(str::to_owned),
        document_version_id: doc_id_for_attempt,
        page_screening: screening_json,
        metadata: metadata_json,
        metadata_only,
        created_at: attempt_created_at,
        retain_until_unix: deadline.0,
    };
    if deadline.expired() {
        attempt.expire();
        stored_doc = None;
    }
    Ok((
        StatusCode::CREATED,
        Json(ExtractResponse {
            attempt,
            document: stored_doc,
        }),
    ))
}

impl AttemptSummary {
    fn expire(&mut self) {
        self.disposition = "skipped".to_owned();
        self.reason = Some("retention_expired".to_owned());
        self.document_version_id = None;
        self.page_screening = None;
        self.metadata = None;
        self.metadata_only = true;
    }
}

pub(super) async fn persist_document(
    conn: &mut SqliteConnection,
    doc: &DocumentVersion,
    extraction: &Extraction,
    deadline: Deadline,
) -> Result<Vec<StoredCandidate>, AppError> {
    sqlx::query(
        "INSERT OR IGNORE INTO document_versions \
         (id, source_id, normalizer_version, payload_sha256, normalized_text_sha256, normalized_text, retain_until_unix) \
         VALUES (?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(doc.id())
    .bind(doc.source_id())
    .bind(doc.normalizer_version())
    .bind(doc.payload_sha256())
    .bind(doc.normalized_text_sha256())
    .bind(doc.text())
    .bind(deadline.0)
    .execute(&mut *conn)
    .await?;

    let mut stored_candidates = Vec::with_capacity(extraction.candidates.len());
    for candidate in &extraction.candidates {
        let cid = Uuid::new_v4().to_string();
        let kind = match &candidate.value {
            CandidateValue::Date { .. } => "date",
            CandidateValue::Quantity { .. } => "quantity",
            CandidateValue::QuantityRange { .. } => "quantity_range",
            CandidateValue::Relationship { .. } => "relationship",
        };
        let value = serde_json::to_value(&candidate.value).map_err(|_| AppError::Internal)?;
        let value_json = serde_json::to_string(&value).map_err(|_| AppError::Internal)?;
        let arg_value = candidate
            .argument_evidence
            .as_ref()
            .map(serde_json::to_value)
            .transpose()
            .map_err(|_| AppError::Internal)?;
        let arg_json = arg_value
            .as_ref()
            .map(serde_json::to_string)
            .transpose()
            .map_err(|_| AppError::Internal)?;
        let start_byte =
            i64::try_from(candidate.evidence.start_byte()).map_err(|_| AppError::Internal)?;
        let end_byte =
            i64::try_from(candidate.evidence.end_byte()).map_err(|_| AppError::Internal)?;

        // A replay can reuse an earlier candidate ID only when its evidence and
        // interpretation agree. A change in interpretation needs a new method version.
        let cid = sqlx::query_scalar(
            "INSERT INTO candidates \
             (id, document_version_id, extractor_version, rule_id, kind, value_json, start_byte, end_byte, quote, argument_evidence_json) \
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) \
             ON CONFLICT (document_version_id, start_byte, end_byte, extractor_version, rule_id) \
             DO UPDATE SET id = candidates.id \
             WHERE candidates.kind = excluded.kind AND candidates.value_json = excluded.value_json \
               AND candidates.quote = excluded.quote \
               AND candidates.argument_evidence_json IS excluded.argument_evidence_json \
             RETURNING id",
        )
        .bind(&cid)
        .bind(doc.id())
        .bind(candidate.extractor_version)
        .bind(candidate.rule_id)
        .bind(kind)
        .bind(&value_json)
        .bind(start_byte)
        .bind(end_byte)
        .bind(candidate.evidence.quote())
        .bind(&arg_json)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or_else(|| {
            eprintln!(
                "candidate interpretation changed for extractor {} and rule {}",
                candidate.extractor_version, candidate.rule_id
            );
            AppError::Internal
        })?;

        stored_candidates.push(StoredCandidate {
            id: cid,
            extractor_version: candidate.extractor_version.to_owned(),
            rule_id: candidate.rule_id.to_owned(),
            kind: kind.to_owned(),
            value,
            start_byte,
            end_byte,
            quote: candidate.evidence.quote().to_owned(),
            argument_evidence: arg_value,
        });
    }
    Ok(stored_candidates)
}

/// Lists recent acquisition attempts ordered newest first.
pub async fn list_attempts(
    State(pool): State<SqlitePool>,
) -> Result<Json<Vec<AttemptSummary>>, AppError> {
    let rows = sqlx::query_as::<_, AttemptRow>(
        "SELECT id, source_id, format, disposition, reason, document_version_id, \
         page_screening_json, metadata_json, metadata_only, created_at, retain_until_unix \
         FROM acquisition_attempts \
         ORDER BY created_at DESC, rowid DESC \
         LIMIT 50",
    )
    .fetch_all(&pool)
    .await?;

    let mut attempts = Vec::with_capacity(rows.len());
    for row in rows {
        let expired = Deadline(row.retain_until_unix).expired();
        let mut attempt = AttemptSummary {
            id: row.id,
            source_id: row.source_id,
            format: row.format,
            disposition: row.disposition,
            reason: row.reason,
            document_version_id: row.document_version_id,
            page_screening: if expired {
                None
            } else {
                parse_optional_json(row.page_screening_json.as_deref())?
            },
            metadata: if expired {
                None
            } else {
                parse_optional_json(row.metadata_json.as_deref())?
            },
            metadata_only: row.metadata_only != 0,
            created_at: row.created_at,
            retain_until_unix: row.retain_until_unix,
        };
        if expired {
            attempt.expire();
        }
        attempts.push(attempt);
    }
    Ok(Json(attempts))
}

/// Lists stored document versions ordered newest first.
pub async fn list(State(pool): State<SqlitePool>) -> Result<Json<Vec<DocumentSummary>>, AppError> {
    let rows = sqlx::query_as::<_, DocumentSummary>(
        "SELECT d.id, d.source_id, d.normalizer_version, d.normalized_text_sha256, d.created_at, d.retain_until_unix, \
         COUNT(c.id) AS candidate_count \
         FROM retained_document_versions d \
         LEFT JOIN candidates c ON c.document_version_id = d.id \
         GROUP BY d.id \
         ORDER BY d.created_at DESC, d.id ASC",
    )
    .fetch_all(&pool)
    .await?;
    Ok(Json(
        rows.into_iter()
            .filter(|row| !Deadline(row.retain_until_unix).expired())
            .collect(),
    ))
}

/// Fetches a single stored document version and its candidates.
pub async fn get(
    State(pool): State<SqlitePool>,
    Path(id): Path<String>,
) -> Result<Json<DocumentDetail>, AppError> {
    let row = sqlx::query_as::<_, DocumentRow>(
        "SELECT id, source_id, normalizer_version, payload_sha256, normalized_text_sha256, normalized_text, created_at, retain_until_unix \
         FROM retained_document_versions WHERE id = ?",
    )
    .bind(&id)
    .fetch_optional(&pool)
    .await?
    .ok_or(AppError::NotFound)?;

    let candidate_rows = sqlx::query_as::<_, CandidateRow>(
        "SELECT id, extractor_version, rule_id, kind, value_json, start_byte, end_byte, quote, argument_evidence_json \
         FROM candidates WHERE document_version_id = ? ORDER BY start_byte ASC, end_byte ASC, rowid DESC",
    )
    .bind(&id)
    .fetch_all(&pool)
    .await?;

    let mut candidates = Vec::with_capacity(candidate_rows.len());
    for cand in candidate_rows {
        let value: Value =
            serde_json::from_str(&cand.value_json).map_err(|_| AppError::Internal)?;
        let argument_evidence = cand
            .argument_evidence_json
            .as_deref()
            .map(serde_json::from_str)
            .transpose()
            .map_err(|_| AppError::Internal)?;
        candidates.push(StoredCandidate {
            id: cand.id,
            extractor_version: cand.extractor_version,
            rule_id: cand.rule_id,
            kind: cand.kind,
            value,
            start_byte: cand.start_byte,
            end_byte: cand.end_byte,
            quote: cand.quote,
            argument_evidence,
        });
    }

    let metadata_raw: Option<String> = sqlx::query_scalar(
        "SELECT metadata_json FROM acquisition_attempts \
         WHERE document_version_id = ? AND metadata_json IS NOT NULL \
         ORDER BY created_at DESC, rowid DESC LIMIT 1",
    )
    .bind(&id)
    .fetch_optional(&pool)
    .await?;
    let metadata = parse_optional_json(metadata_raw.as_deref())?;
    let reporting = reporting::status(&mut *pool.acquire().await?, &id).await?;
    let feed_locations = sqlx::query_as(
        "SELECT f.attempt_id, f.entry_position, f.locator FROM feed_document_locations f \
         JOIN acquisition_attempts a ON a.id = f.attempt_id \
         WHERE f.document_version_id = ? \
         ORDER BY a.created_at DESC, a.rowid DESC, f.entry_position ASC LIMIT 20",
    )
    .bind(&id)
    .fetch_all(&pool)
    .await?;

    if Deadline(row.retain_until_unix).expired() {
        return Err(AppError::NotFound);
    }
    Ok(Json(DocumentDetail {
        id: row.id,
        source_id: row.source_id,
        normalizer_version: row.normalizer_version,
        payload_sha256: row.payload_sha256,
        normalized_text_sha256: row.normalized_text_sha256,
        normalized_text: row.normalized_text,
        created_at: row.created_at,
        retain_until_unix: row.retain_until_unix,
        metadata,
        reporting,
        feed_locations,
        candidates,
    }))
}

/// Verifies selected quotes and summarizes typed values by declared reporting lineage.
pub async fn review(
    State(pool): State<SqlitePool>,
    Json(payload): Json<ReviewRequest>,
) -> Result<Json<ReviewResponse>, AppError> {
    if payload.question.trim().is_empty() {
        return Err(AppError::BadRequest("question is required"));
    }

    let mut verified = Vec::new();
    let mut unresolved = Vec::new();
    let mut tallies: BTreeMap<String, usize> = BTreeMap::new();
    let mut seen_sources = HashSet::new();
    let mut assessments = HashMap::new();
    let mut deadline = Deadline::default();
    let mut tx = pool.begin().await?;

    for selection in &payload.selections {
        let limit = sqlx::query_scalar::<_, Option<i64>>(
            "SELECT retain_until_unix FROM document_versions WHERE id = ? \
             UNION ALL SELECT retain_until_unix FROM expired_document_versions WHERE id = ? LIMIT 1",
        )
        .bind(&selection.document_version_id)
        .bind(&selection.document_version_id)
        .fetch_optional(&mut *tx).await?.flatten();
        deadline.restrict_to(limit);
        if deadline.expired() {
            break;
        }
        let row = sqlx::query_as::<_, DocumentRow>(
            "SELECT id, source_id, normalizer_version, payload_sha256, normalized_text_sha256, normalized_text, created_at, retain_until_unix \
             FROM retained_document_versions WHERE id = ?",
        )
        .bind(&selection.document_version_id)
        .fetch_optional(&mut *tx)
        .await?;

        let Some(doc) = row else {
            unresolved.push(format!(
                "{}: document not found",
                selection.document_version_id
            ));
            continue;
        };

        if selection.quote.is_empty() {
            unresolved.push(format!("{}: empty quote", doc.id));
            continue;
        }

        let start = if let Some(offset) = selection.start_byte {
            let end = offset.saturating_add(selection.quote.len());
            if doc.normalized_text.get(offset..end) == Some(selection.quote.as_str()) {
                Some(offset)
            } else {
                None
            }
        } else {
            doc.normalized_text
                .find(&selection.quote)
                .filter(|&offset| {
                    let next = selection.quote.chars().next().map_or(0, char::len_utf8);
                    !doc.normalized_text[offset + next..].contains(&selection.quote)
                })
        };

        let Some(start_byte) = start else {
            unresolved.push(format!(
                "{}: quote missing or ambiguous without start_byte",
                doc.id
            ));
            continue;
        };

        let end_byte = start_byte + selection.quote.len();
        let candidate = if let Some(method) = &selection.method {
            let rows: Vec<(String, Option<String>)> = sqlx::query_as(
                "SELECT value_json, argument_evidence_json FROM candidates \
                 WHERE document_version_id = ? AND start_byte = ? AND end_byte = ? \
                   AND quote = ? AND extractor_version = ? AND rule_id = ? LIMIT 2",
            )
            .bind(&doc.id)
            .bind(i64::try_from(start_byte).map_err(|_| AppError::Internal)?)
            .bind(i64::try_from(end_byte).map_err(|_| AppError::Internal)?)
            .bind(&selection.quote)
            .bind(&method.extractor_version)
            .bind(&method.rule_id)
            .fetch_all(&mut *tx)
            .await?;
            let [(value, arguments)] = rows.as_slice() else {
                unresolved.push(format!(
                    "{}: candidate missing or ambiguous for selected method",
                    doc.id
                ));
                continue;
            };
            let argument_evidence: Option<ArgumentEvidence> = arguments
                .as_deref()
                .map(serde_json::from_str)
                .transpose()
                .map_err(|_| AppError::Internal)?;
            if argument_evidence.as_ref().is_some_and(|args| {
                [&args.subject, &args.predicate, &args.object]
                    .into_iter()
                    .any(|span| {
                        span.start_byte() < start_byte
                            || span.end_byte() > end_byte
                            || !span.resolves(&doc.id, &doc.normalized_text)
                    })
            }) {
                unresolved.push(format!(
                    "{}: candidate argument evidence did not verify",
                    doc.id
                ));
                continue;
            }
            Some(ReviewedCandidate {
                value: serde_json::from_str(value).map_err(|_| AppError::Internal)?,
                method: method.clone(),
                argument_evidence,
            })
        } else {
            None
        };
        let assessment = selection.assessment.unwrap_or_default();
        let identity = (
            selection.document_version_id.as_str(),
            start_byte,
            end_byte,
            selection.method.as_ref(),
        );
        if assessments
            .insert(identity, assessment)
            .is_some_and(|recorded| recorded != assessment)
        {
            return Err(AppError::BadRequest(
                "conflicting assessments for the same selection",
            ));
        }
        let reporting = reporting::status(&mut tx, &doc.id).await?;
        if assessment == EvidenceAssessment::Supports
            && seen_sources.insert((doc.source_id.clone(), selection.quote.clone()))
        {
            *tallies.entry(selection.quote.clone()).or_insert(0) += 1;
        }
        let content_hashes = candidate.as_ref().map(|_| ReviewContentHashes {
            payload_sha256: doc.payload_sha256,
            normalized_text_sha256: doc.normalized_text_sha256,
        });
        verified.push(VerifiedSelection {
            document_version_id: doc.id,
            source_id: doc.source_id,
            quote: selection.quote.clone(),
            start_byte,
            end_byte,
            assessment: selection.assessment,
            candidate,
            reporting,
            content_hashes,
        });
    }
    tx.commit().await?;
    let lineage_review = payload
        .selections
        .iter()
        .any(|item| item.method.is_some())
        .then(|| reporting::summarize(&verified));
    let mut response = ReviewResponse {
        id: Uuid::new_v4().to_string(),
        question: payload.question,
        total_verified: verified.len(),
        tallies,
        lineage_review,
        verified,
        unresolved,
        created_at: String::new(),
        retain_until_unix: deadline.0,
        retention_expired: false,
    };
    let mut tx = pool.begin_with("BEGIN IMMEDIATE").await?;
    if deadline.expired() {
        response.expire();
    }
    let total_verified = i64::try_from(response.total_verified).map_err(|_| AppError::Internal)?;
    let tallies_json = serde_json::to_string(&response.tallies).map_err(|_| AppError::Internal)?;
    let verified_json =
        serde_json::to_string(&response.verified).map_err(|_| AppError::Internal)?;
    let unresolved_json =
        serde_json::to_string(&response.unresolved).map_err(|_| AppError::Internal)?;
    let lineage_review_json = response
        .lineage_review
        .as_ref()
        .map(serde_json::to_string)
        .transpose()
        .map_err(|_| AppError::Internal)?;
    response.created_at = sqlx::query_scalar(
        "INSERT INTO reviews (id, question, total_verified, tallies_json, verified_json, unresolved_json, lineage_review_json, retain_until_unix, retention_expired) \
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING created_at",
    )
    .bind(&response.id)
    .bind(&response.question)
    .bind(total_verified)
    .bind(&tallies_json)
    .bind(&verified_json)
    .bind(&unresolved_json)
    .bind(&lineage_review_json)
    .bind(deadline.0)
    .bind(response.retention_expired)
    .fetch_one(&mut *tx)
    .await?;
    if deadline.expired() && !response.retention_expired {
        db::purge_in(&mut tx).await?;
    }
    tx.commit().await?;
    if deadline.expired() {
        response.expire();
    }
    Ok(Json(response))
}

impl ReviewResponse {
    fn expire(&mut self) {
        self.question.clear();
        self.total_verified = 0;
        self.tallies.clear();
        self.lineage_review = None;
        self.verified.clear();
        self.unresolved.clear();
        self.retention_expired = true;
    }
}

/// Lists recent persisted evidence reviews ordered newest first.
pub async fn list_reviews(
    State(pool): State<SqlitePool>,
) -> Result<Json<Vec<ReviewResponse>>, AppError> {
    let rows = sqlx::query_as::<_, ReviewRow>(
        "SELECT id, question, total_verified, tallies_json, verified_json, unresolved_json, lineage_review_json, created_at, retain_until_unix, retention_expired \
         FROM reviews ORDER BY created_at DESC, rowid DESC LIMIT 50",
    )
    .fetch_all(&pool)
    .await?;

    let mut reviews = Vec::with_capacity(rows.len());
    for row in rows {
        let expired = row.retention_expired || Deadline(row.retain_until_unix).expired();
        if expired {
            reviews.push(ReviewResponse {
                id: row.id,
                question: String::new(),
                total_verified: 0,
                tallies: BTreeMap::new(),
                lineage_review: None,
                verified: Vec::new(),
                unresolved: Vec::new(),
                created_at: row.created_at,
                retain_until_unix: row.retain_until_unix,
                retention_expired: true,
            });
            continue;
        }
        let total_verified = usize::try_from(row.total_verified).map_err(|_| AppError::Internal)?;
        let tallies: BTreeMap<String, usize> =
            serde_json::from_str(&row.tallies_json).map_err(|_| AppError::Internal)?;
        let verified: Vec<VerifiedSelection> =
            serde_json::from_str(&row.verified_json).map_err(|_| AppError::Internal)?;
        let unresolved: Vec<String> =
            serde_json::from_str(&row.unresolved_json).map_err(|_| AppError::Internal)?;
        let lineage_review = row
            .lineage_review_json
            .as_deref()
            .map(serde_json::from_str)
            .transpose()
            .map_err(|_| AppError::Internal)?;
        reviews.push(ReviewResponse {
            id: row.id,
            question: row.question,
            total_verified,
            tallies,
            lineage_review,
            verified,
            unresolved,
            created_at: row.created_at,
            retain_until_unix: row.retain_until_unix,
            retention_expired: false,
        });
    }
    Ok(Json(reviews))
}

fn decide_disposition(
    screening: Option<&PageScreening>,
    has_document: bool,
    metadata_only: bool,
) -> (&'static str, Option<&'static str>) {
    if metadata_only {
        return ("skipped", Some("metadata_only"));
    }
    match screening.map(PageScreening::decision) {
        Some(PageDecision::Skipped(reason)) => ("skipped", Some(reason)),
        Some(PageDecision::Uncertain(reason)) => ("uncertain", Some(reason)),
        _ if has_document => ("accepted", None),
        _ => ("skipped", Some("empty_text")),
    }
}
