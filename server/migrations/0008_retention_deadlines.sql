ALTER TABLE acquisition_attempts ADD COLUMN retain_until_unix INTEGER;
ALTER TABLE document_versions ADD COLUMN retain_until_unix INTEGER;
ALTER TABLE reviews ADD COLUMN retain_until_unix INTEGER;
ALTER TABLE reviews ADD COLUMN retention_expired INTEGER NOT NULL DEFAULT 0;

CREATE INDEX idx_attempts_retain_until ON acquisition_attempts(retain_until_unix)
    WHERE retain_until_unix IS NOT NULL AND reason IS DISTINCT FROM 'retention_expired';
CREATE INDEX idx_documents_retain_until ON document_versions(retain_until_unix)
    WHERE retain_until_unix IS NOT NULL;
CREATE INDEX idx_reviews_retain_until ON reviews(retain_until_unix)
    WHERE retain_until_unix IS NOT NULL AND retention_expired = 0;

CREATE TABLE expired_document_versions (
    id                TEXT PRIMARY KEY,
    retain_until_unix INTEGER NOT NULL
);

CREATE VIEW retained_document_versions AS
    SELECT * FROM document_versions
    WHERE retain_until_unix IS NULL OR retain_until_unix > unixepoch();
