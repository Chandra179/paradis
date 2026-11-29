//! Operator-configured, bounded article crawls.

use std::collections::{BTreeMap, HashMap, VecDeque};

use extraction::{
    Extractor, InputFormat, PageDecision,
    discovery::{DiscoveryFormat, discover},
    feeds::parse_hacker_news_crawl_seeds,
    reported_value::{
        NliClassifier, analyze_reported_values_with_nli, documents_from_crawl_report,
    },
    sha256_hex,
    source_registry::{AcquisitionMode, RetentionMode, SourcePolicy, SourceRegistry},
};
use reqwest::Url;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use super::*;

const MAX_QUEUE: usize = 100;
const MAX_REQUESTS: usize = 40;
const MAX_PAGE_REQUESTS: usize = 20;
const MAX_DEPTH: u8 = 3;
const MAX_URL_BYTES: usize = 2048;

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    seed: Seed,
    registry: SourceRegistry,
    #[serde(default = "default_depth")]
    max_depth: u8,
    #[serde(default = "default_page_requests")]
    max_pages: usize,
    #[serde(default)]
    source_credits: BTreeMap<String, SourceCredit>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct SourceCredit {
    credit: String,
    policy_url: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    license_url: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    contributors_url: Option<String>,
}

const fn default_depth() -> u8 {
    1
}

const fn default_page_requests() -> usize {
    10
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
enum Seed {
    Html { url: String },
    HackerNewsRss,
}

impl Seed {
    fn target(&self) -> (&str, Target, AcquisitionMode) {
        match self {
            Self::Html { url } => (url, Target::Page, AcquisitionMode::HttpGet),
            Self::HackerNewsRss => (HACKER_NEWS_RSS, Target::Rss, AcquisitionMode::Feed),
        }
    }
}

impl Profile {
    fn validate(&self) -> Result<Url, io::Error> {
        let invalid = |message| io::Error::new(io::ErrorKind::InvalidInput, message);
        if self.max_depth > MAX_DEPTH || self.max_pages > MAX_PAGE_REQUESTS {
            return Err(invalid("max_depth must be 0–3 and max_pages must be 0–20"));
        }
        let mut origins = std::collections::HashSet::new();
        let mut sources = std::collections::HashSet::new();
        if self.registry.schema_version != 1
            || self.registry.sources.is_empty()
            || self.registry.sources.len() > 20
            || self.registry.sources.iter().any(|policy| {
                !safe_url(&policy.origin)
                    .is_some_and(|url| url.origin().ascii_serialization() == policy.origin)
                    || !origins.insert(&policy.origin)
                    || !sources.insert(&policy.source_id)
                    || policy.source_id.trim().is_empty()
                    || policy.source_id.len() > 128
                    || policy.source_id.chars().any(char::is_control)
                    || policy.permitted_modes.is_empty()
                    || policy.allowed_paths.is_empty()
                    || policy.allowed_paths.len() > 50
                    || policy.allowed_paths.iter().any(|path| {
                        path.len() > 512
                            || !path.starts_with('/')
                            || path.contains(['?', '#', '\\'])
                            || path.chars().any(char::is_control)
                    })
                    || !(1..=MAX_REQUESTS).contains(&policy.max_requests)
                    || policy.crawl_delay_seconds > MAX_INLINE_DELAY.as_secs()
            })
        {
            return Err(invalid("invalid crawl registry or source limits"));
        }
        if self.source_credits.keys().any(|id| !sources.contains(id)) {
            return Err(invalid("source credit refers to an unknown source ID"));
        }
        let (seed, _, mode) = self.seed.target();
        let url = safe_url(seed).ok_or_else(|| invalid("invalid seed URL"))?;
        self.registry
            .check(&url, mode)
            .map_err(|_| invalid("seed must be permitted by the source registry"))?;
        Ok(url)
    }
}

fn safe_url(value: &str) -> Option<Url> {
    if value.len() > MAX_URL_BYTES || value.chars().any(char::is_control) {
        return None;
    }
    let mut url = Url::parse(value).ok()?;
    let host = url.host_str()?;
    if url.scheme() != "https"
        || url.port().is_some()
        || host.trim_matches(['[', ']']).parse::<IpAddr>().is_ok()
        || !host.contains('.')
        || host.ends_with('.')
        || !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
    {
        return None;
    }
    url.set_fragment(None);
    Some(url)
}

#[derive(Debug, Serialize)]
struct LinkObservation {
    parent_url: String,
    story_id: Option<String>,
    locator: String,
    depth: u8,
    url: Option<String>,
    reason: Option<String>,
    page_index: Option<usize>,
}

#[derive(Debug)]
struct Pending {
    url: Url,
    depth: u8,
    parent_url: Option<String>,
    story_id: Option<String>,
    target: Target,
    mode: AcquisitionMode,
}

struct CrawlRequest<'a> {
    url: &'a Url,
    delay: Duration,
    robots_expiry: Option<Instant>,
}

