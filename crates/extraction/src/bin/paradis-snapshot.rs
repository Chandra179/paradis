//! Offline JSON Lines extraction from saved UTF-8 snapshots.

use std::{
    env,
    error::Error,
    fs::File,
    io::{self, BufWriter, Read, Write},
    path::{Path, PathBuf},
};

use extraction::{DependencyParse, Extractor, InputFormat, PageDecision};
use serde::Deserialize;
use serde_json::json;

const INPUT_BYTES: u64 = 2 * 1024 * 1024;
const ANNOTATION_BYTES: u64 = 16 * 1024 * 1024;
const MANIFEST_BYTES: u64 = 1024 * 1024;
const MAX_INPUTS: usize = 256;
const SCHEMA_VERSION: u32 = 1;
const USAGE: &str =
    "Usage: paradis-snapshot [--html-body] [--metadata-only] [--source-id ID] -- PATH...
       paradis-snapshot [--html-body] [--metadata-only] --manifest PATH
       paradis-snapshot [--html-body] [--source-id ID] --dependencies PATH -- PATH

Reads saved UTF-8 .txt, .html, or .htm files and writes JSON Lines to stdout.
Use --metadata-only to record an attempt without opening its snapshot.
A manifest supplies stable source IDs and per-input metadata-only handling.";

