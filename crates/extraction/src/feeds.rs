//! Offline RSS 2.0 and Atom parsing with bounded XML and versioned field documents.

use std::{collections::HashSet, fmt};

use feed_rs::model::{Entry, FeedType, Link};
use quick_xml::{Reader, events::Event};
use serde::{Deserialize, Serialize};
use url::Url;

use crate::{DocumentVersion, InputFormat, sha256_hex};

const MAX_XML_BYTES: usize = 2 * 1024 * 1024;
const MAX_ENTRIES: usize = 100;
const MAX_LINKS: usize = 20;

/// Supported syndication formats.
#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FeedKind {
    /// RSS version 2.0.
    Rss2,
    /// Atom.
    Atom,
}

/// Content allowed to leave the offline importer.
#[derive(Debug, Clone, Copy, Default, Deserialize, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FeedRetention {
    /// Keep supported normalized fields, locators, and discovery metadata.
    #[default]
    Fields,
    /// Keep normalized titles and entry identifiers as evidence sources.
    TitleOnly,
    /// Record the attempt and counts without publishing entry data.
    MetadataOnly,
}

/// A parsed feed and the bounded results eligible for retention.
#[derive(Debug)]
pub struct ParsedFeed {
    /// Detected feed format.
    pub kind: FeedKind,
    /// Entries in the feed, before output limits.
    pub entries_seen: usize,
    /// Whether the entry inspection limit omitted later entries.
    pub entries_truncated: bool,
    /// Hash of the entire saved input when retention permits it.
    pub feed_sha256: Option<String>,
    /// Discovered pagination links.
    pub pagination: Vec<FeedLink>,
    /// First entries of the feed, subject to retention.
    pub entries: Vec<FeedEntry>,
}

/// A feed entry and the field documents extracted from it.
#[derive(Debug)]
pub struct FeedEntry {
    /// One-based position in the saved feed.
    pub position: usize,
    /// Declared entry ID, when present and safe to retain.
    pub item_id: Option<String>,
    /// Explicit source field used to identify an entry when applicable.
    pub item_id_locator: Option<&'static str>,
    /// Source-specific locator for the title when available.
    pub title_locator: Option<String>,
    /// Publisher-declared publication time.
    pub published_at: Option<String>,
    /// Publisher-declared Atom update time.
    pub updated_at: Option<String>,
    /// Entry links and external content pointers.
    pub links: Vec<FeedLink>,
    /// Usable normalized fields.
    pub fields: Vec<(FeedField, DocumentVersion)>,
}

/// Field locator inside an entry.
#[derive(Debug, Clone, Copy, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FeedField {
    /// Entry title.
    Title,
    /// Entry summary or description.
    Summary,
    /// Inline entry content.
    Content,
}

impl FeedField {
    /// Field name used in feed locators and receipts.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Title => "title",
            Self::Summary => "summary",
            Self::Content => "content",
        }
    }

    fn version(self) -> &'static str {
        match self {
            Self::Title => "feed-title-v1",
            Self::Summary => "feed-summary-v1",
            Self::Content => "feed-content-v1",
        }
    }
}

/// A discovery record. Relative links require a usable feed base URI.
#[derive(Debug, Deserialize, Serialize)]
pub struct FeedLink {
    /// Known link relation or `other`.
    pub relation: String,
    /// Resolved HTTP(S) URL without fragment, query, or credentials.
    pub url: Option<String>,
    /// Reason the URL was withheld.
    pub reason: Option<String>,
}

/// An invalid or unsupported feed snapshot.
#[derive(Debug)]
pub struct FeedError(&'static str);

impl FeedError {
    /// Stable reason for storing a skipped attempt.
    pub fn code(&self) -> &'static str {
        self.0
    }
}

impl fmt::Display for FeedError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.0)
    }
}

impl std::error::Error for FeedError {}

