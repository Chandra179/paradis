//! Bounded network acquisition for the approved Hacker News sources.

use std::{
    future::Future,
    io,
    net::{IpAddr, SocketAddr},
    sync::Arc,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

use extraction::{
    feeds::{FeedEntry, HACKER_NEWS_RSS},
    hacker_news::{API_INDEX, FRONT_PAGE, parse_api_title},
};
use reqwest::{
    Client, Response,
    dns::{Name, Resolve, Resolving},
    header::{
        ACCEPT, ACCEPT_ENCODING, AGE, CACHE_CONTROL, CONTENT_ENCODING, CONTENT_LENGTH,
        CONTENT_TYPE, HeaderMap, RETRY_AFTER,
    },
    redirect,
};
use robotxt::Robots;
use serde::{Deserialize, Serialize};
use sqlx::SqlitePool;
use tokio::sync::Mutex;

use crate::error::AppError;

const API_HOST: &str = "hacker-news.firebaseio.com";
const API_ORIGIN: &str = "https://hacker-news.firebaseio.com";
const API_DELAY: Duration = Duration::from_millis(250);
const API_ITEM_LIMIT: usize = 15;
const HOST: &str = "news.ycombinator.com";
const ORIGIN: &str = "https://news.ycombinator.com";
const ROBOTS_URL: &str = "https://news.ycombinator.com/robots.txt";
const AGENT: &str = "ParadisExtraction";
const ROBOTS_TTL: Duration = Duration::from_secs(600);
const MIN_DELAY: Duration = Duration::from_secs(30);
const MAX_INLINE_DELAY: Duration = Duration::from_secs(60);

#[derive(Debug, Default)]
pub(crate) struct HackerNews {
    rules: Mutex<Option<CachedRules>>,
    api: Mutex<()>,
}

#[derive(Debug)]
struct CachedRules {
    parsed: Robots,
    decision: RobotsDecision,
    expires: Instant,
    delay: Duration,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
struct RobotsDecision {
    url: String,
    status: u16,
    allowed: bool,
    checked_at_unix_ms: u64,
    expires_at_unix_ms: u64,
    crawl_delay_seconds: f64,
}

#[derive(Debug, Deserialize, Serialize)]
pub(crate) struct AcquisitionTrace {
    policy: String,
    robots: Option<RobotsDecision>,
    requests: Vec<RequestObservation>,
}

#[derive(Debug, Deserialize, Serialize)]
struct RequestObservation {
    url: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    discovered_from: Option<String>,
    requested_at_unix_ms: u64,
    status: Option<u16>,
    retry_after_seconds: Option<f64>,
    disposition: String,
    reason: Option<String>,
}

#[derive(Debug, Clone, Copy)]
struct Failure {
    disposition: &'static str,
    reason: &'static str,
}

impl Failure {
    const fn new(disposition: &'static str, reason: &'static str) -> Self {
        Self {
            disposition,
            reason,
        }
    }

    const fn skip(reason: &'static str) -> Self {
        Self::new("skipped", reason)
    }

    const fn restrict(reason: &'static str) -> Self {
        Self::new("restricted", reason)
    }

    const fn defer(reason: &'static str) -> Self {
        Self::new("deferred", reason)
    }
}

#[derive(Debug)]
pub(crate) struct Capture<T> {
    pub(crate) trace: AcquisitionTrace,
    pub(crate) content: Option<T>,
    pub(crate) disposition: &'static str,
    pub(crate) reason: Option<&'static str>,
}

#[derive(Debug, Clone, Copy)]
enum Target {
    Robots,
    Rss,
    Page,
    ApiIndex,
    ApiItem(u64),
}

impl Target {
    fn url(self) -> std::borrow::Cow<'static, str> {
        match self {
            Self::Robots => ROBOTS_URL.into(),
            Self::Rss => HACKER_NEWS_RSS.into(),
            Self::Page => FRONT_PAGE.into(),
            Self::ApiIndex => API_INDEX.into(),
            Self::ApiItem(id) => format!("{API_ORIGIN}/v0/item/{id}.json").into(),
        }
    }

    fn origin(self) -> &'static str {
        match self {
            Self::ApiIndex | Self::ApiItem(_) => API_ORIGIN,
            _ => ORIGIN,
        }
    }

    fn accept(self) -> &'static [&'static str] {
        match self {
            Self::Robots => &["text/plain"],
            Self::Rss => &["application/rss+xml", "application/xml", "text/xml"],
            Self::Page => &["text/html", "application/xhtml+xml"],
            Self::ApiIndex | Self::ApiItem(_) => &["application/json"],
        }
    }

    fn limit(self) -> usize {
        match self {
            Self::Robots => 512 * 1024,
            Self::Rss | Self::Page => 2 * 1024 * 1024,
            Self::ApiIndex | Self::ApiItem(_) => 256 * 1024,
        }
    }
}