struct Input {
    path: PathBuf,
    source_id: Option<String>,
    metadata_only: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema_version: u32,
    inputs: Vec<ManifestInput>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ManifestInput {
    path: PathBuf,
    source_id: String,
    #[serde(default)]
    metadata_only: bool,
}

pub(crate) fn main() -> Result<(), Box<dyn Error>> {
    let mut args = env::args_os().skip(1);
    let mut body = false;
    let mut metadata_only = false;
    let mut annotations = None;
    let mut manifest = None;
    let mut source_id = None;
    while let Some(option) = args.next() {
        match option.to_str() {
            Some("--") => break,
            Some("-h" | "--help") => {
                writeln!(io::stdout().lock(), "{USAGE}")?;
                return Ok(());
            }
            Some("--html-body") => body = true,
            Some("--metadata-only") => metadata_only = true,
            Some("--dependencies") if annotations.is_none() => {
                annotations = Some(args.next().ok_or("expected dependency annotations path")?);
            }
            Some("--manifest") if manifest.is_none() => {
                manifest = Some(args.next().ok_or("expected manifest path")?);
            }
            Some("--source-id") if source_id.is_none() => {
                let id = args
                    .next()
                    .and_then(|value| value.into_string().ok())
                    .ok_or("expected UTF-8 source ID")?;
                validate_source_id(&id)?;
                source_id = Some(id);
            }
            _ => return Err(USAGE.into()),
        }
    }
    let paths: Vec<_> = args.take(MAX_INPUTS + 1).collect();
    let inputs = if let Some(manifest) = manifest {
        if !paths.is_empty() || source_id.is_some() {
            return Err("--manifest cannot be combined with paths or --source-id".into());
        }
        load_manifest(Path::new(&manifest), metadata_only)?
    } else {
        validate_count(paths.len())?;
        if source_id.is_some() && paths.len() != 1 {
            return Err("--source-id requires one snapshot; use a manifest for a batch".into());
        }
        paths
            .into_iter()
            .map(|path| Input {
                path: path.into(),
                source_id: source_id.clone(),
                metadata_only,
            })
            .collect()
    };

    let dependencies = if let Some(path) = annotations {
        if inputs.len() != 1 || inputs[0].metadata_only {
            return Err("--dependencies requires a single retained input".into());
        }
        let input = read_snapshot(Path::new(&path), ANNOTATION_BYTES)
            .map_err(|reason| format!("cannot read dependency annotations: {reason}"))?;
        Some(serde_json::from_str::<DependencyParse>(&input)?)
    } else {
        None
    };

    let extractor = Extractor::new()?;
    let mut output = BufWriter::new(io::stdout().lock());
    for (index, input) in inputs.iter().enumerate() {
        process_input(
            &mut output,
            index + 1,
            input,
            body,
            &extractor,
            dependencies.as_ref(),
        )?;
        output.flush()?;
    }
    Ok(())
}

fn load_manifest(path: &Path, metadata_only: bool) -> Result<Vec<Input>, Box<dyn Error>> {
    let content = read_snapshot(path, MANIFEST_BYTES)
        .map_err(|reason| format!("cannot read snapshot manifest: {reason}"))?;
    let manifest: Manifest = serde_json::from_str(&content)?;
    if manifest.schema_version != SCHEMA_VERSION {
        return Err("unsupported snapshot manifest schema version".into());
    }
    validate_count(manifest.inputs.len())?;
    let parent = path.parent().unwrap_or_else(|| Path::new("."));
    manifest
        .inputs
        .into_iter()
        .map(|entry| {
            validate_source_id(&entry.source_id)?;
            if entry.path.as_os_str().is_empty() {
                return Err("snapshot path is blank".into());
            }
            Ok(Input {
                path: parent.join(entry.path),
                source_id: Some(entry.source_id),
                metadata_only: metadata_only || entry.metadata_only,
            })
        })
        .collect()
}

fn validate_count(count: usize) -> Result<(), Box<dyn Error>> {
    if (1..=MAX_INPUTS).contains(&count) {
        Ok(())
    } else {
        Err(format!("expected between 1 and {MAX_INPUTS} snapshots").into())
    }
}

fn validate_source_id(id: &str) -> Result<(), Box<dyn Error>> {
    if id.is_empty() || id.len() > 512 || id.trim() != id || id.chars().any(char::is_control) {
        return Err("expected a nonblank source ID of at most 512 UTF-8 bytes".into());
    }
    Ok(())
}

fn process_input(
    output: &mut impl Write,
    index: usize,
    input: &Input,
    body: bool,
    extractor: &Extractor,
    dependencies: Option<&DependencyParse>,
) -> io::Result<()> {
    let canonical = input.path.canonicalize();
    let source_id = input
        .source_id
        .as_deref()
        .or_else(|| canonical.as_ref().ok().and_then(|path| path.to_str()))
        .or_else(|| input.path.to_str());
    let format = match input.path.extension().and_then(|value| value.to_str()) {
        Some(ext) if ext.eq_ignore_ascii_case("txt") => Some(InputFormat::Text),
        Some(ext) if ext.eq_ignore_ascii_case("html") || ext.eq_ignore_ascii_case("htm") => {
            Some(if body {
                InputFormat::HtmlBody
            } else {
                InputFormat::Html
            })
        }
        _ => None,
    };
    let inspected = (|| {
        if input.metadata_only {
            return Err("metadata_only");
        }
        let format = format.ok_or("unsupported_format")?;
        let id = source_id.ok_or("invalid_source_path")?;
        let path = canonical.as_ref().map_err(|_| "unreadable_input")?;
        let snapshot = read_snapshot(path, INPUT_BYTES)?;
        format
            .inspect(id, &snapshot)
            .map_err(|_| "normalization_failed")
    })();
    let inspection = inspected.as_ref().ok();
    let screening = inspection.and_then(|value| value.page_screening.as_ref());
    let document = inspection.and_then(|value| value.document.as_ref());
    let (disposition, reason, extracted) = match (screening.map(|page| page.decision()), document) {
        (Some(PageDecision::Skipped(reason)), _) => ("skipped", Some(reason), None),
        (Some(PageDecision::Uncertain(reason)), _) => ("uncertain", Some(reason), None),
        (_, Some(document)) => {
            let extraction = match dependencies {
                Some(parse) => extractor.extract_with_dependencies(document, parse).ok(),
                None => extractor.extract(document).ok(),
            };
            match extraction {
                Some(extraction) => ("accepted", None, Some((document, extraction))),
                None => ("skipped", Some("extraction_failed"), None),
            }
        }
        _ => (
            "skipped",
            Some(inspected.as_ref().err().copied().unwrap_or("empty_text")),
            None,
        ),
    };
    write_row(
        output,
        json!({
            "record_type": "attempt", "schema_version": SCHEMA_VERSION, "attempt_index": index,
            "source_id": source_id, "format": format, "metadata_only": input.metadata_only,
            "disposition": disposition, "reason": reason,
            "document_version_id": extracted.as_ref().map(|(document, _)| document.id()),
            "page_screening": screening,
        }),
    )?;
    if let Some((document, extraction)) = extracted {
        write_row(
            output,
            json!({
                "record_type": "document", "schema_version": SCHEMA_VERSION, "attempt_index": index,
                "document": document, "metadata": inspection.and_then(|value| value.metadata.as_ref()),
                "candidate_count": extraction.candidates.len(), "truncated": extraction.truncated,
            }),
        )?;
        for candidate in extraction.candidates {
            write_row(
                output,
                json!({
                    "record_type": "candidate", "schema_version": SCHEMA_VERSION,
                    "attempt_index": index, "candidate": candidate,
                }),
            )?;
        }
    }
    Ok(())
}

fn read_snapshot(path: &Path, limit: u64) -> Result<String, &'static str> {
    if !path.metadata().map_err(|_| "unreadable_input")?.is_file() {
        return Err("not_regular_file");
    }
    let file = File::open(path).map_err(|_| "unreadable_input")?;
    let mut bytes = Vec::new();
    file.take(limit + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "unreadable_input")?;
    if bytes.len() as u64 > limit {
        return Err("input_too_large");
    }
    String::from_utf8(bytes).map_err(|_| "invalid_utf8")
}

fn write_row(output: &mut impl Write, row: serde_json::Value) -> io::Result<()> {
    serde_json::to_writer(&mut *output, &row)?;
    output.write_all(b"\n")
}