#[derive(Debug, Serialize)]
struct Page {
    url: String,
    source_id: String,
    parent_url: Option<String>,
    story_id: Option<String>,
    depth: u8,
    fetch_disposition: &'static str,
    fetch_reason: Option<&'static str>,
    acquisition: AcquisitionTrace,
    screening: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    source_credit: Option<SourceCredit>,
    extraction: Option<ExtractionOutcome>,
}

#[derive(Debug, Serialize)]
struct ExtractionOutcome {
    disposition: &'static str,
    reason: Option<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    document: Option<Value>,
}

#[derive(Debug, Serialize)]
struct Report {
    schema_version: u8,
    profile_sha256: String,
    started_at_unix_ms: u64,
    finished_at_unix_ms: u64,
    max_depth: u8,
    max_pages: usize,
    outbound_requests: usize,
    publisher_page_requests: usize,
    pages: Vec<Page>,
    links: Vec<LinkObservation>,
}

struct Crawl<'a> {
    profile: &'a Profile,
    minimum_delay: fn(&SourcePolicy) -> Duration,
    report: Report,
    queue: VecDeque<Pending>,
    known: HashMap<Url, usize>,
    requests_by_origin: HashMap<String, usize>,
    robots: HashMap<String, CachedRules>,
}

/// Runs a validated JSON crawl profile using the server's network controls.
/// The result includes normalized evidence only for sources that permit retention.
///
/// # Errors
///
/// Returns an error for an invalid profile or an internal acquisition failure.
pub async fn run_profile(
    pool: &SqlitePool,
    profile: &str,
    question: &str,
    classifier: Option<&mut dyn NliClassifier>,
) -> Result<Value, Box<dyn std::error::Error>> {
    if question.trim().is_empty() || question.len() > 2_000 {
        return Err("question must contain 1–2,000 UTF-8 bytes".into());
    }
    if profile.len() > 128 * 1024 {
        return Err("crawl profile exceeds 128 KiB".into());
    }
    let profile: Value = serde_json::from_str(profile)?;
    if profile["registry"]["sources"]
        .as_array()
        .is_some_and(|sources| {
            sources
                .iter()
                .any(|source| source.get("retention").is_none())
        })
    {
        return Err("every crawl source must explicitly set retention".into());
    }
    let profile: Profile = serde_json::from_value(profile)?;
    let mut report = serde_json::to_value(run(pool, &profile, minimum_delay, live_fetch).await?)?;
    let documents = documents_from_crawl_report(&report).map_err(std::io::Error::other)?;
    report["reported_value_analysis"] = serde_json::to_value(
        analyze_reported_values_with_nli(question, &documents, classifier)
            .map_err(std::io::Error::other)?,
    )?;
    report["question"] = Value::String(question.trim().to_owned());
    Ok(report)
}

fn minimum_delay(policy: &SourcePolicy) -> Duration {
    let delay = Duration::from_secs(policy.crawl_delay_seconds.max(1));
    if policy.origin == ORIGIN {
        delay.max(MIN_DELAY)
    } else {
        delay
    }
}

async fn live_fetch(target: Target, url: Url) -> Result<Reply, Failure> {
    let host = url.host_str().ok_or(Failure::restrict("unsafe_url"))?;
    let client = client(host).map_err(|_| Failure::defer("client_unavailable"))?;
    fetch_url(&client, target, url.as_str()).await
}