#[derive(Debug)]
struct Reply {
    status: u16,
    headers: HeaderMap,
    body: Result<String, Failure>,
}

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Channel {
    Rss,
    Page,
    Api,
}

impl Channel {
    pub(crate) fn url(self) -> &'static str {
        match self {
            Self::Rss => HACKER_NEWS_RSS,
            Self::Page => FRONT_PAGE,
            Self::Api => API_INDEX,
        }
    }

    fn policy(self) -> &'static str {
        match self {
            Self::Rss => "hacker-news-rss-title-only-v1",
            Self::Page => "hacker-news-front-page-v1-title-only",
            Self::Api => "hacker-news-public-api-v1-title-only",
        }
    }
}

#[derive(Debug)]
pub(crate) enum CapturedTitles {
    Body(String),
    Api {
        entries: Vec<FeedEntry>,
        items_inspected: usize,
        limited: bool,
        stop_reason: Option<&'static str>,
    },
}

fn client(host: &str) -> Result<Client, AppError> {
    Client::builder()
        .https_only(true)
        .no_proxy()
        .redirect(redirect::Policy::none())
        .retry(reqwest::retry::never())
        .connect_timeout(Duration::from_secs(4))
        .timeout(Duration::from_secs(8))
        .dns_resolver(Arc::new(PublicDns {
            host: host.to_owned(),
        }))
        .user_agent(concat!("ParadisExtraction/", env!("CARGO_PKG_VERSION")))
        .build()
        .map_err(|_| AppError::Internal)
}

impl<T> Capture<T> {
    fn from_result(trace: AcquisitionTrace, result: Result<T, Failure>) -> Self {
        let (content, disposition, reason) = match result {
            Ok(content) => (Some(content), "accepted", None),
            Err(error) => (None, error.disposition, Some(error.reason)),
        };
        Self {
            trace,
            content,
            disposition,
            reason,
        }
    }
}

impl AcquisitionTrace {
    fn new(channel: Channel) -> Self {
        Self {
            policy: channel.policy().to_owned(),
            robots: None,
            requests: Vec::new(),
        }
    }
    fn mark_last(&mut self, target: Target, failure: Failure) {
        if let Some(last) = self.requests.last_mut()
            && last.url == target.url().as_ref()
        {
            last.disposition = failure.disposition.to_owned();
            last.reason = Some(failure.reason.to_owned());
        }
    }
}

impl HackerNews {
    pub(crate) async fn capture(
        &self,
        pool: &SqlitePool,
        channel: Channel,
    ) -> Result<Capture<CapturedTitles>, AppError> {
        let api = matches!(channel, Channel::Api);
        let client = client(if api { API_HOST } else { HOST })?;
        let send = |target| {
            let client = client.clone();
            async move { fetch(&client, target).await }
        };
        if api {
            return self.capture_api(pool, API_DELAY, send).await;
        }
        let capture = self.capture_with(pool, channel, MIN_DELAY, send).await?;
        Ok(Capture {
            trace: capture.trace,
            content: capture.content.map(CapturedTitles::Body),
            disposition: capture.disposition,
            reason: capture.reason,
        })
    }

