//! Local, resumable PDF extraction experiment.
use paradis_core::{BoundingBox, PageIndex, SourceId};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    env,
    error::Error,
    fs,
    io::{BufRead, BufReader, Write},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    time::{Instant, SystemTime},
};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
const USAGE: &str = "paradis extract BOOK.pdf --output DIR [--engine docling-lite|docling|pp-structure|paddleocr-vl|mineru|surya] [--device cpu]";
const ENGINES: &[&str] = &[
    "docling-lite",
    "docling",
    "pp-structure",
    "paddleocr-vl",
    "mineru",
    "surya",
];

fn fingerprint(bytes: &[u8]) -> String {
    SourceId::from_bytes(bytes)
        .as_bytes()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn save(path: &Path, data: &Value) -> Result<()> {
    let temp = path.with_extension("tmp");
    fs::write(&temp, serde_json::to_vec_pretty(data)?)?;
    fs::rename(temp, path)?;
    Ok(())
}

fn receive(reader: &mut impl BufRead) -> Result<Value> {
    let mut line = String::new();
    if reader.read_line(&mut line)? == 0 {
        return Err("worker stopped before completing extraction".into());
    }
    let value: Value =
        serde_json::from_str(&line).map_err(|_| "invalid JSON from extraction worker")?;
    if let Some(error) = value.get("error") {
        return Err(format!("extraction failed: {error}").into());
    }
    Ok(value)
}

#[derive(Deserialize)]
struct Page {
    index: u32,
    blocks: Vec<Block>,
    warnings: Vec<String>,
    seconds: f64,
    peak_rss_kib: u64,
}

#[derive(Deserialize)]
struct Block {
    kind: String,
    bbox: [f64; 4],
    content: Value,
    method: String,
    review: bool,
}

fn validate(data: &Value, index: u32, count: u32) -> Result<Page> {
    let page: Page = serde_json::from_value(data.clone())?;
    PageIndex::new(page.index, count)?;
    if page.index != index || page.seconds < 0. {
        return Err("unexpected page index or timing".into());
    }
    for b in &page.blocks {
        BoundingBox::new(b.bbox)?;
        if !b.review || b.method != "structure" {
            return Err("expected review-only engine result".into());
        }
        if !matches!(
            b.kind.as_str(),
            "table" | "text" | "equation" | "figure" | "chart"
        ) || !(b.content.is_string() || b.kind == "table" && b.content.is_array())
        {
            return Err("invalid extraction block".into());
        }
    }
    Ok(page)
}

fn process(child: &mut Child, root: &Path, source: &str, mode: &str, image: &str) -> Result<()> {
    let mut reader = BufReader::new(child.stdout.take().ok_or("no worker output")?);
    let header = receive(&mut reader)?;
    let count: u32 = serde_json::from_value(header["count"].clone())?;
    if count == 0
        || header["mode"] != mode
        || header["device"] != "cpu"
        || !header["versions"].is_object()
    {
        return Err("invalid worker configuration or empty PDF".into());
    }
    let config = json!({"source_sha256":source,"worker":image,"engine":header});
    let manifest = root.join("document.json");
    let mut doc = if manifest.exists() {
        let old: Value = serde_json::from_slice(&fs::read(&manifest)?)?;
        if old["config"] != config {
            return Err("configuration changed, use a new output directory".into());
        }
        old
    } else {
        let version = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)?
            .as_micros() as u64;
        json!({"config":config,"extraction_version":version,"original":"source.pdf","pages":[],"complete":false})
    };
    let completed = doc["pages"].as_array().ok_or("invalid checkpoint")?.len();
    if completed > count as usize {
        return Err("invalid checkpoint length".into());
    }
    let mut warnings = Vec::new();
    let mut seconds = 0.;
    let mut peak = 0;
    let mut review = 0;
    // Revalidate the saved prefix before asking the worker to skip it.
    for index in 0..=count {
        if index as usize == completed {
            save(&manifest, &doc)?;
            writeln!(child.stdin.take().ok_or("no worker input")?, "{completed}")?;
            let timing = receive(&mut reader)?;
            if completed < count as usize {
                doc["load_seconds"] = json!(
                    timing["load_seconds"]
                        .as_f64()
                        .ok_or("missing model timing")?
                );
            }
        }
        if index == count {
            break;
        }
        let path = format!("pages/{index:05}.json");
        let fresh = index as usize >= completed;
        let mut data = if fresh {
            receive(&mut reader)?
        } else {
            let bytes = fs::read(root.join(&path))?;
            if doc["pages"][index as usize]["sha256"] != fingerprint(&bytes) {
                return Err("checkpoint page changed".into());
            }
            serde_json::from_slice(&bytes)?
        };
        let page = validate(&data, index, count)?;
        seconds += page.seconds;
        peak = peak.max(page.peak_rss_kib);
        review += page.blocks.iter().filter(|b| b.review).count();
        if !page.warnings.is_empty() {
            warnings.push(json!({"index":index,"warnings":page.warnings}));
        }
        data["source_sha256"] = json!(source);
        data["extraction_version"] = doc["extraction_version"].clone();
        let mut artifacts = Vec::new();
        for (i, block) in page.blocks.iter().enumerate() {
            let dir = match block.kind.as_str() {
                "table" => "tables",
                "equation" => "equations",
                "figure" | "chart" => "figures",
                _ => continue,
            };
            let file = format!("{dir}/{index:05}-{i}.json");
            save(
                &root.join(&file),
                &json!({"page":path,"index":index,"block":data["blocks"][i],
                "source_sha256":source,"extraction_version":doc["extraction_version"]}),
            )?;
            artifacts.push(file);
        }
        if fresh {
            save(&root.join(&path), &data)?;
            let hash = fingerprint(&fs::read(root.join(&path))?);
            doc["pages"]
                .as_array_mut()
                .ok_or("invalid manifest")?
                .push(json!({"path":path,"sha256":hash,"artifacts":artifacts}));
            save(&manifest, &doc)?;
            eprintln!("Page {}/{}", index + 1, count);
        }
    }
    if !reader.fill_buf()?.is_empty() {
        return Err("unexpected trailing worker output".into());
    }
    if !child.wait()?.success() {
        return Err("extraction worker failed".into());
    }
    save(
        &root.join("diagnostics.json"),
        &json!({"warnings":warnings,"review_blocks":review}),
    )?;
    let benchmark = json!({"pages":count,"page_seconds":seconds,
        "seconds_per_page":seconds/f64::from(count),"projected_500_page_seconds":seconds*500./f64::from(count),
        "worker_peak_rss_kib":peak,"load_seconds":doc["load_seconds"],"reused_pages":completed});
    save(&root.join("benchmark.json"), &benchmark)?;
    doc["complete"] = json!(true);
    save(&manifest, &doc)
}