async fn run<F, Fut>(
    pool: &SqlitePool,
    profile: &Profile,
    minimum_delay: fn(&SourcePolicy) -> Duration,
    mut fetch: F,
) -> Result<Report, Box<dyn std::error::Error>>
where
    F: FnMut(Target, Url) -> Fut,
    Fut: Future<Output = Result<Reply, Failure>>,
{
    let seed = profile.validate()?;
    let (_, target, mode) = profile.seed.target();
    let mut crawl = Crawl {
        profile,
        minimum_delay,
        report: Report {
            schema_version: 1,
            profile_sha256: sha256_hex(&serde_json::to_vec(profile)?),
            started_at_unix_ms: timestamp_ms(),
            finished_at_unix_ms: 0,
            max_depth: profile.max_depth,
            max_pages: profile.max_pages,
            outbound_requests: 0,
            publisher_page_requests: 0,
            pages: Vec::new(),
            links: Vec::new(),
        },
        queue: VecDeque::from([Pending {
            url: seed.clone(),
            depth: 0,
            parent_url: None,
            story_id: None,
            target,
            mode,
        }]),
        known: HashMap::from([(seed, 0)]),
        requests_by_origin: HashMap::new(),
        robots: HashMap::new(),
    };
    let extractor = Extractor::new()?;
    while let Some(next) = crawl.queue.pop_front() {
        let policy = profile.registry.check(&next.url, next.mode)?;
        let capture = crawl
            .capture(pool, &next, policy, &mut fetch)
            .await
            .map_err(|error| io::Error::other(format!("crawl acquisition failed: {error:?}")))?;
        let mut page = Page {
            url: next.url.to_string(),
            source_id: policy.source_id.clone(),
            parent_url: next.parent_url.clone(),
            story_id: next.story_id.clone(),
            depth: next.depth,
            fetch_disposition: capture.disposition,
            fetch_reason: capture.reason,
            acquisition: capture.trace,
            screening: None,
            source_credit: profile.source_credits.get(&policy.source_id).cloned(),
            extraction: None,
        };
        if let Some(body) = capture.content {
            crawl.handle_body(&next, policy, &extractor, &mut page, &body);
        }
        crawl.report.pages.push(page);
    }
    crawl.report.finished_at_unix_ms = timestamp_ms();
    Ok(crawl.report)
}

