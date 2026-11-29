//! Evidence-backed information extraction from saved documents.

#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

use std::{error::Error, fmt, ops::Range};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

mod candidates;
mod dependencies;
pub mod discovery;
pub mod feeds;
pub mod hacker_news;
mod html;
#[cfg(feature = "local-nli")]
pub mod local_nli;
mod metadata;
mod normalize;
mod quantity;
pub mod reported_value;
mod screening;
pub mod sitemap;
pub mod source_registry;
mod xml;

pub use candidates::{ArgumentEvidence, Candidate, CandidateValue, Extraction, Extractor};
pub use dependencies::{DependencyError, DependencyParse};
pub use metadata::{DocumentMetadata, MetadataDisagreement};
pub use normalize::{InputFormat, SnapshotInspection};
pub use quantity::QUANTITY_COMPARISON_VERSION;
pub use screening::{PageDecision, PageScreening};

/// A version of a source document and the exact text its evidence cites.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DocumentVersion {
    id: String,
    source_id: String,
    payload_sha256: String,
    normalized_text_sha256: String,
    normalizer_version: String,
    normalized_text: String,
}

impl DocumentVersion {
    /// Records a normalized document and hashes the bytes supplied to its parser.
    ///
    /// Supply a stable source identifier and a version for the normalization
    /// procedure. Identical inputs reproduce the same document version ID.
    ///
    /// # Errors
    ///
    /// Returns an error if either identifier is blank.
    pub fn from_normalized(
        source_id: &str,
        parser_input: &[u8],
        normalizer_version: &str,
        normalized_text: String,
    ) -> Result<Self, EvidenceError> {
        if source_id.trim().is_empty() {
            return Err(EvidenceError::MissingSourceId);
        }
        if normalizer_version.trim().is_empty() {
            return Err(EvidenceError::MissingNormalizerVersion);
        }

        let payload_sha256 = sha256_hex(parser_input);
        let normalized_text_sha256 = sha256_hex(normalized_text.as_bytes());
        let mut version = Sha256::new_with_prefix(b"paradis:document-version:1");
        // Length prefixes distinguish different splits between adjacent fields.
        for field in [
            source_id,
            normalizer_version,
            &payload_sha256,
            &normalized_text_sha256,
        ] {
            version.update((field.len() as u64).to_be_bytes());
            version.update(field.as_bytes());
        }

        Ok(Self {
            id: hex_digest(&version.finalize()),
            source_id: source_id.to_owned(),
            payload_sha256,
            normalized_text_sha256,
            normalizer_version: normalizer_version.to_owned(),
            normalized_text,
        })
    }

    /// Returns the stable document version ID.
    pub fn id(&self) -> &str {
        &self.id
    }

    /// Separates evidence captured under different retention deadlines.
    /// Apply before extracting evidence. Source and content digests are preserved.
    #[must_use]
    pub fn with_retention_deadline(mut self, unix_seconds: i64) -> Self {
        let mut version = Sha256::new_with_prefix(b"paradis:retained-document-version:1");
        version.update(self.id.as_bytes());
        version.update(unix_seconds.to_be_bytes());
        self.id = hex_digest(&version.finalize());
        self
    }

    /// Returns the canonical identifier for the underlying source.
    pub fn source_id(&self) -> &str {
        &self.source_id
    }

    /// Returns the SHA-256 digest of the raw bytes supplied to parsing.
    pub fn payload_sha256(&self) -> &str {
        &self.payload_sha256
    }

    /// Returns the version identifier of the normalizer that produced this text.
    pub fn normalizer_version(&self) -> &str {
        &self.normalizer_version
    }

    /// Returns the digest of the exact text used by the extractor.
    pub fn normalized_text_sha256(&self) -> &str {
        &self.normalized_text_sha256
    }

    /// Returns the exact normalized text used by the extractor.
    pub fn text(&self) -> &str {
        &self.normalized_text
    }

    /// Captures a quote at a half-open range of UTF-8 byte offsets.
    ///
    /// # Errors
    ///
    /// Returns an error for an empty, reversed, out-of-bounds, or split-character span.
    pub fn evidence(&self, bytes: Range<usize>) -> Result<EvidenceSpan, EvidenceError> {
        let quote = self
            .text()
            .get(bytes.clone())
            .filter(|text| !text.is_empty())
            .ok_or(EvidenceError::InvalidSpan)?;

        Ok(EvidenceSpan {
            document_version_id: self.id.clone(),
            start_byte: bytes.start,
            end_byte: bytes.end,
            quote: quote.to_owned(),
        })
    }

