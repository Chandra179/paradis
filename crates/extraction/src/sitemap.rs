//! Bounded XML sitemap parser (`<urlset>` and `<sitemapindex>`) with DTD rejection.

use std::{error::Error, fmt};

use quick_xml::{Reader, events::Event};
use serde::Serialize;
use url::Url;

const MAX_XML_BYTES: usize = 2 * 1024 * 1024;
const MAX_SITEMAP_ENTRIES: usize = 500;

/// Kind of sitemap document parsed.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SitemapKind {
    /// Standard `<urlset>` containing page URLs.
    UrlSet,
    /// `<sitemapindex>` pointing to child sitemaps.
    SitemapIndex,
}

/// A discovered URL entry from a sitemap.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct SitemapEntry {
    /// Sanitized HTTPS/HTTP URL (fragment stripped).
    pub url: String,
    /// Optional `<lastmod>` timestamp text.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lastmod: Option<String>,
}

/// Parsed sitemap output.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ParsedSitemap {
    /// Whether this document is a `urlset` or `sitemapindex`.
    pub kind: SitemapKind,
    /// Discovered entries (capped at 500).
    pub entries: Vec<SitemapEntry>,
    /// Whether additional entries were omitted beyond the cap.
    pub truncated: bool,
}

/// Failure while parsing a sitemap XML payload.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SitemapError {
    /// Input exceeds the 2 MiB size limit.
    TooLarge,
    /// XML contains a forbidden `DOCTYPE` declaration.
    DocTypeForbidden,
    /// XML exceeded nesting depth or event count budgets.
    BudgetExceeded,
    /// Malformed XML or missing `<urlset>` / `<sitemapindex>` root.
    MalformedXml,
}

impl fmt::Display for SitemapError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::TooLarge => f.write_str("sitemap exceeds 2 MiB limit"),
            Self::DocTypeForbidden => f.write_str("sitemap XML must not contain a DOCTYPE"),
            Self::BudgetExceeded => f.write_str("sitemap XML exceeded nesting or event budget"),
            Self::MalformedXml => f.write_str("malformed sitemap XML"),
        }
    }
}

impl Error for SitemapError {}

/// Parses UTF-8 sitemap XML into discovery entries without network requests.
///
/// # Errors
///
/// Returns [`SitemapError`] on oversized input, DTDs, budget exhaustion, or malformed XML.
pub fn parse_sitemap(bytes: &[u8]) -> Result<ParsedSitemap, SitemapError> {
    let (kind, raw, truncated) = parse_entries(bytes)?;
    let entries = raw
        .into_iter()
        .filter_map(|entry| {
            Some(SitemapEntry {
                url: sanitize_url(entry.location.as_deref()?)?,
                lastmod: entry.lastmod,
            })
        })
        .collect();
    Ok(ParsedSitemap {
        kind,
        entries,
        truncated,
    })
}

#[derive(Debug, Default)]
pub(crate) struct RawEntry {
    pub(crate) location: Option<String>,
    pub(crate) lastmod: Option<String>,
}

