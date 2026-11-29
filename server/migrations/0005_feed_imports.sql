CREATE TABLE feed_imports (
    attempt_id   TEXT PRIMARY KEY REFERENCES acquisition_attempts(id) ON DELETE CASCADE,
    receipt_json TEXT NOT NULL
);

CREATE TABLE feed_document_locations (
    attempt_id          TEXT NOT NULL REFERENCES feed_imports(attempt_id) ON DELETE CASCADE,
    document_version_id TEXT NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
    entry_position      INTEGER NOT NULL,
    locator             TEXT NOT NULL,
    PRIMARY KEY (attempt_id, entry_position, locator)
);

CREATE INDEX idx_feed_document_locations_version
    ON feed_document_locations(document_version_id);
