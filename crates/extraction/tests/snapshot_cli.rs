//! End-to-end contract checks for the saved-snapshot command.

#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

use std::{
    fs,
    path::Path,
    process::{Command, Output},
};

use serde_json::{Value, json};

fn run(manifest: &Path, flags: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_paradis-snapshot"))
        .current_dir(std::env::temp_dir())
        .args(flags)
        .arg("--manifest")
        .arg(manifest)
        .output()
        .unwrap()
}

fn batch_at(directory: &Path) -> Output {
    let manifest = json!({
        "schema_version": 1,
        "inputs": [
            {"source_id":"gallery/news", "path":"news.HTML"},
            {"source_id":"restricted", "path":"intentionally-absent.txt", "metadata_only":true},
            {"source_id":"shell", "path":"empty-app.html"},
            {"source_id":"missing", "path":"absent.txt"},
            {"source_id":"invalid", "path":"invalid.txt"},
            {"source_id":"oversized", "path":"large.txt"},
            {"source_id":"audit", "path":"audit.txt"},
        ],
    });
    fs::write(
        directory.join("news.HTML"),
        "<main><p>Café shelf limit is 5 kg.</p></main><script>raw-only-marker</script>",
    )
    .unwrap();
    fs::write(
        directory.join("empty-app.html"),
        r#"<main id="app"></main><script type="module" src="/bundle.js"></script>"#,
    )
    .unwrap();
    fs::write(directory.join("invalid.txt"), [0xff]).unwrap();
    fs::write(directory.join("large.txt"), vec![b'x'; 2 * 1024 * 1024 + 1]).unwrap();
    fs::write(directory.join("audit.txt"), "The shelf limit is 7 kg.").unwrap();
    let path = directory.join("inputs.json");
    fs::write(&path, serde_json::to_vec(&manifest).unwrap()).unwrap();
    run(&path, &[])
}

#[test]
fn replays_portable_batches_with_evidence_and_a_disposition_for_each_input() {
    let first = tempfile::tempdir().unwrap();
    let second = tempfile::tempdir().unwrap();
    let result = batch_at(first.path());
    let repeated = batch_at(second.path());
    assert!(result.status.success());
    assert!(repeated.status.success());
    assert!(result.stderr.is_empty());
    assert_eq!(result.stdout, repeated.stdout);

    let output = String::from_utf8(result.stdout).unwrap();
    assert!(output.ends_with('\n'));
    assert!(!output.contains("raw-only-marker"));
    assert!(!output.contains(first.path().to_str().unwrap()));
    let rows: Vec<Value> = output
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let mut position = 0;
    for (index, (source, disposition, reason)) in [
        ("gallery/news", "accepted", None),
        ("restricted", "skipped", Some("metadata_only")),
        ("shell", "uncertain", Some("likely_javascript_shell")),
        ("missing", "skipped", Some("unreadable_input")),
        ("invalid", "skipped", Some("invalid_utf8")),
        ("oversized", "skipped", Some("input_too_large")),
        ("audit", "accepted", None),
    ]
    .into_iter()
    .enumerate()
    {
        let attempt = &rows[position];
        let index = index + 1;
        assert_eq!(attempt["schema_version"], 1);
        assert_eq!(attempt["record_type"], "attempt");
        assert_eq!(attempt["attempt_index"], index);
        assert_eq!(attempt["source_id"], source);
        assert_eq!(attempt["disposition"], disposition);
        assert_eq!(attempt["reason"], json!(reason));
        position += 1;

        if disposition == "accepted" {
            let row = &rows[position];
            assert_eq!(row["schema_version"], 1);
            assert_eq!(row["record_type"], "document");
            assert_eq!(row["attempt_index"], index);
            let document = &row["document"];
            assert_eq!(document["id"], attempt["document_version_id"]);
            assert_eq!(document["source_id"], source);
            assert!(document["payload_sha256"].as_str().is_some());
            assert!(document["normalized_text_sha256"].as_str().is_some());
            let text = document["normalized_text"].as_str().unwrap();
            let count = row["candidate_count"].as_u64().unwrap() as usize;
            assert_eq!(count, 1);
            let candidate_row = &rows[position + 1];
            assert_eq!(candidate_row["schema_version"], 1);
            assert_eq!(candidate_row["record_type"], "candidate");
            assert_eq!(candidate_row["attempt_index"], index);
            let candidate = &candidate_row["candidate"];
            let evidence = &candidate["evidence"];
            let start = evidence["start_byte"].as_u64().unwrap() as usize;
            let end = evidence["end_byte"].as_u64().unwrap() as usize;
            assert_eq!(evidence["document_version_id"], document["id"]);
            assert_eq!(text.get(start..end), evidence["quote"].as_str());
            assert!(candidate["extractor_version"].as_str().is_some());
            assert!(candidate["rule_id"].as_str().is_some());
            position += count + 1;
        } else {
            assert!(attempt["document_version_id"].is_null());
        }
    }
    assert_eq!(position, rows.len());
}

#[test]
fn validates_manifest_before_export_and_can_withhold_every_input() {
    let directory = tempfile::tempdir().unwrap();
    let manifest = directory.path().join("input.json");
    let inputs = json!([
        {"source_id":"valid", "path":"first.txt"},
        {"source_id":"", "path":"second.txt"},
    ]);
    fs::write(
        &manifest,
        json!({"schema_version": 1, "inputs": inputs}).to_string(),
    )
    .unwrap();
    let invalid = run(&manifest, &[]);
    assert!(!invalid.status.success());
    assert!(invalid.stdout.is_empty());

    fs::write(
        &manifest,
        json!({"schema_version": 1, "inputs": [inputs[0]]}).to_string(),
    )
    .unwrap();
    let withheld = run(&manifest, &["--metadata-only"]);
    assert!(withheld.status.success());
    let record: Value = serde_json::from_slice(&withheld.stdout).unwrap();
    assert_eq!(record["reason"], "metadata_only");
    assert_eq!(record["metadata_only"], true);
    assert_eq!(record["source_id"], "valid");
    assert!(record["document_version_id"].is_null());
}
