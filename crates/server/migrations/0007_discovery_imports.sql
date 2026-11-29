CREATE TABLE discovery_imports (
    attempt_id   TEXT PRIMARY KEY REFERENCES acquisition_attempts(id) ON DELETE CASCADE,
    receipt_json TEXT NOT NULL
);
