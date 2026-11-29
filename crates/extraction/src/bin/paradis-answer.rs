//! Analyze retained crawl reports or a local snapshot manifest for reported values.

use std::{
    error::Error,
    fs,
    io::{Read, Write},
    path::{Component, Path, PathBuf},
};

#[cfg(feature = "local-nli")]
use extraction::local_nli::DebertaNli;
use extraction::{
    InputFormat, PageDecision,
    reported_value::{
        ReportedDocument, analyze_reported_values_with_nli, documents_from_crawl_report,
    },
};
use serde::Serialize;
use serde_json::Value;
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

const MAX_REPORT_BYTES: u64 = 24 * 1024 * 1024;
const MAX_MANIFEST_BYTES: u64 = 1024 * 1024;
const MAX_SNAPSHOT_BYTES: u64 = 2 * 1024 * 1024;
const MAX_SNAPSHOTS: usize = 256;
const USAGE: &str = "Usage: paradis-answer --question TEXT (--crawl-report PATH | --manifest PATH | --observations PATH) --output PATH [--nli-onnx PATH --tokenizer-json PATH]

Analyzes retained normalized text only. The report contains evidence offsets and
source metadata, not normalized document bodies. Manifest input reads each permitted
snapshot locally and ignores reviewer-selected evidence/expected-output fields.";

#[derive(Debug, Default)]
struct Args {
    question: Option<String>,
    crawl_report: Option<PathBuf>,
    manifest: Option<PathBuf>,
    observations: Option<PathBuf>,
    output: Option<PathBuf>,
    nli_onnx: Option<PathBuf>,
    tokenizer_json: Option<PathBuf>,
}

#[derive(Debug, Serialize)]
struct InputSummary {
    kind: &'static str,
    documents_considered: usize,
    retained_documents: usize,
    withheld_metadata_only: usize,
    withheld_expired: usize,
    rejected_or_unreadable: usize,
}

#[derive(Debug, Serialize)]
struct AnswerOutput {
    schema_version: u32,
    question: String,
    input: InputSummary,
    #[serde(skip_serializing_if = "Option::is_none")]
    acquisition_report: Option<Value>,
    reported_value_analysis: extraction::reported_value::ReportedValueReport,
}

fn main() -> Result<(), Box<dyn Error>> {
    let args = parse_args()?;
    #[cfg(feature = "local-nli")]
    let mut classifier = load_classifier(&args)?;
    #[cfg(not(feature = "local-nli"))]
    let _classifier = load_classifier(&args)?;
    let question = args.question.clone().ok_or(USAGE)?;
    if question.trim().is_empty() || question.len() > 2_000 {
        return Err("--question must contain 1–2,000 UTF-8 bytes".into());
    }
    let output = args.output.clone().ok_or(USAGE)?;
    if output.exists() {
        return Err("output already exists; choose a new report path".into());
    }
    let (documents, input, acquisition_report) = if let Some(path) = args.crawl_report {
        let content = read_limited(&path, MAX_REPORT_BYTES)?;
        let value: Value = serde_json::from_str(&content)?;
        let documents = documents_from_crawl_report(&value)?;
        let acquisition = value
            .get("acquisition_report")
            .cloned()
            .unwrap_or_else(|| value.clone());
        let count = documents.len();
        (
            documents,
            InputSummary {
                kind: "saved_crawl_report",
                documents_considered: acquisition["pages"].as_array().map_or(0, Vec::len),
                retained_documents: count,
                withheld_metadata_only: 0,
                withheld_expired: 0,
                rejected_or_unreadable: 0,
            },
            Some(acquisition),
        )
    } else if let Some(path) = args.manifest {
        let (documents, input) = load_manifest(&path)?;
        (documents, input, None)
    } else if let Some(path) = args.observations {
        let (documents, input) = load_observations(&path)?;
        (documents, input, None)
    } else {
        return Err(USAGE.into());
    };
    #[cfg(feature = "local-nli")]
    let analysis = analyze_reported_values_with_nli(
        &question,
        &documents,
        classifier
            .as_mut()
            .map(|model| model as &mut dyn extraction::reported_value::NliClassifier),
    )?;
    #[cfg(not(feature = "local-nli"))]
    let analysis = analyze_reported_values_with_nli(&question, &documents, None)?;
    let result = AnswerOutput {
        schema_version: 1,
        question,
        input,
        acquisition_report,
        reported_value_analysis: analysis,
    };
    write_new_json(&output, &result)?;
    println!("Saved {}", output.display());
    Ok(())
}