    /// Checks that the cited version and byte range resolve to the quoted text.
    pub fn validates(&self, evidence: &EvidenceSpan) -> bool {
        evidence.resolves(&self.id, self.text())
    }
}

/// A quote anchored by a document version and half-open UTF-8 byte offsets.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct EvidenceSpan {
    document_version_id: String,
    start_byte: usize,
    end_byte: usize,
    quote: String,
}

impl EvidenceSpan {
    /// Checks that the cited version and byte range resolve to the quote.
    pub fn resolves(&self, document_version_id: &str, normalized_text: &str) -> bool {
        self.document_version_id == document_version_id
            && !self.quote.is_empty()
            && normalized_text.get(self.start_byte..self.end_byte) == Some(&self.quote)
    }

    /// Returns the cited document version ID.
    pub fn document_version_id(&self) -> &str {
        &self.document_version_id
    }

    /// Returns the starting byte offset in the cited normalized text.
    pub fn start_byte(&self) -> usize {
        self.start_byte
    }

    /// Returns the exclusive ending byte offset in the cited normalized text.
    pub fn end_byte(&self) -> usize {
        self.end_byte
    }

    /// Returns the exact excerpt from the cited document version.
    pub fn quote(&self) -> &str {
        &self.quote
    }
}

/// Invalid provenance or byte offsets for an evidence record.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EvidenceError {
    /// The input HTML could not be parsed.
    InvalidHtml,
    /// A stable source ID is required.
    MissingSourceId,
    /// A normalization version is required.
    MissingNormalizerVersion,
    /// The byte range must contain nonempty text on UTF-8 boundaries.
    InvalidSpan,
}

impl fmt::Display for EvidenceError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let description = match self {
            Self::InvalidHtml => "input HTML could not be parsed",
            Self::MissingSourceId => "source_id is required",
            Self::MissingNormalizerVersion => "normalizer_version is required",
            Self::InvalidSpan => "evidence must be a nonempty range on UTF-8 character boundaries",
        };
        f.write_str(description)
    }
}

impl Error for EvidenceError {}

/// Returns a lowercase hexadecimal SHA-256 digest of the supplied bytes.
pub fn sha256_hex(bytes: &[u8]) -> String {
    hex_digest(&Sha256::digest(bytes))
}

fn hex_digest(bytes: &[u8]) -> String {
    const HEX_DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut hex = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        hex.push(char::from(HEX_DIGITS[usize::from(byte >> 4)]));
        hex.push(char::from(HEX_DIGITS[usize::from(byte & 15)]));
    }
    hex
}

#[cfg(test)]
mod tests {
    use super::*;

    fn document(source: &str, payload: &[u8], normalizer: &str, text: &str) -> DocumentVersion {
        DocumentVersion::from_normalized(source, payload, normalizer, text.to_owned()).unwrap()
    }

    #[test]
    fn identical_inputs_reproduce_the_document_and_hashes() {
        let first = document("source", b"abc", "plain-v1", "abc");
        let second = document("source", b"abc", "plain-v1", "abc");
        let expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

        assert_eq!(first, second);
        assert_eq!(first.payload_sha256, expected);
        assert_eq!(first.normalized_text_sha256, expected);
    }

    #[test]
    fn different_sources_representations_and_normalizers_have_distinct_versions() {
        let original = document("source-a", b"abc", "plain-v1", "abc");
        for alternative in [
            document("source-b", b"abc", "plain-v1", "abc"),
            document("source-a", b"<p>abc</p>", "plain-v1", "abc"),
            document("source-a", b"abc", "plain-v1", "ABC"),
            document("source-a", b"abc", "plain-v2", "abc"),
        ] {
            assert_ne!(original.id(), alternative.id());
        }
    }