/// Checks and normalizes a feed base URI without resolving any network address.
///
/// # Errors
/// Returns an error for a relative, query-bearing, or credential-bearing URL,
/// or a scheme other than HTTP(S).
pub fn feed_base(value: &str) -> Result<String, FeedError> {
    discovery_url(value).map(Into::into).map_err(FeedError)
}

/// Parses a saved syndication snapshot without fetching any resources.
///
/// # Errors
/// Returns a reason for malformed XML, unsupported feeds, or resource limits.
pub fn parse_feed(
    source_id: &str,
    input: &str,
    base: Option<&str>,
    retention: FeedRetention,
) -> Result<ParsedFeed, FeedError> {
    if source_id.trim().is_empty() {
        return Err(FeedError("missing_source_id"));
    }
    let base = base.map(feed_base).transpose()?;
    let feed = model(input, base.as_deref())?;
    let kind = match feed.feed_type {
        FeedType::RSS2 => FeedKind::Rss2,
        FeedType::Atom => FeedKind::Atom,
        _ => return Err(FeedError("unsupported_feed_format")),
    };

    let mut result = ParsedFeed {
        kind,
        entries_seen: feed.entries.len(),
        entries_truncated: retention != FeedRetention::MetadataOnly
            && feed.entries.len() > MAX_ENTRIES,
        feed_sha256: None,
        pagination: Vec::new(),
        entries: Vec::new(),
    };
    if retention == FeedRetention::MetadataOnly {
        return Ok(result);
    }
    let digest = sha256_hex(input.as_bytes());
    if retention == FeedRetention::Fields {
        result.pagination = discover(
            feed.links
                .iter()
                .filter(|link| link.rel.as_deref() == Some("next")),
        );
    }
    for (index, entry) in feed.entries.into_iter().take(MAX_ENTRIES).enumerate() {
        let position = index + 1;
        let identity = if entry.id.trim().is_empty() {
            format!("snapshot-{digest}-{position}")
        } else {
            format!("id-{}", sha256_hex(entry.id.as_bytes()))
        };
        let fields = documents(&entry, retention, source_id, &identity);
        let mut item = FeedEntry {
            position,
            item_id: safe_item_id(&entry.id),
            item_id_locator: None,
            title_locator: None,
            published_at: None,
            updated_at: None,
            links: Vec::new(),
            fields,
        };
        if retention == FeedRetention::Fields {
            item.published_at = entry.published.map(|date| date.timestamp().to_string());
            if matches!(kind, FeedKind::Atom) {
                item.updated_at = entry.updated.map(|date| date.timestamp().to_string());
            }
            item.links = discover(
                entry.links.iter().chain(
                    entry
                        .content
                        .iter()
                        .filter_map(|content| content.src.as_ref()),
                ),
            );
        }
        result.entries.push(item);
    }
    result.feed_sha256 = Some(digest);
    Ok(result)
}

fn model(input: &str, base: Option<&str>) -> Result<feed_rs::model::Feed, FeedError> {
    if input.len() > MAX_XML_BYTES {
        return Err(FeedError("input_too_large"));
    }
    crate::xml::validate_xml(input, &["rss", "feed"]).map_err(|reason| {
        FeedError(match reason {
            "invalid_xml" => "invalid_feed_xml",
            "unsupported_xml_root" => "unsupported_feed_format",
            other => other,
        })
    })?;
    feed_rs::parser::Builder::new()
        .base_uri(base)
        .id_generator(|_, _, _| String::new())
        .build()
        .parse(input.as_bytes())
        .map_err(|_| FeedError("invalid_feed"))
}

/// Approved Hacker News feed URL.
pub const HACKER_NEWS_RSS: &str = "https://news.ycombinator.com/rss";

/// Parses only titles with an unambiguous numeric Hacker News story ID.
///
/// # Errors
/// Returns a reason if the feed is malformed, unsupported, or misaligned.
pub fn parse_hacker_news_rss(input: &str) -> Result<ParsedFeed, FeedError> {
    parse_hacker_news(input, false)
}