fn main() -> Result<()> {
    let mut args = env::args().skip(1);
    let command = args.next();
    if command.as_deref() != Some("extract") {
        return Err(USAGE.into());
    }
    let input = args.next().ok_or(USAGE)?;
    let mut out = None;
    let mut mode = "docling-lite".to_string();
    while let Some(key) = args.next() {
        let value = args.next().ok_or(USAGE)?;
        match key.as_str() {
            "--output" => out = Some(PathBuf::from(value)),
            "--engine" => mode = value,
            "--device" if value == "cpu" => (),
            "--device" => return Err("Only CPU images are available".into()),
            _ => return Err(USAGE.into()),
        }
    }
    if !ENGINES.contains(&mode.as_str()) {
        return Err(USAGE.into());
    }
    let runtime = env::var("PARADIS_RUNTIME").unwrap_or_else(|_| "docker".into());
    if !matches!(runtime.as_str(), "docker" | "podman") {
        return Err("expected docker or podman".into());
    }
    let tag = format!("paradis-{mode}:local");
    let info = Command::new(&runtime)
        .args(["image", "inspect", "--format", "{{.Id}}", &tag])
        .output()?;
    if !info.status.success() {
        return Err(format!("Missing image {tag}. See docs/document-engines.md").into());
    }
    let image = String::from_utf8(info.stdout)?;
    let image = image.trim();
    let root = out.ok_or(USAGE)?;
    let bytes = fs::read(input)?;
    let source = fingerprint(&bytes);
    fs::create_dir_all(&root)?;
    let lock = fs::File::open(&root)?;
    lock.try_lock()?;
    let original = root.join("source.pdf");
    if original.exists() {
        if fs::read(&original)? != bytes {
            return Err("different PDF, use a new output directory".into());
        }
    } else {
        if fs::read_dir(&root)?.next().is_some() {
            return Err("output directory must be empty".into());
        }
        fs::write(root.join("source.tmp"), &bytes)?;
        fs::rename(root.join("source.tmp"), original)?;
    }
    drop(bytes);
    for dir in ["pages", "tables", "figures", "equations"] {
        fs::create_dir_all(root.join(dir))?;
    }
    let start = Instant::now();
    let pdf = root.join("source.pdf").canonicalize()?;
    let path = pdf.to_str().ok_or("expected UTF-8 path")?;
    if path.contains([',', '"']) {
        return Err("unsupported mount path".into());
    }
    use std::os::unix::fs::MetadataExt;
    let metadata = pdf.metadata()?;
    let user = format!("{}:{}", metadata.uid(), metadata.gid());
    let mut child = Command::new(runtime)
        .args([
            "run",
            "--rm",
            "-i",
            "--pull=never",
            "--network=none",
            "--cap-drop=ALL",
            "--user",
            &user,
            "-e",
            "HOME=/tmp",
            "--security-opt=no-new-privileges",
            "--mount",
            &format!("type=bind,src={path},dst=/source.pdf,readonly"),
            image,
            &mode,
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let result = process(&mut child, &root, &source, &mode, image);
    if let Err(error) = &result {
        let _ = child.kill();
        let _ = child.wait();
        save(
            &root.join("failure.json"),
            &json!({"error":error.to_string()}),
        )?;
    } else {
        if root.join("failure.json").exists() {
            fs::remove_file(root.join("failure.json"))?;
        }
        eprintln!("Completed in {:.2}s", start.elapsed().as_secs_f64());
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_malformed_streams_and_errors() {
        for data in ["", "oops", "{\"error\":\"missing model\"}"] {
            assert!(receive(&mut data.as_bytes()).is_err());
        }
    }

    #[test]
    fn checks_page_order_kind_and_geometry_before_checkpoint() {
        let mut data = json!({"index":0,"warnings":[],"seconds":0.2,"peak_rss_kib":100,
            "blocks":[{"kind":"text","method":"structure","bbox":[0,0,1,1],"review":true,"content":"a"}]});
        assert!(validate(&data, 0, 1).is_ok());
        data["blocks"][0]["review"] = json!(false);
        assert!(validate(&data, 0, 1).is_err());
        data["blocks"][0]["review"] = json!(true);
        assert!(validate(&data, 1, 2).is_err());
        assert!(validate(&data, 0, 0).is_err());
        data["blocks"][0]["kind"] = json!("../../file");
        assert!(validate(&data, 0, 1).is_err());
        data["blocks"][0]["kind"] = json!("text");
        data["blocks"][0]["bbox"] = json!([0, 0, 2, 1]);
        assert!(validate(&data, 0, 1).is_err());
    }
}
