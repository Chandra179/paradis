//! SQLite connection pool and migrations.

use std::time::Duration;

use sqlx::{
    SqliteConnection, SqlitePool,
    migrate::{MigrateError, Migrator},
    sqlite::{SqliteConnectOptions, SqliteJournalMode, SqlitePoolOptions},
};

/// Migrations embedded from `crates/server/migrations`.
pub static MIGRATOR: Migrator = sqlx::migrate!("./migrations");

/// Opens (creating if missing) the SQLite database at `path`.
pub async fn connect(path: &str) -> Result<SqlitePool, sqlx::Error> {
    let options = SqliteConnectOptions::new()
        .filename(path)
        .create_if_missing(true)
        .journal_mode(SqliteJournalMode::Wal)
        .foreign_keys(true)
        .pragma("secure_delete", "ON")
        .busy_timeout(Duration::from_secs(5));

    SqlitePoolOptions::new()
        .max_connections(5)
        .connect_with(options)
        .await
}

/// Applies any pending migrations.
pub async fn migrate(pool: &SqlitePool) -> Result<(), MigrateError> {
    MIGRATOR.run(pool).await
}

/// Removes expired evidence and redacts its audit records in one transaction.
pub async fn purge_expired(pool: &SqlitePool) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin_with("BEGIN IMMEDIATE").await?;
    let changed = purge_in(&mut tx).await?;
    tx.commit().await?;
    if changed {
        sqlx::query("PRAGMA wal_checkpoint(TRUNCATE)")
            .execute(pool)
            .await?;
    }
    Ok(())
}

pub(crate) async fn purge_in(conn: &mut SqliteConnection) -> Result<bool, sqlx::Error> {
    let now: i64 = sqlx::query_scalar("SELECT unixepoch()")
        .fetch_one(&mut *conn)
        .await?;
    sqlx::query(
        "UPDATE feed_imports SET receipt_json = json_set(receipt_json, \
            '$.entries', json('[]'), '$.pagination', json('[]'), '$.feed_sha256', NULL, \
            '$.disposition', 'skipped', '$.reason', 'retention_expired', '$.retention', 'metadata_only') \
         WHERE attempt_id IN (SELECT id FROM acquisition_attempts \
           WHERE retain_until_unix <= ? AND reason IS DISTINCT FROM 'retention_expired')",
    ).bind(now).execute(&mut *conn).await?;
    let attempts = sqlx::query(
        "UPDATE acquisition_attempts SET disposition = 'skipped', reason = 'retention_expired', \
            page_screening_json = NULL, metadata_json = NULL, document_version_id = NULL, metadata_only = 1 \
         WHERE retain_until_unix <= ? AND reason IS DISTINCT FROM 'retention_expired'",
    ).bind(now).execute(&mut *conn).await?.rows_affected();
    let reviews = sqlx::query(
        "UPDATE reviews SET question = '', total_verified = 0, tallies_json = '{}', verified_json = '[]', \
            unresolved_json = '[]', lineage_review_json = NULL, retention_expired = 1 \
         WHERE retain_until_unix <= ? AND retention_expired = 0",
    ).bind(now).execute(&mut *conn).await?.rows_affected();
    sqlx::query(
        "INSERT OR IGNORE INTO expired_document_versions (id, retain_until_unix) \
         SELECT id, retain_until_unix FROM document_versions WHERE retain_until_unix <= ?",
    )
    .bind(now)
    .execute(&mut *conn)
    .await?;
    let documents = sqlx::query("DELETE FROM document_versions WHERE retain_until_unix <= ?")
        .bind(now)
        .execute(&mut *conn)
        .await?
        .rows_affected();
    Ok(attempts != 0 || reviews != 0 || documents != 0)
}