/// Reads Hacker News RSS story IDs and publisher links for crawl discovery.
///
/// # Errors
///
/// Returns the same feed and alignment errors as the title importer.
pub fn parse_hacker_news_crawl_seeds(input: &str) -> Result<ParsedFeed, FeedError> {
    parse_hacker_news(input, true)
}

fn parse_hacker_news(input: &str, crawl_links: bool) -> Result<ParsedFeed, FeedError> {
    let feed = model(input, Some(HACKER_NEWS_RSS))?;
    if feed.feed_type != FeedType::RSS2 {
        return Err(FeedError("unexpected_feed_format"));
    }
    let comments = rss_comments(input).map_err(FeedError)?;
    if comments.len() != feed.entries.len() {
        return Err(FeedError("rss_entry_alignment_failed"));
    }
    let mut seen = HashSet::new();
    let mut entries = Vec::new();
    for (index, (entry, comments_id)) in feed
        .entries
        .iter()
        .zip(comments)
        .take(MAX_ENTRIES)
        .enumerate()
    {
        let (id, locator) = match (story_id(&entry.id), comments_id) {
            (Some(guid), Some(comments)) if guid != comments => continue,
            (_, Some(comments)) => (comments, "comments"),
            (Some(guid), None) => (guid, "guid"),
            _ => continue,
        };
        let Some(title) = entry.title.as_ref() else {
            continue;
        };
        let Some(text) = normalize_field(&title.content, title.content_type.as_str()) else {
            continue;
        };
        if !seen.insert(id) {
            continue;
        }
        let document = DocumentVersion::from_normalized(
            &format!("{HACKER_NEWS_RSS}#story-{id}"),
            title.content.as_bytes(),
            "hn-rss-title-v1",
            text,
        )
        .map_err(|_| FeedError("invalid_document_version"))?;
        entries.push(FeedEntry {
            position: index + 1,
            item_id: Some(id.to_string()),
            item_id_locator: Some(locator),
            title_locator: Some(format!("rss.channel.item[{}].title", index + 1)),
            published_at: None,
            updated_at: None,
            links: if crawl_links {
                discover(
                    entry
                        .links
                        .iter()
                        .filter(|link| link.rel.as_deref().is_none_or(|rel| rel == "alternate")),
                )
                .into_iter()
                .take(1)
                .collect()
            } else {
                Vec::new()
            },
            fields: vec![(FeedField::Title, document)],
        });
    }
    if entries.is_empty() {
        return Err(FeedError("no_story_titles_found"));
    }
    Ok(ParsedFeed {
        kind: FeedKind::Rss2,
        entries_seen: feed.entries.len(),
        entries_truncated: feed.entries.len() > MAX_ENTRIES,
        feed_sha256: None,
        pagination: Vec::new(),
        entries,
    })
}

fn documents(
    entry: &Entry,
    retention: FeedRetention,
    source_id: &str,
    identity: &str,
) -> Vec<(FeedField, DocumentVersion)> {
    let title = entry
        .title
        .as_ref()
        .map(|text| (text.content.as_str(), text.content_type.as_str()));
    let summary = entry
        .summary
        .as_ref()
        .map(|text| (text.content.as_str(), text.content_type.as_str()));
    let content = entry
        .content
        .as_ref()
        .and_then(|content| Some((content.body.as_deref()?, content.content_type.as_str())));
    let field_limit = if retention == FeedRetention::TitleOnly {
        1
    } else {
        3
    };
    [
        (FeedField::Title, title),
        (FeedField::Summary, summary),
        (FeedField::Content, content),
    ]
    .into_iter()
    .take(field_limit)
    .filter_map(|(field, input)| {
        let (raw, media_type) = input?;
        let text = normalize_field(raw, media_type)?;
        let version = field.version();
        let id = format!("{source_id}#feed-entry:{identity}:{version}");
        let document = DocumentVersion::from_normalized(&id, raw.as_bytes(), version, text).ok()?;
        Some((field, document))
    })
    .collect()
}

