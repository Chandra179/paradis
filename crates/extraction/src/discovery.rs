//! Offline link discovery and source-policy evaluation.

use std::collections::HashMap;

use html2text::{config, render::TrivialDecorator};
use serde::{Deserialize, Serialize};
use time::{
    Date, OffsetDateTime, format_description::well_known::Rfc3339, macros::format_description,
};
use url::Url;

use crate::{
    html::{attribute, elements, has_tag},
    sitemap::{self, SitemapError, SitemapKind},
    source_registry::{AcquisitionMode, RegistryError, SourceRegistry},
};

const MAX_HTML_BYTES: usize = 2 * 1024 * 1024;
const MAX_HTML_LINKS: usize = 500;
const MAX_URL_BYTES: usize = 2048;

/// Saved input format.
#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscoveryFormat {
    /// HTML document containing links.
    Html,
    /// XML URL set or sitemap index.
    Sitemap,
}

/// The kind of destination found in a saved snapshot.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TargetKind {
    /// Candidate HTML page.
    Page,
    /// Child sitemap referenced by an index.
    Sitemap,
}

/// One observed link and its static policy decision.
#[derive(Debug, Serialize, Deserialize)]
pub struct DiscoveryTarget {
    /// One-based position in the input links or sitemap entries.
    pub position: usize,
    /// Kind of destination.
    pub kind: TargetKind,
    /// Canonical destination when permitted to appear in the receipt.
    pub url: Option<String>,
    /// Publisher-declared sitemap modification date or timestamp.
    pub lastmod: Option<String>,
    /// Destination may be proposed for further access checks.
    pub eligible: bool,
    /// Reason the destination was withheld or skipped.
    pub reason: Option<String>,
    /// First eligible position for a repeated destination.
    pub duplicate_of: Option<usize>,
}

/// Offline discovery output. Each eligible target still needs live access checks.
#[derive(Debug, Serialize, Deserialize)]
pub struct Discovery {
    /// Stable source ID from the exact policy used for the parent.
    pub source_id: String,
    /// Parent URL with its fragment removed.
    pub parent_url: String,
    /// Source registry version used for this measurement.
    pub registry_version: u32,
    /// Ordered target observations.
    pub targets: Vec<DiscoveryTarget>,
    /// The scan omitted some links or sitemap entries at the input limit.
    pub truncated: bool,
}