impl Crawl<'_> {
    async fn capture<F, Fut>(
        &mut self,
        pool: &SqlitePool,
        next: &Pending,
        policy: &SourcePolicy,
        fetch: &mut F,
    ) -> Result<Capture<String>, AppError>
    where
        F: FnMut(Target, Url) -> Fut,
        Fut: Future<Output = Result<Reply, Failure>>,
    {
        let mut trace = AcquisitionTrace {
            policy: "operator-article-crawl-v1".to_owned(),
            robots: None,
            requests: Vec::new(),
        };
        let result = self
            .capture_body(pool, next, policy, &mut trace, fetch)
            .await?;
        Ok(Capture::from_result(trace, result))
    }

    async fn capture_body<F, Fut>(
        &mut self,
        pool: &SqlitePool,
        next: &Pending,
        policy: &SourcePolicy,
        trace: &mut AcquisitionTrace,
        fetch: &mut F,
    ) -> Result<Result<String, Failure>, AppError>
    where
        F: FnMut(Target, Url) -> Fut,
        Fut: Future<Output = Result<Reply, Failure>>,
    {
        let publisher = next.depth > 0;
        if publisher && self.report.publisher_page_requests >= self.profile.max_pages {
            return Ok(Err(Failure::defer("publisher_page_budget")));
        }
        let origin = &policy.origin;
        let minimum = (self.minimum_delay)(policy);
        if self
            .robots
            .get(origin)
            .is_none_or(|rules| rules.expires <= Instant::now())
        {
            self.robots.remove(origin);
            let robots = next
                .url
                .join("/robots.txt")
                .map_err(|_| AppError::Internal)?;
            let reply = match self
                .send(
                    pool,
                    trace,
                    policy,
                    CrawlRequest {
                        url: &robots,
                        delay: minimum,
                        robots_expiry: None,
                    },
                    || fetch(Target::Robots, robots.clone()),
                )
                .await?
            {
                Ok(reply) => reply,
                Err(failure) => return Ok(Err(failure)),
            };
            let body = match reply.body {
                Ok(body) => body,
                Err(failure) => return Ok(Err(failure)),
            };
            let parsed = Robots::parse(body.as_bytes(), AGENT);
            let delay = minimum.max(parsed.crawl_delay().unwrap_or_default());
            if delay > minimum {
                extend_cooldown(pool, origin, delay).await?;
            }
            let ttl = robots_ttl(&reply.headers);
            let now = timestamp_ms();
            self.robots.insert(
                origin.to_owned(),
                CachedRules {
                    parsed,
                    decision: RobotsDecision {
                        url: robots.to_string(),
                        status: reply.status,
                        allowed: false,
                        checked_at_unix_ms: now,
                        expires_at_unix_ms: now.saturating_add(ttl.as_millis() as u64),
                        crawl_delay_seconds: delay.as_secs_f64(),
                    },
                    expires: Instant::now() + ttl,
                    delay,
                },
            );
        }

        let rules = self.robots.get(origin).ok_or(AppError::Internal)?;
        let allowed = rules.parsed.is_allowed(next.url.path());
        trace.robots = Some(RobotsDecision {
            allowed,
            ..rules.decision.clone()
        });
        if !allowed {
            return Ok(Err(Failure::restrict("robots_disallowed")));
        }
        if rules.delay > MAX_INLINE_DELAY {
            return Ok(Err(Failure::defer("crawl_delay_exceeds_inline_wait")));
        }
        // A freshly fetched no-cache policy authorizes one operation. It
        // cannot be reused because its cache entry immediately expires.
        let expiry = (rules.decision.expires_at_unix_ms > rules.decision.checked_at_unix_ms)
            .then_some(rules.expires);
        let before = trace.requests.len();
        let reply = self
            .send(
                pool,
                trace,
                policy,
                CrawlRequest {
                    url: &next.url,
                    delay: rules.delay,
                    robots_expiry: expiry,
                },
                || fetch(next.target, next.url.clone()),
            )
            .await?;
        if publisher && trace.requests.len() > before {
            self.report.publisher_page_requests += 1;
        }
        Ok(reply.and_then(|reply| reply.body))
    }

    async fn send<Fut>(
        &mut self,
        pool: &SqlitePool,
        trace: &mut AcquisitionTrace,
        policy: &SourcePolicy,
        request: CrawlRequest<'_>,
        fetch: impl FnOnce() -> Fut,
    ) -> Result<Result<Reply, Failure>, AppError>
    where
        Fut: Future<Output = Result<Reply, Failure>>,
    {
        if self.report.outbound_requests >= MAX_REQUESTS {
            return Ok(Err(Failure::defer("run_request_budget")));
        }
        let count = self
            .requests_by_origin
            .entry(policy.origin.clone())
            .or_default();
        if *count >= policy.max_requests {
            return Ok(Err(Failure::defer("source_request_budget")));
        }
        let wait: f64 = sqlx::query_scalar(
            "SELECT COALESCE((SELECT MAX(0.0, next_request_at - unixepoch('subsec'))              FROM acquisition_cooldowns WHERE origin = ?), 0.0)",
        ).bind(&policy.origin).fetch_one(pool).await?;
        if wait > MAX_INLINE_DELAY.as_secs_f64() {
            return Ok(Err(Failure::defer("origin_cooldown")));
        }
        if wait > 0.0 {
            tokio::time::sleep(Duration::from_secs_f64(wait) + Duration::from_millis(10)).await;
        }
        if request
            .robots_expiry
            .is_some_and(|expiry| Instant::now() >= expiry)
        {
            return Ok(Err(Failure::defer("robots_policy_expired")));
        }
        let before = trace.requests.len();
        let result = observe_request(
            pool,
            trace,
            &policy.origin,
            request.url.as_str(),
            None,
            request.delay,
            fetch,
        )
        .await?;
        if trace.requests.len() > before {
            *count += 1;
            self.report.outbound_requests += 1;
        }
        Ok(result)
    }

    fn handle_body(
        &mut self,
        next: &Pending,
        policy: &SourcePolicy,
        extractor: &Extractor,
        page: &mut Page,
        body: &str,
    ) {
        if matches!(next.target, Target::Rss) {
            match parse_hacker_news_crawl_seeds(body) {
                Ok(feed) => {
                    for entry in feed.entries {
                        let link = entry.links.first();
                        self.add_link(
                            next,
                            entry.item_id,
                            format!("rss.channel.item[{}].link", entry.position),
                            link.and_then(|link| link.url.as_deref()),
                            link.and_then(|link| link.reason.as_deref())
                                .or_else(|| link.is_none().then_some("missing_location")),
                        );
                    }
                }
                Err(error) => page.extraction = Some(outcome("skipped", Some(error.code()))),
            }
            return;
        }
        if policy.retention == RetentionMode::MetadataOnly {
            page.extraction = Some(outcome("withheld", Some("metadata_only")));
            return;
        }
        let Ok(inspection) = InputFormat::Html.inspect(next.url.as_str(), body) else {
            page.extraction = Some(outcome("skipped", Some("invalid_html")));
            return;
        };
        if let Some(screening) = inspection.page_screening {
            let (disposition, reason) = match screening.decision() {
                PageDecision::Skipped(reason) => ("skipped", Some(reason)),
                PageDecision::Uncertain(reason) => ("uncertain", Some(reason)),
                PageDecision::Eligible => ("eligible", None),
            };
            page.screening = Some(json!({
                "disposition": disposition,
                "reason": reason,
                "details": screening,
            }));
            if reason.is_some() {
                page.extraction = Some(outcome(disposition, reason));
                return;
            }
        }
        let Some(doc) = inspection.document else {
            page.extraction = Some(outcome("skipped", Some("empty_normalized_text")));
            return;
        };
        let Ok(extracted) = extractor.extract(&doc) else {
            page.extraction = Some(outcome("skipped", Some("extraction_failed")));
            return;
        };
        page.extraction = Some(ExtractionOutcome {
            disposition: "accepted",
            reason: extracted.candidates.is_empty().then_some("no_candidates"),
            document: Some(json!({
                "id": doc.id(),
                "normalized_text": doc.text(),
                "normalized_text_sha256": doc.normalized_text_sha256(),
                "normalizer_version": doc.normalizer_version(),
                "payload_sha256": doc.payload_sha256(),
                "candidates": extracted.candidates,
                "candidates_truncated": extracted.truncated,
            })),
        });
        if let Ok(discovery) = discover(
            &self.profile.registry,
            DiscoveryFormat::Html,
            next.url.as_str(),
            body,
        ) {
            for target in discovery.targets {
                // The frontier handles duplicates across all parents and records their page index.
                let reason = target
                    .reason
                    .as_deref()
                    .filter(|reason| !matches!(*reason, "duplicate" | "source_budget"));
                self.add_link(
                    next,
                    next.story_id.clone(),
                    format!("html.link[{}]", target.position),
                    target.url.as_deref(),
                    reason,
                );
            }
        }
    }

    fn add_link(
        &mut self,
        parent: &Pending,
        story_id: Option<String>,
        locator: String,
        value: Option<&str>,
        reason: Option<&str>,
    ) {
        let mut row = LinkObservation {
            parent_url: parent.url.to_string(),
            story_id,
            locator,
            depth: parent.depth + 1,
            url: None,
            reason: None,
            page_index: None,
        };
        let decision = self.enqueue(parent, &mut row, value, reason);
        row.reason = decision.err().map(str::to_owned);
        self.report.links.push(row);
    }

    fn enqueue<'a>(
        &mut self,
        parent: &Pending,
        row: &mut LinkObservation,
        value: Option<&str>,
        reason: Option<&'a str>,
    ) -> Result<(), &'a str> {
        let url = value
            .and_then(safe_url)
            .ok_or_else(|| reason.unwrap_or("unsafe_url"))?;
        let mode = AcquisitionMode::HttpGet;
        self.profile
            .registry
            .check(&url, mode)
            .map_err(|error| match error {
                extraction::source_registry::RegistryError::ModeNotPermitted => {
                    "mode_not_permitted"
                }
                extraction::source_registry::RegistryError::UnsafeUrl => "unsafe_url",
                _ => "outside_registry",
            })?;
        row.url = Some(url.to_string());
        if let Some(reason) = reason {
            return Err(reason);
        }
        if matches!(parent.target, Target::Page) && parent.url.origin() != url.origin() {
            return Err("cross_origin_nested_link");
        }
        if let Some(&index) = self.known.get(&url) {
            row.page_index = Some(index);
            return Err("duplicate");
        }
        if row.depth > self.profile.max_depth {
            return Err("depth_limit");
        }
        if self.known.len() >= MAX_QUEUE {
            return Err("queue_limit");
        }
        let index = self.known.len();
        self.known.insert(url.clone(), index);
        row.page_index = Some(index);
        self.queue.push_back(Pending {
            url,
            depth: row.depth,
            parent_url: Some(row.parent_url.clone()),
            story_id: row.story_id.clone(),
            target: Target::Page,
            mode,
        });
        Ok(())
    }
}

