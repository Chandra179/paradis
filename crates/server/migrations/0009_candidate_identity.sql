CREATE UNIQUE INDEX idx_candidates_versioned_span
    ON candidates(document_version_id, start_byte, end_byte, extractor_version, rule_id);