    async fn capture_with<Fut>(
        &self,
        pool: &SqlitePool,
        channel: Channel,
        minimum_delay: Duration,
        mut send: impl FnMut(Target) -> Fut + Send,
    ) -> Result<Capture<String>, AppError>
    where
        Fut: Future<Output = Result<Reply, Failure>> + Send,
    {
        let mut trace = AcquisitionTrace::new(channel);
        let (target, path) = match channel {
            Channel::Page => (Target::Page, "/"),
            _ => (Target::Rss, "/rss"),
        };
        let result = async {
            let Ok(mut rules) = self.rules.try_lock() else {
                return Ok(Err(Failure::defer("acquisition_in_progress")));
            };
            if rules
                .as_ref()
                .is_none_or(|rules| rules.expires <= Instant::now())
            {
                // Expired allow decisions cannot authorize a subsequent request.
                *rules = None;
                let reply =
                    match request(pool, &mut trace, Target::Robots, minimum_delay, &mut send)
                        .await?
                    {
                        Ok(reply) => reply,
                        Err(failure) => return Ok(Err(failure)),
                    };
                let rules_text = match reply.body {
                    Ok(body) => body,
                    Err(failure) => return Ok(Err(failure)),
                };
                let parsed = Robots::parse(rules_text.as_bytes(), AGENT);
                let delay = minimum_delay.max(parsed.crawl_delay().unwrap_or_default());
                if delay > minimum_delay {
                    extend_cooldown(pool, ORIGIN, delay).await?;
                }
                let ttl = robots_ttl(&reply.headers);
                let now = timestamp_ms();
                let allowed = parsed.is_allowed(path);
                let decision = RobotsDecision {
                    url: ROBOTS_URL.to_owned(),
                    status: reply.status,
                    allowed,
                    checked_at_unix_ms: now,
                    expires_at_unix_ms: now.saturating_add(ttl.as_millis() as u64),
                    crawl_delay_seconds: delay.as_secs_f64(),
                };
                trace.robots = Some(decision.clone());
                *rules = Some(CachedRules {
                    parsed,
                    decision,
                    expires: Instant::now() + ttl,
                    delay,
                });
                if !allowed {
                    return Ok(Err(Failure::restrict("robots_disallowed")));
                }
                if delay > MAX_INLINE_DELAY {
                    return Ok(Err(Failure::defer("crawl_delay_exceeds_inline_wait")));
                }
                tokio::time::sleep(delay).await;
            }
            let Some(rules) = rules.as_ref() else {
                return Err(AppError::Internal);
            };
            let allowed = rules.parsed.is_allowed(path);
            trace.robots = Some(RobotsDecision {
                allowed,
                ..rules.decision.clone()
            });
            if !allowed {
                return Ok(Err(Failure::restrict("robots_disallowed")));
            }
            // A fresh no-cache response authorizes this operation only. A cached
            // policy must still be fresh when the route starts its fetch.
            if rules.decision.expires_at_unix_ms > rules.decision.checked_at_unix_ms
                && rules.expires <= Instant::now()
            {
                return Ok(Err(Failure::defer("robots_expired_before_fetch")));
            }
            Ok(request(pool, &mut trace, target, rules.delay, &mut send)
                .await?
                .and_then(|reply| reply.body))
        }
        .await?;

        Ok(Capture::from_result(trace, result))
    }

    async fn capture_api<Fut>(
        &self,
        pool: &SqlitePool,
        interval: Duration,
        mut send: impl FnMut(Target) -> Fut + Send,
    ) -> Result<Capture<CapturedTitles>, AppError>
    where
        Fut: Future<Output = Result<Reply, Failure>> + Send,
    {
        let mut trace = AcquisitionTrace::new(Channel::Api);
        let result = self
            .api_titles(pool, interval, &mut trace, &mut send)
            .await?;
        Ok(Capture::from_result(trace, result))
    }

