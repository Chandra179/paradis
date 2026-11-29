CREATE TABLE reporting_revisions (
    lineage_id             TEXT NOT NULL,
    revision_id            TEXT NOT NULL,
    supersedes_revision_id TEXT,
    PRIMARY KEY (lineage_id, revision_id),
    FOREIGN KEY (lineage_id, supersedes_revision_id)
        REFERENCES reporting_revisions(lineage_id, revision_id),
    CHECK (supersedes_revision_id IS NULL OR supersedes_revision_id <> revision_id)
);

CREATE INDEX idx_reporting_revisions_predecessor
    ON reporting_revisions(lineage_id, supersedes_revision_id);

CREATE TABLE document_reporting (
    document_version_id TEXT PRIMARY KEY REFERENCES document_versions(id) ON DELETE CASCADE,
    lineage_id          TEXT NOT NULL,
    revision_id         TEXT NOT NULL,
    FOREIGN KEY (lineage_id, revision_id)
        REFERENCES reporting_revisions(lineage_id, revision_id)
);

ALTER TABLE reviews ADD COLUMN lineage_review_json TEXT;