fn safe_item_id(id: &str) -> Option<String> {
    if id.trim().is_empty() || id.len() > 2048 || id.chars().any(char::is_control) {
        return None;
    }
    if let Ok(url) = Url::parse(id)
        && (url.query().is_some() || !url.username().is_empty() || url.password().is_some())
    {
        return None;
    }
    Some(id.to_owned())
}

fn discover<'a>(links: impl Iterator<Item = &'a Link>) -> Vec<FeedLink> {
    links
        .take(MAX_LINKS)
        .map(|link| {
            let (url, reason) = match discovery_url(&link.href) {
                Ok(url) => (Some(url.into()), None),
                Err(reason) => (None, Some(reason.to_owned())),
            };
            let relation = match link.rel.as_deref() {
                None => "alternate",
                Some(
                    relation @ ("alternate" | "related" | "self" | "enclosure" | "via" | "next"
                    | "prev" | "previous"),
                ) => relation,
                Some(_) => "other",
            }
            .to_owned();
            FeedLink {
                relation,
                url,
                reason,
            }
        })
        .collect()
}

fn normalize_field(raw: &str, media_type: &str) -> Option<String> {
    let format = match media_type.split(';').next()?.trim() {
        "text/plain" => InputFormat::Text,
        "text/html" | "application/xhtml+xml" => InputFormat::Html,
        _ => return None,
    };
    format
        .normalize_text(raw)
        .ok()
        .filter(|text| !text.is_empty())
}

fn discovery_url(input: &str) -> Result<Url, &'static str> {
    let mut url = Url::parse(input).map_err(|err| match err {
        url::ParseError::RelativeUrlWithoutBase => "unresolved_relative_url",
        _ => "invalid_url",
    })?;
    if !matches!(url.scheme(), "http" | "https") || url.host_str().is_none() {
        return Err("unsupported_link_scheme");
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err("link_credentials_withheld");
    }
    if url.query().is_some() {
        return Err("link_query_withheld");
    }
    url.set_fragment(None);
    Ok(url)
}

fn rss_comments(input: &str) -> Result<Vec<Option<u64>>, &'static str> {
    // The feed model merges identical comment and item URLs. Read the declared
    // comments field itself so a link to another story cannot become this item's ID.
    let mut reader = Reader::from_str(input);
    let mut path = Vec::<String>::new();
    let mut ids = Vec::new();
    let mut comments_seen = false;
    loop {
        match reader.read_event().map_err(|_| "invalid_feed_xml")? {
            Event::Start(element) => {
                let name = element.name();
                let tag = name.as_ref();
                if tag == "comments" && path == ["rss", "channel", "item"] {
                    let value = reader.read_text(name).map_err(|_| "invalid_feed_xml")?;
                    if let Some(id) = ids.last_mut() {
                        *id = if comments_seen {
                            None
                        } else {
                            quick_xml::escape::unescape(&value)
                                .ok()
                                .and_then(|text| story_id(text.trim()))
                        };
                    }
                    comments_seen = true;
                    continue;
                }
                if tag == "item" && path == ["rss", "channel"] {
                    ids.push(None);
                    comments_seen = false;
                }
                path.push(tag.to_owned());
            }
            Event::Empty(element) => match element.name().as_ref() {
                "item" if path == ["rss", "channel"] => ids.push(None),
                "comments" if path == ["rss", "channel", "item"] => {
                    if let Some(id) = ids.last_mut() {
                        *id = None;
                    }
                    comments_seen = true;
                }
                _ => {}
            },
            Event::End(_) => {
                path.pop();
            }
            Event::Eof => return Ok(ids),
            _ => {}
        }
    }
}