    async fn api_titles<Fut>(
        &self,
        pool: &SqlitePool,
        interval: Duration,
        trace: &mut AcquisitionTrace,
        send: &mut (impl FnMut(Target) -> Fut + Send),
    ) -> Result<Result<CapturedTitles, Failure>, AppError>
    where
        Fut: Future<Output = Result<Reply, Failure>> + Send,
    {
        let Ok(_batch) = self.api.try_lock() else {
            return Ok(Err(Failure::defer("acquisition_in_progress")));
        };
        let index = request(pool, trace, Target::ApiIndex, interval, send)
            .await?
            .and_then(|reply| reply.body)
            .and_then(|body| {
                serde_json::from_str::<Vec<u64>>(&body).map_err(|_| Failure::skip("invalid_json"))
            });
        let ids = match index {
            Ok(ids) => ids,
            Err(error) => {
                trace.mark_last(Target::ApiIndex, error);
                return Ok(Err(error));
            }
        };
        let mut seen = std::collections::HashSet::new();
        let ids: Vec<_> = ids
            .into_iter()
            .filter(|id| *id > 0 && seen.insert(*id))
            .take(API_ITEM_LIMIT + 1)
            .collect();
        let mut entries = Vec::new();
        let mut items_inspected = 0;
        for (position, id) in ids.iter().copied().take(API_ITEM_LIMIT).enumerate() {
            tokio::time::sleep(interval).await;
            let target = Target::ApiItem(id);
            let requests_before = trace.requests.len();
            let item = request(pool, trace, target, interval, send)
                .await?
                .and_then(|reply| reply.body)
                .and_then(|body| parse_api_title(&body, id, position + 1).map_err(Failure::skip));
            items_inspected += usize::from(trace.requests.len() > requests_before);
            match item {
                Ok(entry) => entries.push(entry),
                Err(error) => {
                    trace.mark_last(target, error);
                    if error.disposition != "skipped" {
                        if entries.is_empty() {
                            return Ok(Err(error));
                        }
                        return Ok(Ok(CapturedTitles::Api {
                            entries,
                            items_inspected,
                            limited: true,
                            stop_reason: Some(error.reason),
                        }));
                    }
                }
            }
        }
        if entries.is_empty() {
            return Ok(Err(Failure::skip("no_story_titles_found")));
        }
        Ok(Ok(CapturedTitles::Api {
            entries,
            items_inspected,
            limited: ids.len() > API_ITEM_LIMIT,
            stop_reason: None,
        }))
    }
}

async fn request<Fut>(
    pool: &SqlitePool,
    trace: &mut AcquisitionTrace,
    target: Target,
    delay: Duration,
    send: &mut (impl FnMut(Target) -> Fut + Send),
) -> Result<Result<Reply, Failure>, AppError>
where
    Fut: Future<Output = Result<Reply, Failure>> + Send,
{
    let url = target.url();
    let parent = matches!(target, Target::ApiItem(_)).then_some(API_INDEX);
    observe_request(pool, trace, target.origin(), &url, parent, delay, || {
        send(target)
    })
    .await
}

async fn observe_request<Fut>(
    pool: &SqlitePool,
    trace: &mut AcquisitionTrace,
    origin: &str,
    url: &str,
    parent: Option<&str>,
    delay: Duration,
    send: impl FnOnce() -> Fut,
) -> Result<Result<Reply, Failure>, AppError>
where
    Fut: Future<Output = Result<Reply, Failure>>,
{
    let reserved = sqlx::query(
        "INSERT INTO acquisition_cooldowns (origin, next_request_at) VALUES (?, unixepoch('subsec') + ?) \
         ON CONFLICT(origin) DO UPDATE SET next_request_at = excluded.next_request_at \
         WHERE acquisition_cooldowns.next_request_at <= unixepoch('subsec')",
    )
    .bind(origin)
    .bind(delay.as_secs_f64())
    .execute(pool)
    .await?
    .rows_affected() != 0;
    if !reserved {
        return Ok(Err(Failure::defer("origin_cooldown")));
    }

    let mut observed = RequestObservation {
        url: url.to_owned(),
        discovered_from: parent.map(str::to_owned),
        requested_at_unix_ms: timestamp_ms(),
        status: None,
        retry_after_seconds: None,
        disposition: "accepted".to_owned(),
        reason: None,
    };
    let reply = send().await;
    let mut next_delay = delay;
    let outcome = match &reply {
        Ok(reply) => {
            observed.status = Some(reply.status);
            if matches!(reply.status, 429 | 503) {
                let retry = retry_after(&reply.headers);
                next_delay = delay.max(retry.unwrap_or(MAX_INLINE_DELAY));
                observed.retry_after_seconds = retry.map(|value| value.as_secs_f64());
            }
            reply.body.as_ref().map(|_| ()).map_err(|error| *error)
        }
        Err(error) => Err(*error),
    };
    if let Err(error) = outcome {
        observed.disposition = error.disposition.to_owned();
        observed.reason = Some(error.reason.to_owned());
    }
    extend_cooldown(pool, origin, next_delay).await?;
    trace.requests.push(observed);
    Ok(reply)
}

async fn extend_cooldown(pool: &SqlitePool, origin: &str, delay: Duration) -> Result<(), AppError> {
    sqlx::query(
        "UPDATE acquisition_cooldowns SET next_request_at = MAX(next_request_at, unixepoch('subsec') + ?) WHERE origin = ?",
    )
    .bind(delay.as_secs_f64())
    .bind(origin)
    .execute(pool)
    .await?;
    Ok(())
}

