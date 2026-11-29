//! Source-specific title extraction for the approved Hacker News API and front page.

use std::collections::HashSet;

use html2text::{Handle, RcDom, config, render::TrivialDecorator};
use serde::Deserialize;

use crate::{
    DocumentVersion, InputFormat,
    feeds::{FeedEntry, FeedField},
    html::{attribute, elements, has_tag},
};

/// Hacker News front page URL.
pub const FRONT_PAGE: &str = "https://news.ycombinator.com/";
/// Documented Hacker News top-stories index.
pub const API_INDEX: &str = "https://hacker-news.firebaseio.com/v0/topstories.json";

#[derive(Deserialize)]
struct Item {
    id: u64,
    #[serde(rename = "type")]
    kind: Option<String>,
    title: Option<String>,
    #[serde(default)]
    dead: bool,
    #[serde(default)]
    deleted: bool,
}

/// Normalizes the title of a requested API item. Other item fields are discarded.
///
/// # Errors
/// Returns a stable reason for invalid JSON, missing or unavailable items, and missing titles.
pub fn parse_api_title(input: &str, id: u64, position: usize) -> Result<FeedEntry, &'static str> {
    let item = serde_json::from_str::<Option<Item>>(input)
        .map_err(|_| "invalid_json")?
        .ok_or("item_missing")?;
    if item.id != id {
        return Err("unexpected_item_id");
    }
    if item.dead || item.deleted {
        return Err("item_unavailable");
    }
    if item.kind.as_deref() != Some("story") {
        return Err("unsupported_item_type");
    }
    let title = item.title.ok_or("missing_title")?;
    let text = InputFormat::Html
        .normalize_text(&title)
        .map_err(|_| "normalization_failed")?;
    if text.is_empty() {
        return Err("empty_text");
    }
    let url = format!("https://hacker-news.firebaseio.com/v0/item/{id}.json");
    let document = DocumentVersion::from_normalized(&url, title.as_bytes(), "hn-title-v1", text)
        .map_err(|_| "invalid_document_version")?;
    Ok(title_entry(
        id,
        position,
        "/id",
        "/title".to_owned(),
        document,
    ))
}

/// Reads scored story titles from the fixed front page without following links.
///
/// # Errors
/// Returns a stable reason if HTML parsing fails or no usable titles are found.
pub fn parse_front_page(input: &str, limit: usize) -> Result<Vec<FeedEntry>, &'static str> {
    let renderer = config::with_decorator(TrivialDecorator::new()).no_table_borders();
    let page = renderer
        .parse_html(input.as_bytes())
        .map_err(|_| "normalization_failed")?;
    let scored: HashSet<u64> = elements(&page.document)
        .filter_map(|node| {
            element(&node, "span", "score")
                .then(|| attribute(&node, "id"))??
                .strip_prefix("score_")?
                .parse()
                .ok()
        })
        .collect();

    let mut seen = HashSet::new();
    let mut entries = Vec::new();
    let mut fragment = RcDom::default();
    for (index, row) in elements(&page.document)
        .filter(|node| element(node, "tr", "athing"))
        .enumerate()
    {
        if entries.len() >= limit {
            break;
        }
        let Some(id) = attribute(&row, "id").and_then(|id| id.parse::<u64>().ok()) else {
            continue;
        };
        if id == 0 || !scored.contains(&id) || seen.contains(&id) {
            continue;
        }
        let Some(title) = elements(&row)
            .find(|node| element(node, "span", "titleline"))
            .and_then(|node| {
                node.children
                    .borrow()
                    .iter()
                    .find(|child| element(child, "a", ""))
                    .cloned()
            })
        else {
            continue;
        };
        fragment.document = title;
        let text = renderer
            .dom_to_render_tree(&fragment)
            .and_then(|tree| renderer.render_to_string(tree, 4096))
            .map_err(|_| "normalization_failed")?
            .trim()
            .to_owned();
        if text.is_empty() {
            continue;
        }
        seen.insert(id);
        let document = DocumentVersion::from_normalized(
            &format!("{FRONT_PAGE}#story-{id}"),
            text.as_bytes(),
            "hn-front-page-title-v1",
            text.clone(),
        )
        .map_err(|_| "invalid_document_version")?;
        entries.push(title_entry(
            id,
            index + 1,
            "tr.athing@id",
            format!("tr[id=\"{id}\"] .titleline > a"),
            document,
        ));
    }
    if entries.is_empty() {
        return Err("no_story_titles_found");
    }
    Ok(entries)
}

fn title_entry(
    id: u64,
    position: usize,
    id_locator: &'static str,
    title_locator: String,
    document: DocumentVersion,
) -> FeedEntry {
    FeedEntry {
        position,
        item_id: Some(id.to_string()),
        item_id_locator: Some(id_locator),
        title_locator: Some(title_locator),
        published_at: None,
        updated_at: None,
        links: Vec::new(),
        fields: vec![(FeedField::Title, document)],
    }
}

fn element(node: &Handle, tag: &str, class: &str) -> bool {
    has_tag(node, tag)
        && (class.is_empty()
            || attribute(node, "class")
                .is_some_and(|classes| classes.split_ascii_whitespace().any(|name| name == class)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_only_scored_story_titles_and_retains_exact_selectors() {
        let html = r#"
          <table>
            <tr class="athing submission" id="12"><td><span class="titleline">
              <a href="https://example.test/article">The caf&eacute; uses 20 kWh</a><span>external-site</span>
            </span></td></tr>
            <tr><td><span class="score" id="score_12">18 points</span> hidden-user</td></tr>
            <tr class="athing" id="13"><td><span class="titleline"><a>Unscored job entry</a></span></td></tr>
          </table>
          <script src="https://example.test/private"></script>
        "#;
        let entries = parse_front_page(html, 30).unwrap();
        assert_eq!(entries.len(), 1);
        let entry = &entries[0];
        assert_eq!(entry.item_id.as_deref(), Some("12"));
        assert_eq!(
            entry.title_locator.as_deref(),
            Some("tr[id=\"12\"] .titleline > a")
        );
        assert_eq!(entry.fields[0].1.text(), "The café uses 20 kWh");
        assert!(entry.links.is_empty());
    }

    #[test]
    fn validates_api_id_type_and_visibility_before_normalizing_the_title() {
        let input = r#"{"id":12,"type":"story","title":"The caf&eacute; uses 20 kWh","text":"withhold","url":"https://example.test","time":12}"#;
        let entry = parse_api_title(input, 12, 1).unwrap();
        assert_eq!(entry.item_id.as_deref(), Some("12"));
        assert_eq!(entry.title_locator.as_deref(), Some("/title"));
        assert_eq!(entry.fields[0].1.text(), "The café uses 20 kWh");
        assert!(entry.links.is_empty() && entry.published_at.is_none());
        for (input, id, reason) in [
            (input, 13, "unexpected_item_id"),
            (
                r#"{"id":12,"type":"job","title":"Job"}"#,
                12,
                "unsupported_item_type",
            ),
            (
                r#"{"id":12,"type":"story","title":"Dead story","dead":true}"#,
                12,
                "item_unavailable",
            ),
            ("null", 12, "item_missing"),
        ] {
            assert_eq!(parse_api_title(input, id, 1).unwrap_err(), reason);
        }
    }
}