    #[test]
    fn evidence_resolves_utf8_offsets_and_rejects_invalid_ranges() {
        let version = document("source", "Café".as_bytes(), "plain-v1", "Café");
        let span = version.evidence(3..5).unwrap();

        assert_eq!(span.quote, "é");
        assert!(version.validates(&span));
        assert_eq!(version.evidence(3..4), Err(EvidenceError::InvalidSpan));
        assert_eq!(version.evidence(0..6), Err(EvidenceError::InvalidSpan));
        assert_eq!(version.evidence(1..1), Err(EvidenceError::InvalidSpan));
    }

    #[test]
    fn evidence_rejects_a_different_version_or_an_altered_quote() {
        let original = document("source", b"abc", "plain-v1", "abc");
        let revised = document("source", b"abcd", "plain-v1", "abcd");
        let mut evidence = original.evidence(0..3).unwrap();

        assert!(!revised.validates(&evidence));
        evidence.quote = "abd".to_owned();
        assert!(!original.validates(&evidence));
    }

    #[test]
    fn recognizes_per_cent_without_confusing_units_or_word_prefixes() {
        let text = "Café figures: 12%, 7.5 per cent, 3 Per\tCent, 9 percent, and 2 percentage points. Ignore 8 per century and id4 per cent.";
        let doc = document("quantity-check", text.as_bytes(), "plain-v1", text);
        let result = Extractor::new().unwrap().extract(&doc).unwrap();
        let quantities: Vec<_> = result
            .candidates
            .iter()
            .filter_map(|candidate| {
                let CandidateValue::Quantity { value, unit } = &candidate.value else {
                    return None;
                };
                assert!(doc.validates(&candidate.evidence));
                Some((value.as_str(), unit.as_str(), candidate.evidence.quote()))
            })
            .collect();
        assert_eq!(
            quantities,
            [
                ("12", "%", "12%"),
                ("7.5", "per cent", "7.5 per cent"),
                ("3", "Per\tCent", "3 Per\tCent"),
                ("9", "percent", "9 percent"),
                ("2", "percentage points", "2 percentage points"),
            ]
        );
    }

    #[test]
    fn recognizes_additional_measurements_with_literal_evidence() {
        let text = "Café readings: 2 miles, 3 inches, 200lbs, 75mL, 25 μm, 12 kHz, 5 mW, 5 MW, 90 km / h, 52 mph, and 80 kilometres per hour. Ignore id9 mi, 2 Hzfoo, 5 mw, 3 kg·m, 4 m / s, 7 yd², 8 lb-ft, 9 feet per century, and 10pm.";
        let doc = document("measurement-check", text.as_bytes(), "plain-v1", text);
        let result = Extractor::new().unwrap().extract(&doc).unwrap();
        let measurements: Vec<_> = result
            .candidates
            .iter()
            .filter_map(|candidate| {
                let CandidateValue::Quantity { unit, .. } = &candidate.value else {
                    return None;
                };
                assert!(doc.validates(&candidate.evidence));
                Some((unit.as_str(), candidate.evidence.quote()))
            })
            .collect();
        assert_eq!(
            measurements,
            [
                ("miles", "2 miles"),
                ("inches", "3 inches"),
                ("lbs", "200lbs"),
                ("mL", "75mL"),
                ("μm", "25 μm"),
                ("kHz", "12 kHz"),
                ("mW", "5 mW"),
                ("MW", "5 MW"),
                ("km / h", "90 km / h"),
                ("mph", "52 mph"),
                ("kilometres per hour", "80 kilometres per hour"),
            ]
        );
    }

    #[test]
    fn extracts_each_explicit_range_as_one_candidate() {
        let text = "Café readings were 5–10 kg, between -8.5 and −0.25 kg, 2 g to 4 g, and 1–3 million bytes. Work takes 40 to 50 hours a week. Ignore from 5 kg to 7 kg, 9–5 kg, 3 kg–4 g, or 1–2 kg·m. Two independent values were 4 kg and 6 kg. Index 50 -1.3%.";
        let doc = document("range-check", text.as_bytes(), "plain-v1", text);
        let result = Extractor::new().unwrap().extract(&doc).unwrap();
        let mut ranges = Vec::new();
        let mut scalars = Vec::new();
        for candidate in &result.candidates {
            assert!(doc.validates(&candidate.evidence));
            let quote = candidate.evidence.quote();
            match &candidate.value {
                CandidateValue::QuantityRange { lower, upper, unit } => {
                    ranges.push((lower.as_str(), upper.as_str(), unit.as_str(), quote));
                }
                CandidateValue::Quantity { .. } => scalars.push(quote),
                _ => {}
            }
        }
        assert_eq!(
            ranges,
            [
                ("5", "10", "kg", "5–10 kg"),
                ("-8.5", "-0.25", "kg", "between -8.5 and −0.25 kg"),
                ("2", "4", "g", "2 g to 4 g"),
                ("1000000", "3000000", "bytes", "1–3 million bytes"),
                ("40", "50", "hours a week", "40 to 50 hours a week"),
            ]
        );
        assert_eq!(scalars, ["4 kg", "6 kg", "-1.3%"]);
    }