fn story_id(locator: &str) -> Option<u64> {
    let url = Url::parse(locator).ok()?;
    if !matches!(url.scheme(), "http" | "https")
        || url.host_str() != Some("news.ycombinator.com")
        || url.port().is_some()
        || url.path() != "/item"
        || !url.username().is_empty()
        || url.password().is_some()
        || url.fragment().is_some()
    {
        return None;
    }
    let id = url.query()?.strip_prefix("id=")?;
    if id.is_empty() || !id.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    id.parse::<u64>().ok().filter(|id| *id > 0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::xml::{MAX_XML_DEPTH, MAX_XML_EVENTS};

    #[test]
    fn hacker_news_keeps_only_titles_with_unambiguous_story_ids() {
        let rss = r#"<rss version="2.0"><channel><title>Hacker News</title>
          <item><title>Café inspection on 2026-11-27</title>
            <link>https://news.ycombinator.com/item?id=11</link>
            <comments>https://news.ycombinator.com/item?id=11</comments>
            <description>Unretained summary contains 3 kg.</description></item>
          <item><title>Other story</title><link>https://news.ycombinator.com/item?id=11</link>
            <comments>https://news.ycombinator.com/item?id=12</comments></item>
          <item><title>Conflicting identity</title><guid>https://news.ycombinator.com/item?id=13</guid>
            <comments>https://news.ycombinator.com/item?id=14</comments></item>
          <item><title>Unverified link</title><link>https://news.ycombinator.com/item?id=15</link></item>
          <item><title>GUID fallback</title><guid>https://news.ycombinator.com/item?id=16</guid></item>
        </channel></rss>"#;
        let parsed = parse_hacker_news_rss(rss).unwrap();
        assert_eq!(parsed.entries_seen, 5);
        assert!(!parsed.entries_truncated);
        assert!(parsed.feed_sha256.is_none());
        let observed: Vec<_> = parsed
            .entries
            .iter()
            .map(|entry| {
                assert!(entry.links.is_empty() && entry.published_at.is_none());
                assert_eq!(entry.fields.len(), 1);
                (
                    entry.item_id.as_deref(),
                    entry.item_id_locator,
                    entry.fields[0].1.text(),
                )
            })
            .collect();
        assert_eq!(
            observed,
            [
                (
                    Some("11"),
                    Some("comments"),
                    "Café inspection on 2026-11-27"
                ),
                (Some("12"), Some("comments"), "Other story"),
                (Some("16"), Some("guid"), "GUID fallback"),
            ]
        );
    }

    #[test]
    fn rejects_unsupported_and_over_budget_xml() {
        for (xml, reason) in [
            ("<!DOCTYPE rss><rss/>", "xml_doctype_disallowed"),
            ("<rss><channel></rss>", "invalid_feed_xml"),
            ("<rss>&custom;</rss>", "unsupported_xml_entity"),
            (
                "<?xml version='1.0' encoding='ISO-8859-1'?><rss/>",
                "unsupported_xml_encoding",
            ),
        ] {
            assert_eq!(
                parse_feed("feed", xml, None, FeedRetention::Fields)
                    .unwrap_err()
                    .code(),
                reason
            );
        }
        let deep = format!(
            "<rss>{}{}</rss>",
            "<a>".repeat(MAX_XML_DEPTH),
            "</a>".repeat(MAX_XML_DEPTH)
        );
        assert_eq!(
            parse_feed("feed", &deep, None, FeedRetention::Fields)
                .unwrap_err()
                .code(),
            "xml_depth_limit"
        );
        let event_heavy = format!("<rss>{}</rss>", "<a/>".repeat(MAX_XML_EVENTS));
        assert_eq!(
            parse_feed("feed", &event_heavy, None, FeedRetention::Fields)
                .unwrap_err()
                .code(),
            "xml_event_limit"
        );
        let oversized = " ".repeat(MAX_XML_BYTES + 1);
        assert_eq!(
            parse_feed("feed", &oversized, None, FeedRetention::Fields)
                .unwrap_err()
                .code(),
            "input_too_large"
        );
    }
}