fn parse_args() -> Result<Args, Box<dyn Error>> {
    let mut args = Args::default();
    let mut input_mode = None;
    let mut options = std::env::args_os().skip(1);
    while let Some(option) = options.next() {
        let Some(option) = option.to_str() else {
            return Err(USAGE.into());
        };
        match option {
            "--help" | "-h" => {
                println!("{USAGE}");
                std::process::exit(0);
            }
            "--question" if args.question.is_none() => {
                args.question = Some(
                    options
                        .next()
                        .and_then(|value| value.into_string().ok())
                        .ok_or("--question needs UTF-8 text")?,
                );
            }
            "--crawl-report" if args.crawl_report.is_none() => {
                input_mode = Some("crawl_report");
                args.crawl_report =
                    Some(options.next().ok_or("--crawl-report needs a path")?.into());
            }
            "--manifest" if args.manifest.is_none() => {
                input_mode = Some("manifest");
                args.manifest = Some(options.next().ok_or("--manifest needs a path")?.into());
            }
            "--observations" if args.observations.is_none() => {
                input_mode = Some("observations");
                args.observations =
                    Some(options.next().ok_or("--observations needs a path")?.into());
            }
            "--output" if args.output.is_none() => {
                args.output = Some(options.next().ok_or("--output needs a path")?.into());
            }
            "--nli-onnx" if args.nli_onnx.is_none() => {
                args.nli_onnx = Some(options.next().ok_or("--nli-onnx needs a path")?.into());
            }
            "--tokenizer-json" if args.tokenizer_json.is_none() => {
                args.tokenizer_json = Some(
                    options
                        .next()
                        .ok_or("--tokenizer-json needs a path")?
                        .into(),
                );
            }
            _ => return Err(USAGE.into()),
        }
    }
    if args.question.is_none()
        || args.output.is_none()
        || [
            args.crawl_report.is_some(),
            args.manifest.is_some(),
            args.observations.is_some(),
        ]
        .into_iter()
        .filter(|has_input| *has_input)
        .count()
            != 1
        || input_mode.is_none()
    {
        return Err(USAGE.into());
    }
    Ok(args)
}

#[cfg(feature = "local-nli")]
fn load_classifier(args: &Args) -> Result<Option<DebertaNli>, Box<dyn Error>> {
    match (&args.nli_onnx, &args.tokenizer_json) {
        (Some(model), Some(tokenizer)) => Ok(Some(DebertaNli::from_files(model, tokenizer)?)),
        (None, None) => Ok(None),
        _ => Err("--nli-onnx and --tokenizer-json must be supplied together".into()),
    }
}

#[cfg(not(feature = "local-nli"))]
fn load_classifier(args: &Args) -> Result<Option<()>, Box<dyn Error>> {
    if args.nli_onnx.is_some() || args.tokenizer_json.is_some() {
        return Err("rebuild with --features local-nli to enable ONNX inference".into());
    }
    Ok(None)
}