async fn fetch(client: &Client, target: Target) -> Result<Reply, Failure> {
    fetch_url(client, target, target.url().as_ref()).await
}

async fn fetch_url(client: &Client, target: Target, url: &str) -> Result<Reply, Failure> {
    let response = client
        .get(url)
        .header(ACCEPT, target.accept().join(", "))
        .header(ACCEPT_ENCODING, "identity")
        .send()
        .await
        .map_err(|error| {
            Failure::defer(if error.is_timeout() {
                "request_timeout"
            } else {
                "request_failed"
            })
        })?;
    let status = response.status().as_u16();
    let headers = response.headers().clone();
    let body = match check_status(target, status, &headers) {
        Ok(()) if status == 200 => read_body(response, target).await,
        Ok(()) => Ok(String::new()),
        Err(failure) => Err(failure),
    };
    Ok(Reply {
        status,
        headers,
        body,
    })
}

fn check_status(target: Target, status: u16, headers: &HeaderMap) -> Result<(), Failure> {
    if headers
        .get_all("cf-mitigated")
        .iter()
        .any(|value| value.as_bytes().eq_ignore_ascii_case(b"challenge"))
    {
        return Err(Failure::restrict("access_challenge"));
    }
    match status {
        200 => Ok(()),
        404 | 410 if matches!(target, Target::Robots) => Ok(()),
        401 | 403 | 451 => Err(Failure::restrict("access_restricted")),
        429 => Err(Failure::defer("rate_limited")),
        500..=599 => Err(Failure::defer("service_unavailable")),
        304 => Err(Failure::skip("unexpected_revalidation")),
        300..=399 => Err(Failure::restrict("redirect_outside_policy")),
        204 | 205 => Err(Failure::skip("no_content")),
        206 => Err(Failure::skip("partial_content")),
        404 | 410 => Err(Failure::skip("missing_resource")),
        _ => Err(Failure::skip("unexpected_http_status")),
    }
}

async fn read_body(mut response: Response, target: Target) -> Result<String, Failure> {
    let headers = response.headers();
    if headers
        .get_all(CONTENT_ENCODING)
        .iter()
        .any(|value| !value.as_bytes().eq_ignore_ascii_case(b"identity"))
    {
        return Err(Failure::skip("unsupported_content_encoding"));
    }
    let media = headers
        .get(CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .ok_or(Failure::skip("unsupported_content_type"))?;
    let mut parts = media.split(';').map(str::trim);
    if !parts.next().is_some_and(|kind| {
        target
            .accept()
            .iter()
            .any(|allowed| kind.eq_ignore_ascii_case(allowed))
    }) {
        return Err(Failure::skip("unsupported_content_type"));
    }
    if parts.any(|part| {
        part.split_once('=').is_some_and(|(name, value)| {
            name.trim().eq_ignore_ascii_case("charset")
                && !value.trim().trim_matches('"').eq_ignore_ascii_case("utf-8")
        })
    }) {
        return Err(Failure::skip("unsupported_charset"));
    }
    let length = headers
        .get(CONTENT_LENGTH)
        .map(|value| {
            value
                .to_str()
                .ok()
                .and_then(|value| value.parse::<u64>().ok())
                .ok_or(Failure::skip("invalid_content_length"))
        })
        .transpose()?;
    if length.is_some_and(|length| length > target.limit() as u64) {
        return Err(Failure::skip("response_too_large"));
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|_| Failure::defer("response_read_failed"))?
    {
        if chunk.len() > target.limit() - bytes.len() {
            return Err(Failure::skip("response_too_large"));
        }
        bytes.extend_from_slice(&chunk);
    }
    if length.is_some_and(|length| length != bytes.len() as u64) {
        return Err(Failure::defer("incomplete_response"));
    }
    let body = String::from_utf8(bytes).map_err(|_| Failure::skip("invalid_utf8"))?;
    if !matches!(target, Target::Robots) && body.trim().is_empty() {
        return Err(Failure::skip("empty_body"));
    }
    if matches!(target, Target::Robots)
        && body
            .trim_start_matches('\u{feff}')
            .trim_start()
            .starts_with('<')
    {
        return Err(Failure::skip("invalid_robots_content"));
    }
    Ok(body)
}

fn retry_after(headers: &HeaderMap) -> Option<Duration> {
    let value = headers.get(RETRY_AFTER)?.to_str().ok()?.trim();
    value
        .parse::<u64>()
        .map(Duration::from_secs)
        .ok()
        .or_else(|| {
            httpdate::parse_http_date(value)
                .ok()?
                .duration_since(SystemTime::now())
                .ok()
        })
}

fn timestamp_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|value| u64::try_from(value.as_millis()).ok())
        .unwrap_or_default()
}

