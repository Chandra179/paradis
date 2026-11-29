//! Paradis server library exposing the Axum router and shared configuration/database helpers.

#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

pub mod config;
pub mod db;
pub mod error;
mod live;
mod retention;
pub mod routes;

use std::sync::Arc;

use axum::{
    Extension, Router,
    extract::DefaultBodyLimit,
    http::{HeaderValue, header::CACHE_CONTROL},
    middleware,
    response::Response,
    routing::{get, post},
};
use sqlx::SqlitePool;

/// Builds the HTTP router backed by `pool`.
pub fn app(pool: SqlitePool) -> Router {
    Router::new()
        .route("/health", get(routes::health::health))
        .route("/ready", get(routes::health::ready))
        .route("/attempts", get(routes::documents::list_attempts))
        .route("/documents", get(routes::documents::list))
        .route("/documents/extract", post(routes::documents::extract))
        .route("/documents/{id}", get(routes::documents::get))
        .route("/feeds/imports", post(routes::feeds::import))
        .route(
            "/feeds/imports/hacker-news/{channel}",
            post(routes::feeds::import_hacker_news)
                .route_layer(DefaultBodyLimit::max(1_024))
                .route_layer(Extension(Arc::new(live::HackerNews::default()))),
        )
        .route("/feeds/imports/{id}", get(routes::feeds::get))
        .route("/discovery/imports", post(routes::discovery::import))
        .route("/discovery/imports/{id}", get(routes::discovery::get))
        .route(
            "/reviews",
            get(routes::documents::list_reviews).post(routes::documents::review),
        )
        .layer(middleware::map_response(
            |mut response: Response| async move {
                response
                    .headers_mut()
                    .insert(CACHE_CONTROL, HeaderValue::from_static("no-store"));
                response
            },
        ))
        .with_state(pool)
}

pub use live::crawl;