const fn outcome(disposition: &'static str, reason: Option<&'static str>) -> ExtractionOutcome {
    ExtractionOutcome {
        disposition,
        reason,
        document: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RSS: &str = r#"<?xml version="1.0"?>
      <rss version="2.0"><channel><title>Hacker News</title>
      <link>https://news.ycombinator.com/</link><description>Stories</description>
      <item><title>Main story</title><link>https://publisher.example/article</link><comments>https://news.ycombinator.com/item?id=11</comments></item>
      <item><title>Same article</title><link>https://publisher.example/article#heading</link><comments>https://news.ycombinator.com/item?id=12</comments></item>
      <item><title>Restricted publisher</title><link>https://other.example/story</link><comments>https://news.ycombinator.com/item?id=13</comments></item>
      <item><title>Blocked path</title><link>https://publisher.example/private</link><comments>https://news.ycombinator.com/item?id=14</comments></item>
      <item><title>Moved page</title><link>https://publisher.example/redirect</link><comments>https://news.ycombinator.com/item?id=15</comments></item>
      <item><title>Query withheld</title><link>https://publisher.example/query?token=example</link><comments>https://news.ycombinator.com/item?id=16</comments></item>
      </channel></rss>"#;
    const ARTICLE: &str = r#"<!doctype html><html><head><title>Gallery report</title></head>
      <body><nav>Navigation</nav><main><article><h1>Gallery report</h1>
      <p>The west gallery shelf supports a maximum load of 5 kg.</p>
      <p>The inspection report explains the measurements and safety checks for the gallery shelves.</p>
      <a href="/nested">More findings</a><a href="/no" rel="nofollow">Do not follow</a>
      </article></main></body></html>"#;
    const NESTED: &str = r#"<!doctype html><html><body><main><article><h1>Second report</h1>
      <p>The inspector independently confirmed the findings.</p><a href="/article">First report</a>
      </article></main></body></html>"#;

    fn profile(depth: u8) -> Profile {
        serde_json::from_value(json!({
            "seed": {"kind": "hacker_news_rss"},
            "max_depth": depth,
            "registry": {"schema_version": 1, "sources": [
                {"source_id":"hn","origin":ORIGIN,"allowed_paths":["/rss"],"permitted_modes":["feed"],
                 "max_requests":2,"crawl_delay_seconds":30,"retention":"metadata_only"},
                {"source_id":"publisher","origin":"https://publisher.example","allowed_paths":["/"],
                 "permitted_modes":["http_get"],"max_requests":10,"crawl_delay_seconds":1,"retention":"full"}
            ]}
        })).unwrap()
    }

    async fn fixture(profile: &Profile) -> (Value, Vec<String>) {
        let (_dir, pool) = test_db().await;
        let mut requests = Vec::new();
        let report = run(
            &pool,
            profile,
            |_| Duration::ZERO,
            |target, url| {
                requests.push(url.to_string());
                let (status, raw) = match (url.host_str(), url.path()) {
                    (_, "/robots.txt") => (200, "User-agent: *\nDisallow: /private\n"),
                    (Some(HOST), "/rss") => (200, RSS),
                    (_, "/article") => (200, ARTICLE),
                    (_, "/nested") => (200, NESTED),
                    (_, "/redirect") => (302, ""),
                    _ => panic!("unexpected fixture request: {url}"),
                };
                let headers = HeaderMap::new();
                std::future::ready(Ok(Reply {
                    status,
                    body: check_status(target, status, &headers).map(|()| raw.to_owned()),
                    headers,
                }))
            },
        )
        .await
        .unwrap();
        (serde_json::to_value(report).unwrap(), requests)
    }

    async fn test_db() -> (tempfile::TempDir, SqlitePool) {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("crawl.db");
        let pool = crate::db::connect(path.to_str().unwrap()).await.unwrap();
        crate::db::migrate(&pool).await.unwrap();
        (dir, pool)
    }

    fn successful_reply(content: impl Into<String>) -> Reply {
        Reply {
            status: 200,
            headers: HeaderMap::new(),
            body: Ok(content.into()),
        }
    }

    #[tokio::test]
    async fn follows_story_links_at_configured_depth_and_verifies_body_evidence() {
        for depth in 0..=3 {
            let (report, requests) = fixture(&profile(depth)).await;
            let links = report["links"].as_array().unwrap();
            assert_eq!(links[0]["story_id"], "11");
            assert_eq!(links[0]["locator"], "rss.channel.item[1].link");
            assert_eq!(links[2]["reason"], "outside_registry");
            assert!(links[2]["url"].is_null());
            assert_eq!(links[5]["reason"], "link_query_withheld");
            assert!(!report.to_string().contains("token=example"));
            assert_eq!(
                requests
                    .iter()
                    .filter(|url| url.ends_with("/article"))
                    .count(),
                usize::from(depth > 0)
            );
            assert_eq!(
                requests
                    .iter()
                    .filter(|url| url.ends_with("/nested"))
                    .count(),
                usize::from(depth > 1)
            );
            if depth == 0 {
                assert_eq!(report["pages"].as_array().unwrap().len(), 1);
                assert_eq!(links[0]["reason"], "depth_limit");
                continue;
            }
            assert_eq!(links[1]["reason"], "duplicate");
            assert_eq!(links[1]["story_id"], "12");
            assert_eq!(links[1]["page_index"], links[0]["page_index"]);
            let pages = report["pages"].as_array().unwrap();
            assert_eq!(pages[1]["story_id"], "11");
            assert_eq!(pages[2]["fetch_reason"], "robots_disallowed");
            assert_eq!(pages[3]["fetch_reason"], "redirect_outside_policy");
            assert!(links.iter().any(|link| link["reason"] == "nofollow"));
            assert!(requests.iter().all(|url| !url.contains("other.example")
                && !url.ends_with("/private")
                && !url.ends_with("/no")));
            let article = &pages[1]["extraction"]["document"];
            let text = article["normalized_text"].as_str().unwrap();
            let candidates = article["candidates"].as_array().unwrap();
            let evidence = &candidates
                .iter()
                .find(|candidate| candidate["value"]["kind"] == "quantity")
                .unwrap()["evidence"];
            let start = evidence["start_byte"].as_u64().unwrap() as usize;
            let end = evidence["end_byte"].as_u64().unwrap() as usize;
            assert_eq!(evidence["document_version_id"], article["id"]);
            assert_eq!(&text[start..end], "5 kg");
            assert_eq!(evidence["quote"], "5 kg");
            assert!(!report.to_string().contains("<article>"));
            if depth == 2 {
                assert_eq!(pages[4]["extraction"]["reason"], "no_candidates");
                assert_eq!(links.last().unwrap()["reason"], "duplicate");
                assert_eq!(links.last().unwrap()["page_index"], 1);
            }
        }
    }

    #[tokio::test]
    async fn enforces_request_budgets_and_metadata_retention() {
        let mut profile = profile(2);
        profile.max_pages = 1;
        profile.registry.sources[1].retention = RetentionMode::MetadataOnly;
        let (report, requests) = fixture(&profile).await;
        assert_eq!(report["pages"][1]["extraction"]["reason"], "metadata_only");
        assert!(report["pages"][1]["extraction"].get("document").is_none());
        assert!(!report.to_string().contains("5 kg"));
        assert_eq!(report["pages"][2]["fetch_reason"], "publisher_page_budget");
        assert_eq!(requests.len(), 4);

        profile.max_pages = 20;
        profile.registry.sources[1].max_requests = 1;
        let (report, requests) = fixture(&profile).await;
        assert_eq!(report["pages"][1]["fetch_reason"], "source_request_budget");
        assert_eq!(requests.len(), 3);
    }

    #[tokio::test]
    async fn supports_direct_seeds_and_validates_ports_and_depth() {
        let mut profile = profile(1);
        profile.seed = Seed::Html {
            url: "https://publisher.example/article".to_owned(),
        };
        let (report, requests) = fixture(&profile).await;
        assert_eq!(requests.len(), 3);
        assert_eq!(report["pages"][0]["depth"], 0);
        assert_eq!(report["pages"][1]["depth"], 1);
        assert_eq!(
            report["pages"][1]["parent_url"],
            "https://publisher.example/article"
        );
        profile.max_depth = 4;
        assert!(profile.validate().is_err());
        for url in [
            "https://localhost/",
            "https://127.0.0.1/",
            "https://[::1]/",
            "https://publisher.example:444/",
            "https://publisher.example/?secret=foo",
        ] {
            assert!(safe_url(url).is_none());
        }
    }

    #[tokio::test]
    async fn caps_the_frontier_and_total_outbound_requests() {
        use std::fmt::Write as _;

        let (_dir, pool) = test_db().await;
        let mut direct = profile(1);
        direct.seed = Seed::Html {
            url: "https://publisher.example/article".to_owned(),
        };
        direct.max_pages = 0;
        let mut index = ARTICLE.replace("</article>", "");
        for page in 0..MAX_QUEUE + 5 {
            write!(index, "<a href='/story/{page}'>Page</a>").unwrap();
        }
        index.push_str("</article>");
        let report = run(
            &pool,
            &direct,
            |_| Duration::ZERO,
            |_, url| {
                std::future::ready(Ok(successful_reply(if url.path() == "/robots.txt" {
                    String::new()
                } else {
                    index.clone()
                })))
            },
        )
        .await
        .unwrap();
        assert_eq!(report.pages.len(), MAX_QUEUE);
        assert_eq!(report.outbound_requests, 2);
        assert!(
            report
                .links
                .iter()
                .any(|link| link.reason.as_deref() == Some("queue_limit"))
        );

        let mut feed_profile = profile(1);
        feed_profile.max_pages = MAX_PAGE_REQUESTS;
        feed_profile.registry.sources.truncate(1);
        let mut feed = RSS.split("<item>").next().unwrap().to_owned();
        for id in 1..=19 {
            let origin = format!("https://publisher{id}.example");
            feed_profile.registry.sources.push(SourcePolicy {
                source_id: format!("publisher{id}"),
                origin: origin.clone(),
                allowed_paths: vec!["/article".to_owned()],
                permitted_modes: vec![AcquisitionMode::HttpGet],
                max_requests: 4,
                crawl_delay_seconds: 0,
                retention: RetentionMode::MetadataOnly,
            });
            write!(feed, "<item><title>Story {id}</title><link>{origin}/article</link><comments>{ORIGIN}/item?id={id}</comments></item>").unwrap();
        }
        write!(feed, "<item><title>Last story</title><link>https://publisher19.example/article/second</link><comments>{ORIGIN}/item?id=20</comments></item></channel></rss>").unwrap();
        let report = run(
            &pool,
            &feed_profile,
            |_| Duration::ZERO,
            |target, _| {
                std::future::ready(Ok(successful_reply(match target {
                    Target::Rss => feed.as_str(),
                    Target::Robots => "",
                    _ => ARTICLE,
                })))
            },
        )
        .await
        .unwrap();
        assert_eq!(report.outbound_requests, MAX_REQUESTS);
        assert_eq!(report.publisher_page_requests, 19);
        assert_eq!(
            report.pages.last().unwrap().fetch_reason,
            Some("run_request_budget")
        );
    }

    #[tokio::test]
    async fn withholds_browser_fallback_as_article_evidence() {
        let (_dir, pool) = test_db().await;
        let mut direct = profile(1);
        direct.seed = Seed::Html {
            url: "https://publisher.example/article".to_owned(),
        };
        let notice = "<html><body><script src='/app.js'></script>The event page application supports most recent browsers, <a href='/support'>view supported browsers</a>. Or, try our <a href='/feeds'>feeds and web services</a>.</body></html>";
        let report = run(
            &pool,
            &direct,
            |_| Duration::ZERO,
            |_, url| {
                std::future::ready(Ok(successful_reply(if url.path() == "/robots.txt" {
                    ""
                } else {
                    notice
                })))
            },
        )
        .await
        .unwrap();
        assert_eq!(report.pages[0].fetch_disposition, "accepted");
        let outcome = report.pages[0].extraction.as_ref().unwrap();
        assert_eq!(outcome.disposition, "uncertain");
        assert_eq!(outcome.reason, Some("likely_javascript_shell"));
        assert!(outcome.document.is_none());
        assert!(report.links.is_empty());
    }
}