    #[test]
    fn extracts_currency_ranges_without_guessing_currency_or_scale() {
        let text = "Offers are $5–10 million, between £2 and £4, and €1.25 million to €2 million. Prices range from $800,000 to $1.3 million. Pay is $900 to $1,200 a week. Tickets are US $7–US$9. Prices fell from $500 to $300 and later increased by $5 to $20. Ignore $12–€14, US$5 to $10, and $5–10 kg. Separate fees are £2 and £4.";
        let doc = document("currency-range-check", text.as_bytes(), "plain-v1", text);
        let result = Extractor::new().unwrap().extract(&doc).unwrap();
        let mut ranges = Vec::new();
        let mut scalars = Vec::new();
        for candidate in &result.candidates {
            assert!(doc.validates(&candidate.evidence));
            match &candidate.value {
                CandidateValue::QuantityRange { lower, upper, unit } => ranges.push((
                    lower.as_str(),
                    upper.as_str(),
                    unit.as_str(),
                    candidate.evidence.quote(),
                )),
                CandidateValue::Quantity { .. } => scalars.push(candidate.evidence.quote()),
                _ => {}
            }
        }
        assert_eq!(
            ranges,
            [
                ("5000000", "10000000", "$", "$5–10 million"),
                ("2", "4", "£", "between £2 and £4"),
                ("1250000", "2000000", "€", "€1.25 million to €2 million"),
                ("800000", "1300000", "$", "$800,000 to $1.3 million"),
                ("900", "1200", "$ a week", "$900 to $1,200 a week"),
                ("7", "9", "US $", "US $7–US$9"),
            ]
        );
        assert_eq!(scalars, ["$5", "$20", "£2", "£4"]);
    }

    #[test]
    fn inspect_and_extract_legible_metadata_and_argument_spans() {
        let html = r#"<!doctype html>
<html>
<head>
  <meta property="article:published_time" content="2026-11-26">
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "NewsArticle",
    "headline": "Gallery Expansion",
    "datePublished": "2026-11-27",
    "author": {"@type": "Person", "name": "Ada Lovelace"}
  }
  </script>
</head>
<body>
  <div class="sidebar">Navigation Archive 2018-01-01</div>
  <div class="story">
    <h1>Gallery Expansion</h1>
    <p>Northwind Labs announced the new gallery wing in November 2026. The expansion covers 420 square meters of exhibition space and includes a conservation workshop for visiting researchers and archivists.</p>
    <p>Northwind Labs founded the archive in 2019. The new wing supports 30 kg per shelf.</p>
  </div>
</body>
</html>"#;
        let inspection = InputFormat::Html.inspect("gallery-story", html).unwrap();
        let meta = inspection.metadata.unwrap();
        assert_eq!(meta.title.as_deref(), Some("Gallery Expansion"));
        assert_eq!(meta.published_at.as_deref(), Some("2026-11-27"));
        assert_eq!(meta.disagreements.len(), 1);

        let doc = inspection.document.unwrap();
        assert_eq!(doc.normalizer_version(), "legible-html-v1");
        assert!(!doc.text().contains("2018-01-01"));

        let extraction = Extractor::new().unwrap().extract(&doc).unwrap();
        let rels: Vec<_> = extraction
            .candidates
            .iter()
            .filter(|c| matches!(c.value, CandidateValue::Relationship { .. }))
            .collect();
        assert!(!rels.is_empty());
        for rel in rels {
            let args = rel.argument_evidence.as_ref().unwrap();
            assert!(doc.validates(&args.subject));
            assert!(doc.validates(&args.predicate));
            assert!(doc.validates(&args.object));
        }
    }
}