fn robots_ttl(headers: &HeaderMap) -> Duration {
    let mut ttl = ROBOTS_TTL;
    for value in headers
        .get_all(CACHE_CONTROL)
        .iter()
        .filter_map(|value| value.to_str().ok())
    {
        for directive in value.split(',').map(str::trim) {
            let (name, value) = directive.split_once('=').unwrap_or((directive, ""));
            let name = name.trim();
            if name.eq_ignore_ascii_case("no-store") || name.eq_ignore_ascii_case("no-cache") {
                return Duration::ZERO;
            }
            if name.eq_ignore_ascii_case("max-age")
                && let Ok(seconds) = value.trim().trim_matches('"').parse::<u64>()
            {
                ttl = ttl.min(Duration::from_secs(seconds));
            }
        }
    }
    let age = headers
        .get(AGE)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse::<u64>().ok())
        .unwrap_or_default();
    ttl.saturating_sub(Duration::from_secs(age))
}

struct PublicDns {
    host: String,
}

impl Resolve for PublicDns {
    fn resolve(&self, name: Name) -> Resolving {
        let host = self.host.clone();
        Box::pin(async move {
            if name.as_str() != host {
                return Err(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    "unexpected source host",
                )
                .into());
            }
            // The connector uses these vetted addresses with the original host for TLS.
            let addresses = public_addresses(tokio::net::lookup_host((host.as_str(), 0)).await?)?;
            Ok(Box::new(addresses.into_iter()) as reqwest::dns::Addrs)
        })
    }
}

fn public_addresses(answers: impl IntoIterator<Item = SocketAddr>) -> io::Result<Vec<SocketAddr>> {
    let addresses: Vec<_> = answers
        .into_iter()
        .filter(|address| public_ip(address.ip()))
        .collect();
    if addresses.is_empty() {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "no public DNS address",
        ));
    }
    Ok(addresses)
}

fn public_ip(ip: IpAddr) -> bool {
    // Exclude special-use destinations from the IANA IPv4 and IPv6 registries.
    match ip {
        IpAddr::V4(ip) => !matches!(
            ip.octets(),
            [0 | 10 | 127 | 224..=255, ..]
                | [100, 64..=127, ..]
                | [169, 254, ..]
                | [172, 16..=31, ..]
                | [192, 0, 0 | 2, _]
                | [192, 88, 99, _]
                | [192, 168, ..]
                | [198, 18 | 19, ..]
                | [198, 51, 100, _]
                | [203, 0, 113, _]
                | [168, 63, 129, 16]
        ),
        IpAddr::V6(ip) => {
            matches!(ip.segments(), [0x2000..=0x3fff, ..])
                && !matches!(
                    ip.segments(),
                    [0x2001, 0..=0x1ff | 0x0db8, ..] | [0x2002, ..] | [0x3fff, 0..=0x0fff, ..]
                )
        }
    }
}

#[cfg(test)]
mod tests {
    use std::future::ready;

    use reqwest::header::HeaderValue;

    use super::*;

    async fn fixture_pool() -> (tempfile::TempDir, SqlitePool) {
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("test.db");
        let pool = crate::db::connect(path.to_str().unwrap()).await.unwrap();
        crate::db::migrate(&pool).await.unwrap();
        (temp, pool)
    }

    fn reply(target: Target, status: u16, headers: HeaderMap, text: &str) -> Reply {
        let body = check_status(target, status, &headers).map(|()| text.to_owned());
        Reply {
            status,
            headers,
            body,
        }
    }