fn load_manifest(path: &Path) -> Result<(Vec<ReportedDocument>, InputSummary), Box<dyn Error>> {
    let raw = read_limited(path, MAX_MANIFEST_BYTES)?;
    let manifest: Value = serde_json::from_str(&raw)?;
    if manifest["schema_version"].as_u64() != Some(1) {
        return Err("unsupported snapshot manifest schema version".into());
    }
    let snapshots = manifest["snapshots"]
        .as_array()
        .ok_or("snapshot manifest must contain a snapshots array")?;
    if snapshots.is_empty() || snapshots.len() > MAX_SNAPSHOTS {
        return Err(format!("snapshot manifest must contain 1–{MAX_SNAPSHOTS} entries").into());
    }
    let base = path
        .parent()
        .unwrap_or_else(|| Path::new("."))
        .canonicalize()?;
    let mut documents = Vec::new();
    let mut summary = InputSummary {
        kind: "local_snapshot_manifest",
        documents_considered: snapshots.len(),
        retained_documents: 0,
        withheld_metadata_only: 0,
        withheld_expired: 0,
        rejected_or_unreadable: 0,
    };
    for entry in snapshots {
        if entry["retention"].as_str() == Some("metadata_only") {
            summary.withheld_metadata_only += 1;
            continue;
        }
        if is_expired(entry.get("retain_until"))? {
            summary.withheld_expired += 1;
            continue;
        }
        let Some(snapshot_path) = entry["path"].as_str().map(PathBuf::from) else {
            summary.rejected_or_unreadable += 1;
            continue;
        };
        if snapshot_path.is_absolute()
            || snapshot_path
                .components()
                .any(|part| !matches!(part, Component::Normal(_)))
        {
            summary.rejected_or_unreadable += 1;
            continue;
        }
        let path = match base.join(snapshot_path).canonicalize() {
            Ok(path) if path.starts_with(&base) => path,
            _ => {
                summary.rejected_or_unreadable += 1;
                continue;
            }
        };
        let raw = match read_limited(&path, MAX_SNAPSHOT_BYTES) {
            Ok(raw) => raw,
            Err(_) => {
                summary.rejected_or_unreadable += 1;
                continue;
            }
        };
        let Some(source_id) = entry["source_id"].as_str() else {
            summary.rejected_or_unreadable += 1;
            continue;
        };
        let format = match path.extension().and_then(|value| value.to_str()) {
            Some("txt") => InputFormat::Text,
            Some("html" | "htm") => InputFormat::Html,
            _ => {
                summary.rejected_or_unreadable += 1;
                continue;
            }
        };
        let inspection = match format.inspect(source_id, &raw) {
            Ok(inspection) => inspection,
            Err(_) => {
                summary.rejected_or_unreadable += 1;
                continue;
            }
        };
        if inspection.page_screening.as_ref().is_some_and(|screening| {
            matches!(
                screening.decision(),
                PageDecision::Skipped(_) | PageDecision::Uncertain(_)
            )
        }) {
            summary.rejected_or_unreadable += 1;
            continue;
        }
        let Some(document) = inspection.document else {
            summary.rejected_or_unreadable += 1;
            continue;
        };
        documents.push(ReportedDocument {
            source_id: source_id.to_owned(),
            document_version_id: document.id().to_owned(),
            source_url: None,
            normalized_text: document.text().to_owned(),
            attestation_id: entry["attestation_id"].as_str().map(str::to_owned),
            copied_from: entry["copied_from"].as_str().map(str::to_owned),
            supersedes: entry["supersedes"].as_str().map(str::to_owned),
            snapshot_id: entry["id"].as_str().map(str::to_owned),
            cited_source_ids: entry["cited_source_ids"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .map(str::to_owned)
                .collect(),
        });
        summary.retained_documents += 1;
    }
    Ok((documents, summary))
}

fn load_observations(path: &Path) -> Result<(Vec<ReportedDocument>, InputSummary), Box<dyn Error>> {
    let raw = read_limited(path, MAX_MANIFEST_BYTES)?;
    let input: Value = serde_json::from_str(&raw)?;
    if input["schema_version"].as_u64() != Some(1) {
        return Err("unsupported reported-value observations schema version".into());
    }
    let observations = input["observations"]
        .as_array()
        .ok_or("observations input must contain an observations array")?;
    if observations.is_empty() || observations.len() > MAX_SNAPSHOTS {
        return Err(format!("observations input must contain 1–{MAX_SNAPSHOTS} entries").into());
    }
    let mut documents = Vec::new();
    let mut summary = InputSummary {
        kind: "reported_value_observations",
        documents_considered: observations.len(),
        retained_documents: 0,
        withheld_metadata_only: 0,
        withheld_expired: 0,
        rejected_or_unreadable: 0,
    };
    for (index, observation) in observations.iter().enumerate() {
        if observation["metadata_only"].as_bool() == Some(true)
            || observation["withheld"].as_str() == Some("metadata_only")
        {
            summary.withheld_metadata_only += 1;
            continue;
        }
        if observation["withheld"].as_str() == Some("retention_expired")
            || is_expired(observation.get("retain_until"))?
        {
            summary.withheld_expired += 1;
            continue;
        }
        let (Some(source_id), Some(content)) = (
            observation["source_id"].as_str(),
            observation["content"].as_str(),
        ) else {
            summary.rejected_or_unreadable += 1;
            continue;
        };
        let inspected = match InputFormat::Text.inspect(source_id, content) {
            Ok(inspection) => inspection,
            Err(_) => {
                summary.rejected_or_unreadable += 1;
                continue;
            }
        };
        let Some(document) = inspected.document else {
            summary.rejected_or_unreadable += 1;
            continue;
        };
        let reporting = observation.get("reporting");
        let lineage = reporting
            .and_then(|value| value.get("lineage_id"))
            .and_then(Value::as_str);
        let revision = reporting
            .and_then(|value| value.get("revision_id"))
            .and_then(Value::as_str);
        let supersedes_revision = reporting
            .and_then(|value| value.get("supersedes_revision_id"))
            .and_then(Value::as_str);
        let snapshot_id = match (lineage, revision) {
            (Some(lineage), Some(revision)) => Some(format!("{lineage}/{revision}")),
            _ => Some(format!("observation-{index}")),
        };
        let supersedes = match (lineage, supersedes_revision) {
            (Some(lineage), Some(revision)) => Some(format!("{lineage}/{revision}")),
            _ => None,
        };
        documents.push(ReportedDocument {
            source_id: source_id.to_owned(),
            document_version_id: document.id().to_owned(),
            source_url: None,
            normalized_text: document.text().to_owned(),
            attestation_id: lineage.map(str::to_owned),
            copied_from: None,
            supersedes,
            snapshot_id,
            cited_source_ids: reporting
                .and_then(|value| value.get("cited_source_ids"))
                .and_then(Value::as_array)
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .map(str::to_owned)
                .collect(),
        });
        summary.retained_documents += 1;
    }
    Ok((documents, summary))
}

fn is_expired(value: Option<&Value>) -> Result<bool, Box<dyn Error>> {
    let Some(value) = value.and_then(Value::as_str) else {
        return Ok(false);
    };
    let deadline = OffsetDateTime::parse(value, &Rfc3339)?;
    Ok(deadline <= OffsetDateTime::now_utc())
}

fn read_limited(path: &Path, limit: u64) -> Result<String, Box<dyn Error>> {
    if !path.metadata()?.is_file() {
        return Err("input is not a regular file".into());
    }
    let file = fs::File::open(path)?;
    let mut bytes = Vec::new();
    file.take(limit + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > limit {
        return Err(format!("{} exceeds the {} byte limit", path.display(), limit).into());
    }
    Ok(String::from_utf8(bytes)?)
}

fn write_new_json(path: &Path, value: &impl Serialize) -> Result<(), Box<dyn Error>> {
    let parent = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)?;
    let mut bytes = serde_json::to_vec_pretty(value)?;
    bytes.push(b'\n');
    let mut file = tempfile::NamedTempFile::new_in(parent)?;
    file.write_all(&bytes)?;
    file.persist_noclobber(path)?;
    Ok(())
}
