//! Offline discovery receipts for submitted HTML and sitemap snapshots.

use axum::{
    Json,
    extract::{Path, State},
    http::StatusCode,
};
use extraction::{
    discovery::{Discovery, DiscoveryFormat, discover},
    sha256_hex,
    source_registry::SourceRegistry,
};
use serde::{Deserialize, Serialize};
use sqlx::SqlitePool;
use uuid::Uuid;

use crate::error::AppError;

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct DiscoveryRequest {
    parent_url: String,
    format: DiscoveryFormat,
    content: String,
    registry: SourceRegistry,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) struct DiscoveryReceipt {
    attempt_id: String,
    format: DiscoveryFormat,
    disposition: String,
    reason: Option<String>,
    snapshot_sha256: Option<String>,
    registry_sha256: String,
    discovery: Option<Discovery>,
}

pub(crate) async fn import(
    State(pool): State<SqlitePool>,
    Json(request): Json<DiscoveryRequest>,
) -> Result<(StatusCode, Json<DiscoveryReceipt>), AppError> {
    validate_registry(&request.registry)?;
    let receipt = tokio::task::spawn_blocking(move || {
        let registry_json =
            serde_json::to_vec(&request.registry).map_err(|_| AppError::Internal)?;
        let discovery = discover(
            &request.registry,
            request.format,
            &request.parent_url,
            &request.content,
        );
        let (discovery, reason, disposition) = match discovery {
            Ok(result) => (Some(result), None, "accepted"),
            Err(error) => {
                let state = match error.0 {
                    "outside_registry" | "unsafe_url" | "mode_not_permitted" => "restricted",
                    _ => "skipped",
                };
                (None, Some(error.0.to_owned()), state)
            }
        };
        Ok::<_, AppError>(DiscoveryReceipt {
            attempt_id: Uuid::new_v4().to_string(),
            format: request.format,
            disposition: disposition.to_owned(),
            reason,
            snapshot_sha256: discovery
                .as_ref()
                .map(|_| sha256_hex(request.content.as_bytes())),
            registry_sha256: sha256_hex(&registry_json),
            discovery,
        })
    })
    .await
    .map_err(|_| AppError::Internal)??;

    let source_id = receipt
        .discovery
        .as_ref()
        .map_or("offline-discovery", |value| value.source_id.as_str());
    let serialized = serde_json::to_string(&receipt).map_err(|_| AppError::Internal)?;
    let mut tx = pool.begin().await?;
    sqlx::query(
        "INSERT INTO acquisition_attempts (id, source_id, format, disposition, reason, metadata_only) \
         VALUES (?, ?, 'discovery', ?, ?, 1)",
    )
    .bind(&receipt.attempt_id)
    .bind(source_id)
    .bind(&receipt.disposition)
    .bind(&receipt.reason)
    .execute(&mut *tx)
    .await?;
    sqlx::query("INSERT INTO discovery_imports (attempt_id, receipt_json) VALUES (?, ?)")
        .bind(&receipt.attempt_id)
        .bind(serialized)
        .execute(&mut *tx)
        .await?;
    tx.commit().await?;
    Ok((StatusCode::CREATED, Json(receipt)))
}

pub(crate) async fn get(
    State(pool): State<SqlitePool>,
    Path(id): Path<String>,
) -> Result<Json<DiscoveryReceipt>, AppError> {
    let receipt: String =
        sqlx::query_scalar("SELECT receipt_json FROM discovery_imports WHERE attempt_id = ?")
            .bind(id)
            .fetch_optional(&pool)
            .await?
            .ok_or(AppError::NotFound)?;
    Ok(Json(
        serde_json::from_str(&receipt).map_err(|_| AppError::Internal)?,
    ))
}

fn validate_registry(registry: &SourceRegistry) -> Result<(), AppError> {
    if registry.schema_version != 1 {
        return Err(AppError::BadRequest("unsupported source registry schema"));
    }
    if registry.sources.is_empty()
        || registry.sources.len() > 20
        || registry.sources.iter().any(|policy| {
            policy.source_id.trim().is_empty()
                || policy.source_id.len() > 128
                || policy.source_id.chars().any(char::is_control)
                || policy.origin.len() > 255
                || policy.allowed_paths.is_empty()
                || policy.allowed_paths.len() > 50
                || policy
                    .allowed_paths
                    .iter()
                    .any(|path| !path.starts_with('/') || path.len() > 512)
                || policy.max_requests > 500
        })
    {
        return Err(AppError::BadRequest(
            "source registry is empty or outside discovery limits",
        ));
    }
    Ok(())
}