    #[tokio::test]
    async fn applies_robots_precedence_and_reuses_the_policy() {
        let (_temp, pool) = fixture_pool().await;
        let service = HackerNews::default();
        let mut targets = Vec::new();
        let mut send = |target: Target| {
            targets.push(target.url());
            let text = match target {
                Target::Robots => {
                    "User-agent: *\nDisallow: /\nUser-agent: ParadisExtraction\nDisallow: /\nAllow: /rss$\n"
                }
                Target::Rss => "<rss/>",
                _ => unreachable!(),
            };
            ready(Ok(reply(target, 200, HeaderMap::new(), text)))
        };
        let first = service
            .capture_with(&pool, Channel::Rss, Duration::ZERO, &mut send)
            .await
            .unwrap();
        let second = service
            .capture_with(&pool, Channel::Rss, Duration::ZERO, &mut send)
            .await
            .unwrap();
        assert_eq!(targets, [ROBOTS_URL, HACKER_NEWS_RSS, HACKER_NEWS_RSS]);
        assert_eq!(first.content.as_deref(), Some("<rss/>"));
        assert_eq!(second.content.as_deref(), Some("<rss/>"));
        assert!(first.trace.robots.unwrap().allowed);
        assert_eq!(first.trace.requests.len(), 2);
        assert_eq!(second.trace.requests.len(), 1);
    }

    #[tokio::test]
    async fn stops_before_fetch_when_robots_denies_or_is_unreachable() {
        for (status, scope, disposition, reason) in [
            (
                200,
                "User-agent: *\nDisallow: /rss\n",
                "restricted",
                "robots_disallowed",
            ),
            (403, "", "restricted", "access_restricted"),
            (500, "", "deferred", "service_unavailable"),
            (302, "", "restricted", "redirect_outside_policy"),
        ] {
            let (_temp, pool) = fixture_pool().await;
            let result = HackerNews::default()
                .capture_with(&pool, Channel::Rss, Duration::ZERO, |target: Target| {
                    assert!(matches!(target, Target::Robots));
                    ready(Ok(reply(target, status, HeaderMap::new(), scope)))
                })
                .await
                .unwrap();
            assert_eq!(result.disposition, disposition);
            assert_eq!(result.reason, Some(reason));
            assert!(result.content.is_none());
            assert_eq!(result.trace.requests.len(), 1);
            assert_eq!(result.trace.requests[0].status, Some(status));
        }
    }

    #[tokio::test]
    async fn persists_retry_after_and_rejects_cloudflare_challenges() {
        let (_temp, pool) = fixture_pool().await;
        let first = HackerNews::default()
            .capture_with(&pool, Channel::Rss, Duration::ZERO, |target: Target| {
                let mut headers = HeaderMap::new();
                let response = match target {
                    Target::Robots => reply(target, 404, headers, ""),
                    Target::Rss => {
                        headers.insert(RETRY_AFTER, HeaderValue::from_static("90"));
                        reply(target, 429, headers, "")
                    }
                    _ => unreachable!(),
                };
                ready(Ok(response))
            })
            .await
            .unwrap();
        assert_eq!(first.reason, Some("rate_limited"));
        assert_eq!(first.trace.requests[1].retry_after_seconds, Some(90.0));
        let mut unexpected = false;
        let next = HackerNews::default()
            .capture_with(&pool, Channel::Rss, Duration::ZERO, |_| {
                unexpected = true;
                ready(Err(Failure::skip("unexpected_request")))
            })
            .await
            .unwrap();
        assert!(!unexpected);
        assert_eq!(next.reason, Some("origin_cooldown"));
        assert!(next.trace.requests.is_empty());

        let mut challenge = HeaderMap::new();
        challenge.insert("cf-mitigated", HeaderValue::from_static("challenge"));
        assert_eq!(
            check_status(Target::Rss, 200, &challenge)
                .unwrap_err()
                .reason,
            "access_challenge"
        );
    }

    #[test]
    fn network_destinations_are_checked_on_each_resolution() {
        let public: SocketAddr = "8.8.8.8:0".parse().unwrap();
        let private: SocketAddr = "127.0.0.1:0".parse().unwrap();
        assert_eq!(public_addresses([private, public]).unwrap(), vec![public]);
        assert!(public_addresses([private]).is_err());
        for address in [
            "10.0.0.1",
            "100.100.100.200",
            "169.254.169.254",
            "192.0.2.1",
            "168.63.129.16",
            "::1",
            "::ffff:10.0.0.1",
            "2001:db8::1",
            "fd00:ec2::254",
        ] {
            assert!(!public_ip(address.parse().unwrap()), "{address}");
        }
    }

