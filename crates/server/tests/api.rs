//! End-to-end HTTP and SQLite integration tests for `paradis-server`.

#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

use paradis_server::{app, db};
use serde_json::{Value, json};
use tokio::net::TcpListener;

async fn spawn_test_app() -> (String, tempfile::TempDir) {
    let dir = tempfile::tempdir().unwrap();
    let db_path = dir.path().join("test.db");
    let pool = db::connect(db_path.to_str().unwrap()).await.unwrap();
    db::migrate(&pool).await.unwrap();

    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move {
        axum::serve(listener, app(pool)).await.unwrap();
    });
    (format!("http://{addr}"), dir)
}

#[tokio::test]
async fn health_extract_detail_and_review_round_trip() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();

    let health: Value = client
        .get(format!("{base}/health"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(health["status"], "ok");

    let ready: Value = client
        .get(format!("{base}/ready"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(ready["status"], "ready");

    let extracted: Value = client
        .post(format!("{base}/documents/extract"))
        .json(&json!({
            "source_id": "gallery-note",
            "format": "html",
            "content": "<main><p>The gallery is located in the west wing. Inspection on 2026-11-27.</p></main>"
        }))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(extracted["attempt"]["disposition"], "accepted");
    let doc_id = extracted["document"]["id"].as_str().unwrap().to_owned();
    assert!(
        !extracted["document"]["candidates"]
            .as_array()
            .unwrap()
            .is_empty()
    );

    let list: Value = client
        .get(format!("{base}/documents"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(list.as_array().unwrap().len(), 1);
    assert_eq!(list[0]["id"], doc_id);

    let detail: Value = client
        .get(format!("{base}/documents/{doc_id}"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(detail["source_id"], "gallery-note");

    let review: Value = client
        .post(format!("{base}/reviews"))
        .json(&json!({
            "question": "Where is the gallery?",
            "selections": [
                {
                    "document_version_id": doc_id,
                    "quote": "The gallery is located in the west wing"
                }
            ]
        }))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], 1);
    assert_eq!(
        review["tallies"]["The gallery is located in the west wing"],
        1
    );
    let relationship = extracted["document"]["candidates"]
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["kind"] == "relationship")
        .unwrap();
    let typed_review: Value = client.post(format!("{base}/reviews"))
        .json(&json!({
            "question": "Where is the gallery?",
            "selections": [{
                "document_version_id": doc_id, "quote": relationship["quote"], "start_byte": relationship["start_byte"],
                "method": {"extractor_version": relationship["extractor_version"], "rule_id": relationship["rule_id"]},
            }],
        })).send().await.unwrap().error_for_status().unwrap().json().await.unwrap();
    assert_eq!(
        typed_review["verified"][0]["candidate"]["argument_evidence"],
        relationship["argument_evidence"]
    );
    assert_eq!(typed_review["lineage_review"]["unknown_lineage_count"], 1);

    let restricted: Value = client
        .post(format!("{base}/documents/extract"))
        .json(&json!({
            "source_id": "restricted-note",
            "format": "text",
            "content": "Private report 2026-11-27.",
            "metadata_only": true
        }))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(restricted["attempt"]["disposition"], "skipped");
    assert_eq!(restricted["attempt"]["reason"], "metadata_only");
    assert!(restricted["document"].is_null());

    let attempts: Value = client
        .get(format!("{base}/attempts"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(attempts.as_array().unwrap().len(), 2);

    let reviews: Value = client
        .get(format!("{base}/reviews"))
        .send()
        .await
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(reviews, json!([typed_review, review]));
}

#[tokio::test]
async fn typed_review_keeps_corrections_copies_and_conflicts_inspectable() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let extract_url = format!("{base}/documents/extract");
    let review_url = format!("{base}/reviews");

    let original = include_str!("../../extraction/benchmarks/provenance/original.txt");
    let syndicated = include_str!("../../extraction/benchmarks/provenance/syndicated.html");
    let reprint = include_str!("../../extraction/benchmarks/provenance/reprint.txt");
    let correction = include_str!("../../extraction/benchmarks/provenance/correction.txt");
    let audit = include_str!("../../extraction/benchmarks/provenance/independent-audit.txt");
    let survey = include_str!("../../extraction/benchmarks/provenance/independent-survey.txt");
    let claim = |lineage, revision, supersedes| {
        json!({
            "lineage_id": lineage, "revision_id": revision, "supersedes_revision_id": supersedes,
        })
    };
    let gallery_v1 = claim("gallery", "v1", None::<&str>);
    let gallery_v2 = claim("gallery", "v2", Some("v1"));

    let question = "What load limit was reported for the west gallery shelf?";
    let mut before_correction = None;
    let mut selections = Vec::new();
    let mut document_ids = Vec::new();
    for (source, format, content, reporting) in [
        ("gallery/notice", "text", original, gallery_v1.clone()),
        ("gallery/notice", "text", original, gallery_v1.clone()),
        ("regional/archive", "html", syndicated, gallery_v1.clone()),
        ("weekly/digest", "text", reprint, gallery_v1.clone()),
        ("inspector/notes", "text", audit, claim("audit", "v1", None)),
        (
            "surveyor/notes",
            "text",
            survey,
            claim("survey", "v1", None),
        ),
        ("gallery/notice", "text", correction, gallery_v2.clone()),
        ("mirror/unknown", "text", survey, Value::Null),
    ] {
        let extracted: Value = client
            .post(&extract_url)
            .json(&json!({
                "source_id": source, "format": format, "content": content, "reporting": reporting,
            }))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        let doc = &extracted["document"];
        let candidate = doc["candidates"]
            .as_array()
            .unwrap()
            .iter()
            .find(|item| item["kind"] == "quantity")
            .unwrap();
        document_ids.push(doc["id"].clone());
        selections.push(json!({
            "document_version_id": doc["id"], "quote": candidate["quote"], "start_byte": candidate["start_byte"],
            "method": {"extractor_version": candidate["extractor_version"], "rule_id": candidate["rule_id"]},
        }));
        if selections.len() == 4 {
            before_correction = Some(
                client
                    .post(&review_url)
                    .json(&json!({"question": question, "selections": selections}))
                    .send()
                    .await
                    .unwrap()
                    .error_for_status()
                    .unwrap()
                    .json::<Value>()
                    .await
                    .unwrap(),
            );
        }
    }
    let before_correction = before_correction.unwrap();
    assert_eq!(before_correction["total_verified"], 4);
    assert_eq!(
        before_correction["verified"][0]["reporting"]["historical"],
        false
    );
    assert_eq!(
        before_correction["lineage_review"]["current_values"],
        json!([
            {"value": {"kind": "quantity", "value": "3", "unit": "kg"}, "lineage_ids": ["gallery"], "support_groups": [["gallery"]]},
        ])
    );
    assert_eq!(document_ids[0], document_ids[1]);
    assert_ne!(document_ids[0], document_ids[6]);

    for (source, content, reporting) in [
        ("gallery/notice", original, claim("forged", "v1", None)),
        (
            "new/copy",
            "Load limit 99 kg.",
            claim("gallery", "v3", Some("missing")),
        ),
        (
            "new/edited-copy",
            "Load limit 88 kg.",
            claim("gallery", "v2", None),
        ),
    ] {
        let invalid = client
            .post(&extract_url)
            .json(&json!({
                "source_id": source, "format": "text", "content": content, "reporting": reporting,
            }))
            .send()
            .await
            .unwrap();
        assert_eq!(invalid.status(), reqwest::StatusCode::BAD_REQUEST);
    }

    let withheld: Value = client.post(&extract_url).json(&json!({
         "source_id": "restricted", "format": "text", "content": "Load limit 99 kg.", "metadata_only": true,
         "reporting": claim("gallery", "v3", Some("v2")),
    })).send().await.unwrap().error_for_status().unwrap().json().await.unwrap();
    assert!(withheld["document"].is_null());

    let review: Value = client
        .post(&review_url)
        .json(&json!({"question": question, "selections": selections}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], 8);
    for selection in review["verified"].as_array().unwrap().iter().take(4) {
        assert_eq!(selection["reporting"]["historical"], true);
        assert_eq!(selection["candidate"]["value"]["value"], "3");
    }
    assert_eq!(
        review["lineage_review"],
        json!({
            "current_values": [
                {"value": {"kind": "quantity", "value": "5", "unit": "kg"}, "lineage_ids": ["audit", "gallery"], "support_groups": [["audit"], ["gallery"]]},
                {"value": {"kind": "quantity", "value": "7", "unit": "kg"}, "lineage_ids": ["survey"], "support_groups": [["survey"]]},
            ],
            "conflicting_lineage_ids": [], "unknown_lineage_count": 1,
            "quantity_comparison_version": "quantity-equivalence-v3",
        })
    );

    let original_detail: Value = client
        .get(format!(
            "{base}/documents/{}",
            document_ids[0].as_str().unwrap()
        ))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(original_detail["reporting"]["historical"], true);
    let documents: Value = client
        .get(format!("{base}/documents"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(documents.as_array().unwrap().len(), 7);

    let contradiction: Value = client.post(&extract_url).json(&json!({
        "source_id": "gallery/second-current", "format": "text", "content": "The shelf load limit is 8 kg.",
        "reporting": gallery_v2,
    })).send().await.unwrap().error_for_status().unwrap().json().await.unwrap();
    let candidate = &contradiction["document"]["candidates"][0];
    let mut contradictory_selections = selections.clone();
    contradictory_selections.push(json!({
        "document_version_id": contradiction["document"]["id"], "quote": candidate["quote"],
        "method": {"extractor_version": candidate["extractor_version"], "rule_id": candidate["rule_id"]},
    }));
    let conflicted: Value = client
        .post(&review_url)
        .json(&json!({"question": question, "selections": contradictory_selections}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(
        conflicted["lineage_review"]["conflicting_lineage_ids"],
        json!(["gallery"])
    );
    assert_eq!(
        conflicted["lineage_review"]["current_values"][0]["lineage_ids"],
        json!(["audit"])
    );

    let saved: Vec<Value> = client
        .get(&review_url)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(saved, vec![conflicted, review, before_correction]);
}

#[tokio::test]
async fn saved_feed_import_retains_field_evidence_and_enforces_retention() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let import_url = format!("{base}/feeds/imports");
    let rss = include_str!("../../extraction/benchmarks/feeds/rss.xml");
    let atom = include_str!("../../extraction/benchmarks/feeds/atom.xml");
    let mut candidate_count = 0;

    for (source, xml, kind, expected_fields) in [
        ("workshop-feed", rss, "rss2", 4),
        ("gallery-feed", atom, "atom", 3),
    ] {
        let request = json!({"source_id": source, "content": xml});
        let response = client
            .post(&import_url)
            .json(&request)
            .send()
            .await
            .unwrap();
        assert_eq!(response.status(), reqwest::StatusCode::CREATED);
        let receipt: Value = response.json().await.unwrap();
        assert_eq!(receipt["disposition"], "accepted");
        assert_eq!(receipt["kind"], kind);
        assert_eq!(
            receipt["feed_sha256"],
            extraction::sha256_hex(xml.as_bytes())
        );

        let mut field_count = 0;
        for entry in receipt["entries"].as_array().unwrap() {
            for field in entry["fields"].as_array().unwrap() {
                field_count += 1;
                let id = field["document_version_id"].as_str().unwrap();
                let document: Value = client
                    .get(format!("{base}/documents/{id}"))
                    .send()
                    .await
                    .unwrap()
                    .error_for_status()
                    .unwrap()
                    .json()
                    .await
                    .unwrap();
                let text = document["normalized_text"].as_str().unwrap();
                assert_eq!(
                    document["feed_locations"][0],
                    json!({
                        "attempt_id": receipt["attempt_id"],
                        "entry_position": entry["position"], "locator": field["locator"],
                    })
                );
                assert!(!text.contains("hidden script"));
                assert_eq!(
                    document["normalized_text_sha256"],
                    extraction::sha256_hex(text.as_bytes())
                );
                for candidate in document["candidates"].as_array().unwrap() {
                    let start = candidate["start_byte"].as_u64().unwrap() as usize;
                    let end = candidate["end_byte"].as_u64().unwrap() as usize;
                    assert_eq!(text.get(start..end), candidate["quote"].as_str());
                    candidate_count += 1;
                }
            }
        }
        assert_eq!(field_count, expected_fields);

        if kind == "rss2" {
            assert_eq!(receipt["entries"][0]["item_id"], "workshop-17");
            assert!(receipt["entries"][0]["updated_at"].is_null());
            assert!(receipt["entries"][1]["item_id"].is_null());
            assert_eq!(
                receipt["entries"][1]["links"][0]["reason"],
                "link_query_withheld"
            );
        } else {
            let entry = &receipt["entries"][0];
            assert_eq!(entry["published_at"], "2026-11-24T09:00:00Z");
            assert_eq!(entry["updated_at"], "2026-11-26T12:00:00Z");
            assert_eq!(
                entry["links"][0]["url"],
                "https://gallery.example/notices/west-wing"
            );
            assert_eq!(entry["links"][1]["reason"], "unsupported_link_scheme");
            assert_eq!(receipt["pagination"][0]["reason"], "link_query_withheld");
        }

        let receipt_url = format!("{import_url}/{}", receipt["attempt_id"].as_str().unwrap());
        let saved: Value = client
            .get(receipt_url)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(saved, receipt);
        let replay: Value = client
            .post(&import_url)
            .json(&request)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_ne!(replay["attempt_id"], receipt["attempt_id"]);
        assert_eq!(replay["entries"], receipt["entries"]);
    }
    assert_eq!(candidate_count, 8);

    let title_only: Value = client
        .post(&import_url)
        .json(&json!({
            "source_id": "titles", "content": rss, "retention": "title_only",
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(title_only["entries"][0]["item_id"], "workshop-17");
    assert_eq!(
        title_only["entries"][0]["fields"].as_array().unwrap().len(),
        1
    );
    assert_eq!(title_only["entries"][0]["fields"][0]["locator"], "title");
    assert_eq!(title_only["entries"][0]["links"], json!([]));
    assert!(title_only["entries"][0]["published_at"].is_null());

    for (content, retention, reason) in [
        (rss, "metadata_only", "metadata_only"),
        (
            "<!DOCTYPE rss><rss version=\"2.0\"></rss>",
            "fields",
            "xml_doctype_disallowed",
        ),
    ] {
        let skipped: Value = client
            .post(&import_url)
            .json(&json!({
                "source_id": "withheld", "content": content, "retention": retention,
            }))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(skipped["disposition"], "skipped");
        assert_eq!(skipped["reason"], reason);
        assert!(skipped["feed_sha256"].is_null());
        assert_eq!(skipped["entries"], json!([]));
    }
    let documents: Vec<Value> = client
        .get(format!("{base}/documents"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(documents.len(), 8);
    let attempts: Vec<Value> = client
        .get(format!("{base}/attempts"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(attempts.len(), 7);
    assert!(attempts.iter().all(|attempt| attempt["format"] == "feed"));
}

#[tokio::test]
async fn live_routes_require_json_and_record_origin_cooldowns_without_fetching() {
    let (base, dir) = spawn_test_app().await;
    let pool = db::connect(dir.path().join("test.db").to_str().unwrap())
        .await
        .unwrap();
    for origin in [
        "https://news.ycombinator.com",
        "https://hacker-news.firebaseio.com",
    ] {
        sqlx::query("INSERT INTO acquisition_cooldowns VALUES (?, unixepoch('subsec') + 60)")
            .bind(origin)
            .execute(&pool)
            .await
            .unwrap();
    }
    let client = reqwest::Client::new();
    let url = format!("{base}/feeds/imports/hacker-news/rss");
    let form = client
        .post(&url)
        .header("content-type", "application/x-www-form-urlencoded")
        .body("")
        .send()
        .await
        .unwrap();
    assert_eq!(form.status(), reqwest::StatusCode::UNSUPPORTED_MEDIA_TYPE);
    let invalid = client
        .post(&url)
        .json(&json!({"url": "https://example.invalid/"}))
        .send()
        .await
        .unwrap();
    assert_eq!(invalid.status(), reqwest::StatusCode::UNPROCESSABLE_ENTITY);

    let unknown = client
        .post(format!("{base}/feeds/imports/hacker-news/unregistered"))
        .json(&json!({}))
        .send()
        .await
        .unwrap();
    assert_eq!(unknown.status(), reqwest::StatusCode::BAD_REQUEST);
    for (channel, policy) in [
        ("rss", "hacker-news-rss-title-only-v1"),
        ("page", "hacker-news-front-page-v1-title-only"),
        ("api", "hacker-news-public-api-v1-title-only"),
    ] {
        let receipt: Value = client
            .post(format!("{base}/feeds/imports/hacker-news/{channel}"))
            .json(&json!({}))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(receipt["disposition"], "deferred");
        assert_eq!(receipt["reason"], "origin_cooldown");
        assert_eq!(receipt["retention"], "title_only");
        assert_eq!(receipt["acquisition"]["policy"], policy);
        assert_eq!(receipt["acquisition"]["requests"], json!([]));
        assert_eq!(receipt["entries"], json!([]));
        let saved: Value = client
            .get(format!(
                "{base}/feeds/imports/{}",
                receipt["attempt_id"].as_str().unwrap()
            ))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        assert_eq!(receipt, saved);
    }
}

#[tokio::test]
async fn discovery_receipts_keep_ordered_decisions_and_withhold_sensitive_urls() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let policy = json!({"schema_version": 1, "sources": [{
        "source_id": "manual", "origin": "https://manual.example", "allowed_paths": ["/docs", "/sitemap.xml"],
        "permitted_modes": ["http_get"], "max_requests": 1, "crawl_delay_seconds": 0
    }]});
    let import = format!("{base}/discovery/imports");
    let attempts_url = format!("{base}/attempts");
    let mut accepted = None;
    for (parent, content, disposition, reason) in [
        (
            "https://manual.example/docs/index.html",
            r##"<a href="a">A</a><a href="a#part">Repeat</a><a href="b?token=withhold-me">B</a><a href="c">C</a>"##,
            "accepted",
            None,
        ),
        (
            "https://other.example/index.html",
            "<a href='/docs'>Ignored</a>",
            "restricted",
            Some("outside_registry"),
        ),
        (
            "https://manual.example/docs/index.html?token=withhold-me",
            "Ignored",
            "skipped",
            Some("unsafe_parent"),
        ),
    ] {
        let request =
            json!({"parent_url": parent, "format": "html", "content": content, "registry": policy});
        let response = client.post(&import).json(&request).send().await.unwrap();
        assert_eq!(response.status(), reqwest::StatusCode::CREATED);
        let row: Value = response.json().await.unwrap();
        assert_eq!(row["disposition"], disposition);
        assert_eq!(row["reason"].as_str(), reason);
        assert!(!row.to_string().contains("withhold-me"));
        if disposition == "accepted" {
            assert_eq!(
                row["snapshot_sha256"],
                extraction::sha256_hex(content.as_bytes())
            );
            assert_eq!(
                row["discovery"]["targets"][0]["url"],
                "https://manual.example/docs/a"
            );
            assert_eq!(row["discovery"]["targets"][1]["duplicate_of"], 1);
            assert_eq!(row["discovery"]["targets"][2]["reason"], "query_withheld");
            assert_eq!(row["discovery"]["targets"][3]["reason"], "source_budget");
            accepted = Some(row);
        } else {
            assert!(row["discovery"].is_null());
        }
    }
    let receipt = accepted.unwrap();
    let stored: Value = client
        .get(format!(
            "{import}/{}",
            receipt["attempt_id"].as_str().unwrap()
        ))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(stored, receipt);
    let attempts: Vec<Value> = client
        .get(attempts_url)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(attempts.len(), 3);
    assert!(
        attempts
            .iter()
            .all(|row| row["format"] == "discovery" && row["metadata_only"] == true)
    );
}

#[tokio::test]
async fn retention_deadlines_remove_document_feed_and_review_content() {
    use time::{Duration, OffsetDateTime, format_description::well_known::Rfc3339};

    let (base, dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let deadline = OffsetDateTime::now_utc() + Duration::seconds(7);
    let until = deadline.format(&Rfc3339).unwrap();
    let extract_url = format!("{base}/documents/extract");
    let feed_url = format!("{base}/feeds/imports");
    let review_url = format!("{base}/reviews");

    let expired: Value = client
        .post(&extract_url)
        .json(&json!({
            "source_id": "old", "format": "html",
            "content": "<title>Ignored metadata</title><p>Contains 7 kg.</p>",
            "retain_until": "2000-01-01T00:00:00Z",
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(expired["attempt"]["reason"], "retention_expired");
    assert!(expired["attempt"]["metadata"].is_null() && expired["document"].is_null());

    let content = "<title>Workshop note</title><p>The café contains 15 kg of supplies.</p>";
    let mut versions = Vec::new();
    for retain_until in [None, Some(&until), Some(&until)] {
        let result: Value = client.post(&extract_url).json(&json!({
            "source_id": "same-source", "format": "html_body", "content": content, "retain_until": retain_until,
        })).send().await.unwrap().error_for_status().unwrap().json().await.unwrap();
        assert_eq!(result["attempt"]["disposition"], "accepted");
        versions.push(result["document"].clone());
    }
    assert_ne!(versions[0]["id"], versions[1]["id"]);
    assert_eq!(versions[1]["id"], versions[2]["id"]);
    assert_eq!(
        versions[0]["normalized_text_sha256"],
        versions[1]["normalized_text_sha256"]
    );
    assert_eq!(versions[1]["retain_until_unix"], deadline.unix_timestamp());
    let timed = versions[1]["id"].as_str().unwrap();
    let untimed = versions[0]["id"].as_str().unwrap();
    let detail = client
        .get(format!("{base}/documents/{timed}"))
        .send()
        .await
        .unwrap();
    assert_eq!(detail.status(), reqwest::StatusCode::OK);
    assert_eq!(detail.headers()["cache-control"], "no-store");

    let feed: Value = client.post(&feed_url).json(&json!({
        "source_id": "timed-feed", "retain_until": until,
        "content": "<rss version='2.0'><channel><title>Workshop</title><item><guid>secret-entry</guid><title>Inspection on 2026-11-27</title><description>Bring 3 kg of equipment</description></item></channel></rss>",
    })).send().await.unwrap().error_for_status().unwrap().json().await.unwrap();
    assert_eq!(feed["entries"][0]["item_id"], "secret-entry");
    let feed_id = feed["attempt_id"].as_str().unwrap();
    let feed_doc = feed["entries"][0]["fields"][0]["document_version_id"]
        .as_str()
        .unwrap();

    let selections =
        [timed, untimed].map(|id| json!({"document_version_id": id, "quote": "15 kg"}));
    let saved: Value = client
        .post(&review_url)
        .json(&json!({
            "question": "Does the note say 15 kg?", "selections": selections,
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(saved["total_verified"], 2);
    assert_eq!(saved["retain_until_unix"], deadline.unix_timestamp());
    assert_eq!(saved["retention_expired"], false);

    let remaining = deadline.unix_timestamp() - OffsetDateTime::now_utc().unix_timestamp();
    tokio::time::sleep(std::time::Duration::from_secs(
        remaining.max(0).unsigned_abs(),
    ))
    .await;

    for id in [timed, feed_doc] {
        let detail = client
            .get(format!("{base}/documents/{id}"))
            .send()
            .await
            .unwrap();
        assert_eq!(detail.status(), reqwest::StatusCode::NOT_FOUND);
    }
    let documents: Vec<Value> = client
        .get(format!("{base}/documents"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(
        documents
            .iter()
            .map(|document| document["id"].as_str().unwrap())
            .collect::<Vec<_>>(),
        [untimed]
    );
    let reviews: Vec<Value> = client
        .get(&review_url)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(reviews[0]["id"], saved["id"]);
    assert_eq!(reviews[0]["retention_expired"], true);
    assert_eq!(reviews[0]["question"], "");
    assert_eq!(reviews[0]["verified"], json!([]));
    assert_eq!(reviews[0]["tallies"], json!({}));

    let withheld: Value = client
        .get(format!("{feed_url}/{feed_id}"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(withheld["reason"], "retention_expired");
    assert_eq!(withheld["retention"], "metadata_only");
    assert!(withheld["feed_sha256"].is_null());
    assert_eq!(withheld["entries"], json!([]));

    let pool = db::connect(dir.path().join("test.db").to_str().unwrap())
        .await
        .unwrap();
    db::purge_expired(&pool).await.unwrap();
    let document_count: i64 = sqlx::query_scalar("SELECT count(*) FROM document_versions")
        .fetch_one(&pool)
        .await
        .unwrap();
    assert_eq!(document_count, 1);
    let timed_candidates: i64 =
        sqlx::query_scalar("SELECT count(*) FROM candidates WHERE document_version_id IN (?, ?)")
            .bind(timed)
            .bind(feed_doc)
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(timed_candidates, 0);
    let raw_review: (String, String, String) =
        sqlx::query_as("SELECT question, verified_json, tallies_json FROM reviews WHERE id = ?")
            .bind(saved["id"].as_str().unwrap())
            .fetch_one(&pool)
            .await
            .unwrap();
    assert_eq!(
        raw_review,
        ("".to_owned(), "[]".to_owned(), "{}".to_owned())
    );
    let raw_feed: String =
        sqlx::query_scalar("SELECT receipt_json FROM feed_imports WHERE attempt_id = ?")
            .bind(feed_id)
            .fetch_one(&pool)
            .await
            .unwrap();
    assert!(!raw_feed.contains("secret-entry"));
    let attempts: Vec<Value> = client
        .get(format!("{base}/attempts"))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(
        attempts
            .iter()
            .filter(|attempt| attempt["reason"] == "retention_expired")
            .count(),
        4
    );

    let revisited: Value = client
        .post(&review_url)
        .json(&json!({
            "question": "Would this quote return after a purge?", "selections": selections,
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(revisited["retention_expired"], true);
    assert_eq!(revisited["question"], "");
}

#[tokio::test]
async fn review_counts_exact_copies_once_across_declared_lineages() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let text = "The gallery reports a load limit of 3 kg.";
    let mut selections = Vec::new();
    let mut documents = Vec::new();

    for (lineage, format, content) in [
        ("publisher", "text", text),
        ("archive", "text", text),
        (
            "reprint",
            "html_body",
            "<p>The gallery reports a load limit of 3 kg.</p>",
        ),
        (
            "inspection",
            "text",
            "An independent inspection recorded 3 kg for the gallery shelf.",
        ),
    ] {
        let result: Value = client
            .post(format!("{base}/documents/extract"))
            .json(&json!({
                "source_id": lineage, "format": format, "content": content,
                "reporting": {"lineage_id": lineage, "revision_id": "v1"}
            }))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        let doc = &result["document"];
        let candidate = doc["candidates"]
            .as_array()
            .unwrap()
            .iter()
            .find(|item| item["kind"] == "quantity")
            .unwrap();
        selections.push(json!({
            "document_version_id": doc["id"], "quote": candidate["quote"], "start_byte": candidate["start_byte"],
            "method": {"rule_id": candidate["rule_id"], "extractor_version": candidate["extractor_version"]},
        }));
        documents.push(doc.clone());
    }

    assert_ne!(documents[0]["id"], documents[1]["id"]);
    assert_eq!(
        documents[0]["payload_sha256"],
        documents[1]["payload_sha256"]
    );
    assert_ne!(
        documents[0]["payload_sha256"],
        documents[2]["payload_sha256"]
    );
    assert_eq!(
        documents[0]["normalized_text_sha256"],
        documents[2]["normalized_text_sha256"]
    );
    assert_ne!(
        documents[0]["normalized_text_sha256"],
        documents[3]["normalized_text_sha256"]
    );

    let url = format!("{base}/reviews");
    let saved: Value = client
        .post(&url)
        .json(&json!({
            "question": "What load limit was reported?", "selections": selections,
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(saved["total_verified"], 4);
    assert_eq!(
        saved["lineage_review"]["current_values"][0]["support_groups"],
        json!([["archive", "publisher", "reprint"], ["inspection"]])
    );
    let verified = saved["verified"].as_array().unwrap();
    for (selection, doc) in verified.iter().zip(&documents) {
        assert_eq!(selection["document_version_id"], doc["id"]);
        assert_eq!(
            selection["content_hashes"]["normalized_text_sha256"],
            doc["normalized_text_sha256"]
        );
        assert_eq!(selection["quote"], "3 kg");
    }

    selections.reverse();
    let reversed: Value = client
        .post(&url)
        .json(&json!({
            "question": "What load limit was reported?", "selections": selections,
        }))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(reversed["lineage_review"], saved["lineage_review"]);
    let history: Vec<Value> = client
        .get(&url)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(history, [reversed, saved]);
}

#[tokio::test]
async fn reported_value_benchmark() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let gold: Value = serde_json::from_str(include_str!(
        "../../extraction/benchmarks/provenance/reported-value.json"
    ))
    .unwrap();
    assert_eq!(gold["schema_version"], 1);
    let mut selections = Vec::new();
    let mut expected_evidence = Vec::new();
    let mut withheld_attempts = Vec::new();

    for observation in gold["observations"].as_array().unwrap() {
        let mut request = observation.clone();
        let fields = request.as_object_mut().unwrap();
        fields.remove("evidence");
        fields.remove("withheld");
        fields.insert("format".to_owned(), json!("text"));
        let result: Value = client
            .post(format!("{base}/documents/extract"))
            .json(&request)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();

        if let Some(reason) = observation["withheld"].as_str() {
            assert_eq!(result["attempt"]["reason"], reason);
            assert!(result["document"].is_null());
            withheld_attempts.push(result["attempt"].clone());
            continue;
        }

        assert_eq!(result["attempt"]["disposition"], "accepted");
        let doc = &result["document"];
        let text = doc["normalized_text"].as_str().unwrap();
        let evidence = &observation["evidence"];
        let sentence = evidence["sentence"].as_str().unwrap();
        let quote = evidence["quote"].as_str().unwrap();
        assert_eq!(text.matches(sentence).count(), 1);
        assert_eq!(sentence.matches(quote).count(), 1);
        let start = text.find(sentence).unwrap() + sentence.find(quote).unwrap();
        let end = start + quote.len();
        let matching: Vec<_> = doc["candidates"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|candidate| {
                candidate["kind"] == "quantity"
                    && candidate["start_byte"] == start
                    && candidate["end_byte"] == end
            })
            .collect();
        let [candidate] = matching.as_slice() else {
            panic!(
                "expected one quantity in the labeled passage for {}",
                observation["source_id"]
            );
        };
        assert_eq!(candidate["quote"], quote);
        selections.push(json!({
            "document_version_id": doc["id"], "quote": candidate["quote"], "start_byte": start,
            "method": {"rule_id": candidate["rule_id"], "extractor_version": candidate["extractor_version"]},
        }));
        expected_evidence.push((
            doc["id"].clone(),
            candidate["value"].clone(),
            start,
            end,
            evidence,
        ));
    }

    let expected = &gold["expected_review"];
    assert_eq!(json!(withheld_attempts.len()), expected["withheld"]);
    let url = format!("{base}/reviews");
    let review: Value = client
        .post(&url)
        .json(&json!({"question": gold["question"], "selections": selections}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], expected["total_verified"]);
    assert_eq!(review["unresolved"], json!([]));

    let verified = review["verified"].as_array().unwrap();
    assert_eq!(verified.len(), expected_evidence.len());
    let mut historical = 0;
    for (actual, (document, literal, start, end, evidence)) in
        verified.iter().zip(expected_evidence)
    {
        assert_eq!(actual["document_version_id"], document);
        assert_eq!(actual["candidate"]["value"], literal);
        assert_eq!(actual["quote"], evidence["quote"]);
        assert_eq!(actual["start_byte"], start);
        assert_eq!(actual["end_byte"], end);
        let is_historical = actual["reporting"]["historical"].as_bool().unwrap_or(false);
        assert_eq!(is_historical, evidence["historical"].as_bool().unwrap());
        historical += usize::from(is_historical);
    }
    assert_eq!(json!(historical), expected["historical"]);
    for field in [
        "current_values",
        "conflicting_lineage_ids",
        "unknown_lineage_count",
        "quantity_comparison_version",
    ] {
        assert_eq!(review["lineage_review"][field], expected[field]);
    }

    // An unanchored selection cannot choose between identical quantities in the
    // case-weight and shelf-load sentences on the same document.
    let mut ambiguous = selections[1].clone();
    ambiguous.as_object_mut().unwrap().remove("start_byte");
    let unresolved: Value = client
        .post(&url)
        .json(&json!({"question": gold["question"], "selections": [ambiguous]}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(unresolved["total_verified"], 0);
    assert_eq!(unresolved["unresolved"].as_array().unwrap().len(), 1);
    if let Some(path) = std::env::var_os("PARADIS_E2E_REPORT") {
        let report = json!({
            "schema_version": 1,
            "fixture": "crates/extraction/benchmarks/provenance/reported-value.json",
            "review": review,
            "withheld_attempts": withheld_attempts,
            "ambiguous_selection_review": unresolved,
        });
        let mut output = serde_json::to_string_pretty(&report).unwrap();
        output.push('\n');
        std::fs::write(path, output).expect("write the reported-value benchmark result");
    }
    println!(
        "{}",
        serde_json::to_string_pretty(&review["lineage_review"]).unwrap()
    );
}

#[tokio::test]
async fn review_retains_nonsupporting_passages_without_counting_them() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let mut selections = Vec::new();
    for (source, reporting, content, assessments) in [
        (
            "notice",
            Some(json!({"lineage_id": "gallery", "revision_id": "v1"})),
            "The shelf limit is 5 kg. The empty case weighs 9 kg.",
            &["supports", "different_subject"][..],
        ),
        (
            "audit",
            Some(json!({"lineage_id": "audit", "revision_id": "v1"})),
            "Our inspection recorded a shelf limit of 5 kg.",
            &["supports"][..],
        ),
        ("snippet", None, "9 kg", &["insufficient_context"][..]),
    ] {
        let response: Value = client
            .post(format!("{base}/documents/extract"))
            .json(&json!({
                "source_id": source, "format": "text", "content": content, "reporting": reporting,
            }))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        let doc = &response["document"];
        let candidates: Vec<_> = doc["candidates"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|candidate| candidate["kind"] == "quantity")
            .collect();
        assert_eq!(candidates.len(), assessments.len());
        for (candidate, assessment) in candidates.into_iter().zip(assessments) {
            selections.push(json!({
                "document_version_id": doc["id"], "quote": candidate["quote"],
                "start_byte": candidate["start_byte"], "assessment": assessment,
                "method": {"rule_id": candidate["rule_id"], "extractor_version": candidate["extractor_version"]},
            }));
        }
    }
    let url = format!("{base}/reviews");
    let question = "What shelf limit do the reports support?";
    let review: Value = client
        .post(&url)
        .json(&json!({"question": question, "selections": selections}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], 4);
    assert_eq!(review["unresolved"], json!([]));
    assert_eq!(review["tallies"], json!({"5 kg": 2}));
    assert_eq!(review["lineage_review"]["unknown_lineage_count"], 0);
    assert_eq!(
        review["lineage_review"]["conflicting_lineage_ids"],
        json!([])
    );
    assert_eq!(
        review["lineage_review"]["current_values"],
        json!([{
            "value": {"kind": "quantity", "value": "5", "unit": "kg"},
            "lineage_ids": ["audit", "gallery"],
            "support_groups": [["audit"], ["gallery"]],
        }])
    );
    let verified = review["verified"].as_array().unwrap();
    for (actual, selection) in verified.iter().zip(&selections) {
        for field in ["quote", "document_version_id", "start_byte", "assessment"] {
            assert_eq!(actual[field], selection[field]);
        }
    }

    let mut contradictory = selections[1].clone();
    contradictory["assessment"] = json!("supports");
    let response = client
        .post(&url)
        .json(&json!({"question": question, "selections": [selections[1], contradictory]}))
        .send()
        .await
        .unwrap();
    assert_eq!(response.status(), reqwest::StatusCode::BAD_REQUEST);
    let saved: Vec<Value> = client.get(&url).send().await.unwrap().json().await.unwrap();
    assert_eq!(saved, [review]);
}

#[tokio::test]
async fn review_groups_equivalent_ranges_and_keeps_literal_evidence() {
    let (base, _dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let mut selections = Vec::new();
    for (source, content, quote) in [
        ("notice", "The shelf limit is 5–10 kg.", "5–10 kg"),
        (
            "audit",
            "The inspection found a limit of between 5,000 and 10,000 g.",
            "between 5,000 and 10,000 g",
        ),
    ] {
        let response: Value = client
            .post(format!("{base}/documents/extract"))
            .json(&json!({
                "source_id": source,
                "format": "text",
                "content": content,
                "reporting": {"lineage_id": source, "revision_id": "v1"},
            }))
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json()
            .await
            .unwrap();
        let doc = &response["document"];
        let candidate = doc["candidates"]
            .as_array()
            .unwrap()
            .iter()
            .find(|candidate| candidate["kind"] == "quantity_range")
            .unwrap();
        let start = candidate["start_byte"].as_u64().unwrap() as usize;
        let end = candidate["end_byte"].as_u64().unwrap() as usize;
        assert_eq!(candidate["quote"], quote);
        assert_eq!(content.get(start..end), Some(quote));
        selections.push(json!({
            "document_version_id": doc["id"], "quote": quote, "start_byte": start,
            "method": {"extractor_version": candidate["extractor_version"], "rule_id": candidate["rule_id"]},
        }));
    }
    let url = format!("{base}/reviews");
    let review: Value = client
        .post(&url)
        .json(&json!({"question": "What shelf limits were reported?", "selections": selections}))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], 2);
    assert_eq!(review["verified"][0]["quote"], "5–10 kg");
    assert_eq!(
        review["verified"][1]["candidate"]["value"],
        json!({"kind": "quantity_range", "lower": "5000", "upper": "10000", "unit": "g"})
    );
    assert_eq!(
        review["lineage_review"]["current_values"],
        json!([{
            "value": {"kind": "quantity_range", "lower": "5", "upper": "10", "unit": "kg"},
            "lineage_ids": ["audit", "notice"],
            "support_groups": [["audit"], ["notice"]],
        }])
    );
    let saved: Vec<Value> = client.get(&url).send().await.unwrap().json().await.unwrap();
    assert_eq!(saved, [review]);
}

#[tokio::test]
async fn replay_preserves_candidates_and_reviews_across_extractor_versions() {
    let (base, dir) = spawn_test_app().await;
    let client = reqwest::Client::new();
    let url = format!("{base}/documents/extract");
    let input = json!({
        "source_id": "replay-test",
        "format": "text",
        "content": "The shelf has a load limit of 5 kg.",
    });
    let submit = || async {
        client
            .post(&url)
            .json(&input)
            .send()
            .await
            .unwrap()
            .error_for_status()
            .unwrap()
            .json::<Value>()
            .await
            .unwrap()
    };
    let first = submit().await;
    let doc = &first["document"];
    let current = &doc["candidates"][0];
    assert_eq!(current["quote"], "5 kg");

    // Emulate an existing candidate row written before an extractor upgrade.
    let pool = db::connect(dir.path().join("test.db").to_str().unwrap())
        .await
        .unwrap();
    let previous_method = "surface-fixture-v0";
    sqlx::query("UPDATE candidates SET extractor_version = ? WHERE id = ?")
        .bind(previous_method)
        .bind(current["id"].as_str().unwrap())
        .execute(&pool)
        .await
        .unwrap();

    let (left, right) = tokio::join!(submit(), submit());
    let replayed = &left["document"]["candidates"][0];
    assert_eq!(left["document"]["id"], doc["id"]);
    assert_eq!(right["document"]["id"], doc["id"]);
    assert_eq!(
        left["document"]["candidates"],
        right["document"]["candidates"]
    );
    assert_ne!(replayed["id"], current["id"]);
    assert_eq!(replayed["extractor_version"], current["extractor_version"]);

    let detail: Value = client
        .get(format!("{base}/documents/{}", doc["id"].as_str().unwrap()))
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    let candidates = detail["candidates"].as_array().unwrap();
    assert_eq!(candidates.len(), 2);
    assert_eq!(&candidates[0], replayed);
    assert_eq!(candidates[1]["id"], current["id"]);
    assert_eq!(candidates[1]["extractor_version"], previous_method);

    let review_request = json!({
        "question": "What load limit was reported?",
        "selections": [{
            "document_version_id": doc["id"],
            "quote": current["quote"],
            "start_byte": current["start_byte"],
            "method": {"extractor_version": previous_method, "rule_id": current["rule_id"]},
        }],
    });
    let review: Value = client
        .post(format!("{base}/reviews"))
        .json(&review_request)
        .send()
        .await
        .unwrap()
        .error_for_status()
        .unwrap()
        .json()
        .await
        .unwrap();
    assert_eq!(review["total_verified"], 1);
    assert_eq!(
        review["verified"][0]["candidate"]["value"],
        current["value"]
    );
    assert_eq!(
        review["verified"][0]["candidate"]["method"]["extractor_version"],
        previous_method,
    );

    let attempts_before: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM acquisition_attempts")
        .fetch_one(&pool)
        .await
        .unwrap();
    let mismatched_value = json!({"kind": "quantity", "value": "6", "unit": "kg"}).to_string();
    let replayed_id = replayed["id"].as_str().unwrap();
    sqlx::query("UPDATE candidates SET value_json = ? WHERE id = ?")
        .bind(&mismatched_value)
        .bind(replayed_id)
        .execute(&pool)
        .await
        .unwrap();

    let rejected = client.post(&url).json(&input).send().await.unwrap();
    assert_eq!(
        rejected.status(),
        reqwest::StatusCode::INTERNAL_SERVER_ERROR
    );
    let attempts_after: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM acquisition_attempts")
        .fetch_one(&pool)
        .await
        .unwrap();
    assert_eq!(attempts_after, attempts_before);
    let stored_value: String = sqlx::query_scalar("SELECT value_json FROM candidates WHERE id = ?")
        .bind(replayed_id)
        .fetch_one(&pool)
        .await
        .unwrap();
    assert_eq!(stored_value, mismatched_value);
}