pub(crate) fn parse_entries(
    bytes: &[u8],
) -> Result<(SitemapKind, Vec<RawEntry>, bool), SitemapError> {
    if bytes.len() > MAX_XML_BYTES {
        return Err(SitemapError::TooLarge);
    }
    let text = std::str::from_utf8(bytes).map_err(|_| SitemapError::MalformedXml)?;
    crate::xml::validate_xml(text, &["urlset", "sitemapindex"]).map_err(|reason| match reason {
        "xml_doctype_disallowed" => SitemapError::DocTypeForbidden,
        "xml_depth_limit" | "xml_event_limit" => SitemapError::BudgetExceeded,
        _ => SitemapError::MalformedXml,
    })?;
    let mut reader = Reader::from_str(text);
    let mut kind = None;
    let mut depth = 0;
    let mut entry = None::<RawEntry>;
    let mut field = None::<(bool, String)>;
    let mut entries = Vec::new();

    loop {
        let event = reader
            .read_event()
            .map_err(|_| SitemapError::MalformedXml)?;
        match event {
            Event::Start(ref tag) | Event::Empty(ref tag) => {
                let name = tag.local_name();
                let name = name.as_ref();
                let empty = matches!(event, Event::Empty(_));
                match depth {
                    0 => {
                        kind = Some(if name == "urlset" {
                            SitemapKind::UrlSet
                        } else {
                            SitemapKind::SitemapIndex
                        })
                    }
                    1 if matches!(
                        (kind, name),
                        (Some(SitemapKind::UrlSet), "url")
                            | (Some(SitemapKind::SitemapIndex), "sitemap")
                    ) =>
                    {
                        if empty {
                            entries.push(RawEntry::default());
                        } else {
                            entry = Some(RawEntry::default());
                        }
                    }
                    2 if entry.is_some() && matches!(name, "loc" | "lastmod") => {
                        let is_location = name == "loc";
                        let Some(entry) = entry.as_mut() else {
                            return Err(SitemapError::MalformedXml);
                        };
                        let slot = if is_location {
                            &mut entry.location
                        } else {
                            &mut entry.lastmod
                        };
                        if slot.is_some() {
                            return Err(SitemapError::MalformedXml);
                        }
                        *slot = Some(String::new());
                        if !empty {
                            field = Some((is_location, String::new()));
                        }
                    }
                    _ if field.is_some() => return Err(SitemapError::MalformedXml),
                    _ => {}
                }
                depth += usize::from(!empty);
            }
            Event::Text(text) => {
                if let Some((_, value)) = &mut field {
                    value.push_str(&text.xml10_content());
                }
            }
            Event::CData(text) => {
                if let Some((_, value)) = &mut field {
                    value.push_str(&text.xml10_content());
                }
            }
            Event::GeneralRef(reference) => {
                if let Some((_, value)) = &mut field {
                    let character = match reference.as_ref() {
                        "amp" => '&',
                        "lt" => '<',
                        "gt" => '>',
                        "apos" => '\'',
                        "quot" => '"',
                        _ => reference
                            .resolve_char_ref()
                            .map_err(|_| SitemapError::MalformedXml)?
                            .ok_or(SitemapError::MalformedXml)?,
                    };
                    value.push(character);
                }
            }
            Event::End(_) => {
                if depth == 3
                    && let Some((is_location, value)) = field.take()
                    && let Some(entry) = entry.as_mut()
                {
                    let slot = if is_location {
                        &mut entry.location
                    } else {
                        &mut entry.lastmod
                    };
                    *slot = Some(value.trim().to_owned());
                }
                if depth == 2
                    && let Some(entry) = entry.take()
                {
                    entries.push(entry);
                }
                depth -= 1;
            }
            Event::Eof => break,
            _ => {}
        }
        if entries.len() > MAX_SITEMAP_ENTRIES {
            entries.truncate(MAX_SITEMAP_ENTRIES);
            return Ok((kind.ok_or(SitemapError::MalformedXml)?, entries, true));
        }
    }
    Ok((kind.ok_or(SitemapError::MalformedXml)?, entries, false))
}

fn sanitize_url(raw: &str) -> Option<String> {
    let mut parsed = Url::parse(raw).ok()?;
    if !matches!(parsed.scheme(), "http" | "https")
        || !parsed.username().is_empty()
        || parsed.password().is_some()
    {
        return None;
    }
    parsed.set_fragment(None);
    Some(parsed.into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_urlset_and_rejects_doctype() {
        let xml = br#"<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.org/a#frag</loc><lastmod>2026-11-27</lastmod></url>
  <url><loc>https://user:pass@example.org/secret</loc></url>
</urlset>"#;
        let parsed = parse_sitemap(xml).unwrap();
        assert_eq!(parsed.kind, SitemapKind::UrlSet);
        assert_eq!(parsed.entries.len(), 1);
        assert_eq!(parsed.entries[0].url, "https://example.org/a");
        assert_eq!(parsed.entries[0].lastmod.as_deref(), Some("2026-11-27"));

        let dtd = br#"<!DOCTYPE urlset><urlset></urlset>"#;
        assert_eq!(parse_sitemap(dtd), Err(SitemapError::DocTypeForbidden));

        for malformed in [
            "<urlset>",
            "<urlset/><urlset/>",
            "<urlset><url><loc>&unknown;</loc></url></urlset>",
        ] {
            assert_eq!(
                parse_sitemap(malformed.as_bytes()),
                Err(SitemapError::MalformedXml)
            );
        }
        let escaped =
            br#"<urlset><url><loc>https://example.org/a?item=1&amp;page=2</loc></url></urlset>"#;
        assert_eq!(
            parse_sitemap(escaped).unwrap().entries[0].url,
            "https://example.org/a?item=1&page=2"
        );
    }
}