    #[tokio::test]
    async fn reuses_robots_but_decides_each_web_path_independently() {
        let (_temp, pool) = fixture_pool().await;
        let service = HackerNews::default();
        let mut targets = Vec::new();
        let mut send = |target: Target| {
            targets.push(target.url());
            let body = match target {
                Target::Robots => "User-agent: *\nDisallow: /rss\n",
                Target::Page => "<html></html>",
                _ => unreachable!(),
            };
            ready(Ok(reply(target, 200, HeaderMap::new(), body)))
        };
        let rss = service
            .capture_with(&pool, Channel::Rss, Duration::ZERO, &mut send)
            .await
            .unwrap();
        let page = service
            .capture_with(&pool, Channel::Page, Duration::ZERO, &mut send)
            .await
            .unwrap();
        assert_eq!(targets, [ROBOTS_URL, FRONT_PAGE]);
        assert!(!rss.trace.robots.unwrap().allowed);
        assert!(page.trace.robots.unwrap().allowed);
        assert_eq!(page.content.as_deref(), Some("<html></html>"));
    }

    #[tokio::test]
    async fn api_deduplicates_index_ids_and_stops_on_origin_throttling() {
        let (_temp, pool) = fixture_pool().await;
        let service = HackerNews::default();
        let mut targets = Vec::new();
        let result = service
            .capture_api(&pool, Duration::ZERO, |target: Target| {
                targets.push(target.url());
                let response = match target {
                    Target::ApiIndex => reply(target, 200, HeaderMap::new(), "[0,11,11,22,33]"),
                    Target::ApiItem(11) => reply(
                        target,
                        200,
                        HeaderMap::new(),
                        r#"{"id":11,"type":"story","title":"A story"}"#,
                    ),
                    Target::ApiItem(22) => reply(target, 429, HeaderMap::new(), ""),
                    _ => unreachable!(),
                };
                ready(Ok(response))
            })
            .await
            .unwrap();
        assert_eq!(
            targets,
            [
                API_INDEX,
                "https://hacker-news.firebaseio.com/v0/item/11.json",
                "https://hacker-news.firebaseio.com/v0/item/22.json"
            ]
        );
        assert!(result.trace.robots.is_none());
        assert_eq!(
            result.trace.requests[1].discovered_from.as_deref(),
            Some(API_INDEX)
        );
        assert_eq!(
            result.trace.requests[2].reason.as_deref(),
            Some("rate_limited")
        );
        let Some(CapturedTitles::Api {
            entries,
            items_inspected,
            limited,
            stop_reason,
        }) = result.content
        else {
            panic!("expected title before throttling");
        };
        assert!(limited && stop_reason == Some("rate_limited"));
        assert_eq!(items_inspected, 2);
        assert_eq!(entries[0].item_id.as_deref(), Some("11"));
    }

    #[tokio::test]
    async fn checks_content_type_encoding_size_and_completeness() {
        use axum::http::Response as HttpResponse;

        for (media, encoding, length, body, reason) in [
            (
                "text/html",
                "identity",
                None,
                vec![],
                "unsupported_content_type",
            ),
            (
                "application/rss+xml",
                "gzip",
                None,
                vec![],
                "unsupported_content_encoding",
            ),
            (
                "application/rss+xml; charset=latin1",
                "identity",
                None,
                vec![],
                "unsupported_charset",
            ),
            (
                "application/rss+xml",
                "identity",
                Some(10),
                b"<rss/>".to_vec(),
                "incomplete_response",
            ),
            (
                "application/rss+xml",
                "identity",
                None,
                vec![b' '; Target::Rss.limit() + 1],
                "response_too_large",
            ),
            (
                "application/rss+xml",
                "identity",
                None,
                vec![],
                "empty_body",
            ),
        ] {
            let mut builder = HttpResponse::builder()
                .header(CONTENT_TYPE, media)
                .header(CONTENT_ENCODING, encoding);
            if let Some(length) = length {
                builder = builder.header(CONTENT_LENGTH, length);
            }
            let response = reqwest::Response::from(builder.body(body).unwrap());
            assert_eq!(
                read_body(response, Target::Rss).await.unwrap_err().reason,
                reason
            );
        }
    }
}

pub mod crawl;