/// Why a discovery input could not be evaluated.
#[derive(Debug, Clone, Copy)]
pub struct DiscoveryError(pub &'static str);

struct Link {
    value: Option<String>,
    nofollow: bool,
    lastmod: Option<String>,
}

struct Links {
    kind: TargetKind,
    entries: Vec<Link>,
    base: Option<Url>,
    truncated: bool,
}

/// Resolves, deduplicates and evaluates saved links without network requests.
///
/// # Errors
/// Returns a reason for an unsafe or unregistered parent, invalid snapshot, or resource limit.
pub fn discover(
    registry: &SourceRegistry,
    format: DiscoveryFormat,
    parent: &str,
    input: &str,
) -> Result<Discovery, DiscoveryError> {
    let parent = parse_parent(parent)?;
    let policy = registry
        .check(&parent, AcquisitionMode::HttpGet)
        .map_err(registry_error)?;
    let links = match format {
        DiscoveryFormat::Html => html_links(&parent, input)?,
        DiscoveryFormat::Sitemap => sitemap_links(&parent, input)?,
    };
    let mut eligible = HashMap::new();
    let mut counts = HashMap::new();
    let mut targets = Vec::with_capacity(links.entries.len());
    for (index, link) in links.entries.into_iter().enumerate() {
        let mut target = DiscoveryTarget {
            position: index + 1,
            kind: links.kind,
            url: None,
            lastmod: link.lastmod,
            eligible: false,
            reason: None,
            duplicate_of: None,
        };
        let outcome = (|| {
            let value = link
                .value
                .as_deref()
                .filter(|value| !value.trim().is_empty())
                .ok_or("missing_location")?;
            let mut url = match format {
                DiscoveryFormat::Html => match &links.base {
                    Some(base) => base.join(value),
                    None => Url::parse(value),
                },
                DiscoveryFormat::Sitemap => Url::parse(value),
            }
            .map_err(|error| match error {
                url::ParseError::RelativeUrlWithoutBase if links.base.is_none() => {
                    "unsafe_html_base"
                }
                _ => "invalid_url",
            })?;
            if url.as_str().len() > MAX_URL_BYTES {
                return Err("url_too_long");
            }
            url.set_fragment(None);
            if url.query().is_some() {
                return Err("query_withheld");
            }
            if matches!(format, DiscoveryFormat::Sitemap) && url.origin() != parent.origin() {
                return Err("sitemap_origin_mismatch");
            }
            let policy = registry
                .check(&url, AcquisitionMode::HttpGet)
                .map_err(|error| registry_error(error).0)?;
            target.url = Some(url.to_string());
            if url == parent {
                return Err("same_document");
            }
            if link.nofollow {
                return Err("nofollow");
            }
            if let Some(&position) = eligible.get(&url) {
                target.duplicate_of = Some(position);
                return Err("duplicate");
            }
            let count = counts.entry(&policy.source_id).or_insert(0);
            if *count >= policy.max_requests {
                return Err("source_budget");
            }
            *count += 1;
            eligible.insert(url, target.position);
            Ok(())
        })();
        target.eligible = outcome.is_ok();
        target.reason = outcome.err().map(str::to_owned);
        targets.push(target);
    }
    Ok(Discovery {
        source_id: policy.source_id.clone(),
        parent_url: parent.to_string(),
        registry_version: registry.schema_version,
        targets,
        truncated: links.truncated,
    })
}

fn parse_parent(value: &str) -> Result<Url, DiscoveryError> {
    let mut parent = Url::parse(value).map_err(|_| DiscoveryError("invalid_parent"))?;
    if parent.as_str().len() > MAX_URL_BYTES
        || parent.query().is_some()
        || !parent.username().is_empty()
        || parent.password().is_some()
    {
        return Err(DiscoveryError("unsafe_parent"));
    }
    parent.set_fragment(None);
    Ok(parent)
}

fn registry_error(error: RegistryError) -> DiscoveryError {
    DiscoveryError(match error {
        RegistryError::UnsupportedSchema(_) => "unsupported_registry",
        RegistryError::UnsafeUrl => "unsafe_url",
        RegistryError::UnregisteredTarget => "outside_registry",
        RegistryError::ModeNotPermitted => "mode_not_permitted",
    })
}

fn html_links(parent: &Url, input: &str) -> Result<Links, DiscoveryError> {
    if input.len() > MAX_HTML_BYTES {
        return Err(DiscoveryError("input_too_large"));
    }
    let document = config::with_decorator(TrivialDecorator::new())
        .parse_html(input.as_bytes())
        .map_err(|_| DiscoveryError("invalid_html"))?;
    let mut base_href = None;
    let mut page_nofollow = false;
    let mut entries = Vec::new();
    let mut truncated = false;
    for node in elements(&document.document) {
        if has_tag(&node, "base") && base_href.is_none() {
            base_href = attribute(&node, "href");
        } else if has_tag(&node, "meta")
            && attribute(&node, "name").is_some_and(|name| name.eq_ignore_ascii_case("robots"))
        {
            page_nofollow |= attribute(&node, "content").is_some_and(|value| {
                value
                    .split(|ch: char| ch.is_ascii_whitespace() || ch == ',')
                    .any(|part| {
                        part.eq_ignore_ascii_case("nofollow") || part.eq_ignore_ascii_case("none")
                    })
            });
        } else if (has_tag(&node, "a") || has_tag(&node, "area"))
            && let Some(value) = attribute(&node, "href")
        {
            if entries.len() == MAX_HTML_LINKS {
                truncated = true;
                continue;
            }
            let nofollow = attribute(&node, "rel").is_some_and(|value| {
                value
                    .split_ascii_whitespace()
                    .any(|part| part.eq_ignore_ascii_case("nofollow"))
            });
            entries.push(Link {
                value: Some(value),
                nofollow,
                lastmod: None,
            });
        }
    }
    if page_nofollow {
        for link in &mut entries {
            link.nofollow = true;
        }
    }
    let base = match base_href {
        Some(value) => parent.join(&value).ok().filter(|url| {
            matches!(url.scheme(), "http" | "https")
                && url.username().is_empty()
                && url.password().is_none()
        }),
        None => Some(parent.clone()),
    };
    Ok(Links {
        kind: TargetKind::Page,
        entries,
        base,
        truncated,
    })
}

fn sitemap_links(parent: &Url, input: &str) -> Result<Links, DiscoveryError> {
    let (kind, entries, truncated) = sitemap::parse_entries(input.as_bytes()).map_err(|error| {
        DiscoveryError(match error {
            SitemapError::TooLarge => "input_too_large",
            SitemapError::DocTypeForbidden => "xml_doctype_disallowed",
            SitemapError::BudgetExceeded => "xml_budget_exceeded",
            SitemapError::MalformedXml => "invalid_sitemap",
        })
    })?;
    Ok(Links {
        kind: match kind {
            SitemapKind::UrlSet => TargetKind::Page,
            SitemapKind::SitemapIndex => TargetKind::Sitemap,
        },
        entries: entries
            .into_iter()
            .map(|entry| Link {
                value: entry.location,
                nofollow: false,
                lastmod: entry.lastmod.filter(|value| {
                    value.len() <= 35
                        && (Date::parse(value, format_description!("[year]-[month]-[day]")).is_ok()
                            || OffsetDateTime::parse(value, &Rfc3339).is_ok())
                }),
            })
            .collect(),
        base: Some(parent.clone()),
        truncated,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::source_registry::{RetentionMode, SourcePolicy};

    fn registry(budget: usize) -> SourceRegistry {
        SourceRegistry {
            schema_version: 1,
            sources: vec![SourcePolicy {
                source_id: "manual".to_owned(),
                origin: "https://manual.example".to_owned(),
                allowed_paths: vec!["/docs".to_owned(), "/sitemap.xml".to_owned()],
                permitted_modes: vec![AcquisitionMode::HttpGet],
                max_requests: budget,
                crawl_delay_seconds: 0,
                retention: RetentionMode::MetadataOnly,
            }],
        }
    }

    #[test]
    fn resolves_html_links_and_applies_each_discovery_decision() {
        let html = r##"<head><base href="/docs/"></head>
        <a href="install#mac">Install</a><a href="install#linux">Repeat</a>
        <a href="/docs-extra/private">Outside requested path</a>
        <a href="https://other.example/">Other site</a>
        <a href="/docs/secret?token=private-value">Withhold query</a>
        <a href="/docs%2Fprivate">Ambiguous path</a>
        <a href="/docs/help" rel="external NoFollow">Advisory</a>
        <a href="/docs/next">Next</a><a href="/docs/later">Over budget</a>
        <a href="/docs/index.html#toc">Same document</a>"##;
        let scan = discover(
            &registry(2),
            DiscoveryFormat::Html,
            "https://manual.example/docs/index.html#skip",
            html,
        )
        .unwrap();
        let reasons: Vec<_> = scan
            .targets
            .iter()
            .map(|entry| entry.reason.as_deref())
            .collect();
        assert_eq!(
            reasons,
            [
                None,
                Some("duplicate"),
                Some("outside_registry"),
                Some("outside_registry"),
                Some("query_withheld"),
                Some("unsafe_url"),
                Some("nofollow"),
                None,
                Some("source_budget"),
                Some("same_document"),
            ]
        );
        assert_eq!(scan.parent_url, "https://manual.example/docs/index.html");
        assert_eq!(
            scan.targets[0].url.as_deref(),
            Some("https://manual.example/docs/install")
        );
        assert_eq!(scan.targets[1].duplicate_of, Some(1));
        assert_eq!(
            scan.targets.iter().filter(|entry| entry.eligible).count(),
            2
        );
        assert!(
            !serde_json::to_string(&scan)
                .unwrap()
                .contains("private-value")
        );
    }

    #[test]
    fn records_sitemap_index_positions_and_valid_date_hints() {
        let xml = r#"<sitemapindex>
          <sitemap><loc>https://manual.example/docs/child.xml</loc><lastmod>2026-11-28</lastmod></sitemap>
          <sitemap><loc>https://other.example/sitemap.xml</loc><lastmod>other metadata</lastmod></sitemap>
          <sitemap><loc>https://manual.example/docs/lists.xml?a=1&amp;b=2</loc></sitemap>
          <sitemap/>
        </sitemapindex>"#;
        let scan = discover(
            &registry(2),
            DiscoveryFormat::Sitemap,
            "https://manual.example/sitemap.xml",
            xml,
        )
        .unwrap();
        assert!(matches!(scan.targets[0].kind, TargetKind::Sitemap));
        assert_eq!(scan.targets[0].lastmod.as_deref(), Some("2026-11-28"));
        assert_eq!(
            scan.targets[1].reason.as_deref(),
            Some("sitemap_origin_mismatch")
        );
        assert!(scan.targets[1].lastmod.is_none());
        assert_eq!(scan.targets[2].reason.as_deref(), Some("query_withheld"));
        assert_eq!(scan.targets[3].reason.as_deref(), Some("missing_location"));
    }

    #[test]
    fn honors_page_nofollow_and_reports_the_input_limit() {
        let html = format!(
            r#"<meta name="robots" content="index, nofollow">{}"#,
            r#"<a href="/docs/help">Link</a>"#.repeat(501)
        );
        let scan = discover(
            &registry(2),
            DiscoveryFormat::Html,
            "https://manual.example/docs/",
            &html,
        )
        .unwrap();
        assert_eq!(scan.targets.len(), 500);
        assert!(scan.truncated);
        assert!(
            scan.targets
                .iter()
                .all(|entry| entry.reason.as_deref() == Some("nofollow"))
        );
    }
}
