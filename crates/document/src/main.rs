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
const WORKER: &str = concat!(
    include_str!("../adaptive.py"),
    "\n",
    include_str!("../charts.py"),
    "\n",
    include_str!("../bars.py"),
    "\n",
    include_str!("../native_rows.py"),
    "\n",
    include_str!("../table_geometry.py"),
    "\n",
    include_str!("../worker.py")
);
const USAGE: &str = "paradis reconcile DIR | paradis extract BOOK.pdf --output DIR [--mode native|paddle|hybrid|structure|adaptive] [--ocr tesseract|paddle] [--routing standard|content] [--models DIR] [--device cpu|gpu]";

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
    #[serde(default)]
    decisions: Vec<Decision>,
}

#[derive(Deserialize)]
struct Decision {
    status: String,
    provider: Option<String>,
    #[serde(default)]
    cached: bool,
    #[serde(default)]
    model_load_seconds: f64,
}

#[derive(Deserialize)]
struct Block {
    kind: String,
    bbox: [f64; 4],
    content: Value,
    method: String,
    review: bool,
    decision: Option<usize>,
    provider: Option<String>,
}

fn validate(data: &Value, index: u32, count: u32) -> Result<Page> {
    let page: Page = serde_json::from_value(data.clone())?;
    PageIndex::new(page.index, count)?;
    if page.index != index || page.seconds < 0. {
        return Err("unexpected page index or timing".into());
    }
    for b in &page.blocks {
        BoundingBox::new(b.bbox)?;
        if b.method == "specialist" {
            let decision = b
                .decision
                .and_then(|i| page.decisions.get(i))
                .ok_or("missing routing decision")?;
            if !b.review
                || b.provider.is_none()
                || b.provider != decision.provider
                || decision.status != "candidate"
            {
                return Err("invalid specialist provenance".into());
            }
        }
        if !matches!(
            b.kind.as_str(),
            "table" | "text" | "equation" | "figure" | "chart"
        ) || !matches!(
            b.method.as_str(),
            "native" | "structure" | "paddle" | "specialist"
        ) || !(b.content.is_string() || b.kind == "table" && b.content.is_array())
        {
            return Err("invalid extraction block".into());
        }
    }
    Ok(page)
}

fn process(child: &mut Child, root: &Path, source: &str, mode: &str, device: &str) -> Result<()> {
    let mut reader = BufReader::new(child.stdout.take().ok_or("no worker output")?);
    let header = receive(&mut reader)?;
    let count: u32 = serde_json::from_value(header["count"].clone())?;
    if count == 0
        || header["mode"] != mode
        || header["device"] != device
        || !header["versions"].is_object()
    {
        return Err("invalid worker configuration or empty PDF".into());
    }
    let config =
        json!({"source_sha256":source,"worker":fingerprint(WORKER.as_bytes()),"engine":header});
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
    let mut outcomes = std::collections::BTreeMap::new();
    let mut cache_hits = 0;
    let mut lazy_load_seconds = 0.;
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
        for decision in &page.decisions {
            *outcomes.entry(decision.status.clone()).or_insert(0usize) += 1;
            cache_hits += usize::from(decision.cached);
            lazy_load_seconds += decision.model_load_seconds;
        }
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
    let mut benchmark = json!({"pages":count,"page_seconds":seconds,
        "seconds_per_page":seconds/f64::from(count),"projected_500_page_seconds":seconds*500./f64::from(count),
        "worker_peak_rss_kib":peak,"load_seconds":doc["load_seconds"],"reused_pages":completed});
    if mode == "adaptive" {
        benchmark["routing"] = json!({"outcomes":outcomes,"cache_hits":cache_hits,"lazy_load_seconds":lazy_load_seconds});
    }
    save(&root.join("benchmark.json"), &benchmark)?;
    doc["complete"] = json!(true);
    save(&manifest, &doc)
}

fn reconcile(root: &Path) -> Result<()> {
    let output = Command::new("python3")
        .args(["-I", "-c", include_str!("../reconcile.py")])
        .arg(root)
        .output()?;
    if !output.status.success() {
        return Err(format!(
            "reconciliation failed {}",
            String::from_utf8_lossy(&output.stderr)
        )
        .into());
    }
    // Preserve the PDF worker's exact coordinate strings on replay.
    let temp = root.join("reconciliation.tmp");
    fs::write(&temp, output.stdout)?;
    fs::rename(temp, root.join("reconciliation.json"))?;
    Ok(())
}

fn main() -> Result<()> {
    let mut args = env::args().skip(1);
    let command = args.next();
    if command.as_deref() == Some("reconcile") {
        let root = PathBuf::from(args.next().ok_or(USAGE)?);
        if args.next().is_some() {
            return Err(USAGE.into());
        }
        let lock = fs::File::open(&root)?;
        lock.try_lock()?;
        return reconcile(&root);
    }
    if command.as_deref() != Some("extract") {
        return Err(USAGE.into());
    }
    let input = args.next().ok_or(USAGE)?;
    let mut out = None;
    let mut ocr = None;
    let mut routing = "standard".to_owned();
    let mut mode = "native".to_owned();
    let mut device = "cpu".to_owned();
    let mut models = "models".to_owned();
    while let Some(key) = args.next() {
        let value = args.next().ok_or(USAGE)?;
        match key.as_str() {
            "--output" => out = Some(PathBuf::from(value)),
            "--routing" => routing = value,
            "--ocr" => ocr = Some(value),
            "--mode" => mode = value,
            "--device" => device = value,
            "--models" => models = value,
            _ => return Err(USAGE.into()),
        }
    }
    if !matches!(
        mode.as_str(),
        "native" | "paddle" | "structure" | "hybrid" | "adaptive"
    ) || !matches!(device.as_str(), "cpu" | "gpu")
    {
        return Err(USAGE.into());
    }
    if mode == "native" && device == "gpu" {
        return Err("native extraction requires CPU".into());
    }
    if ocr.is_some() && mode != "adaptive" {
        return Err(USAGE.into());
    }
    let ocr = ocr.unwrap_or_else(|| {
        if device == "gpu" {
            "paddle"
        } else {
            "tesseract"
        }
        .to_string()
    });
    if !matches!(ocr.as_str(), "tesseract" | "paddle") || (ocr == "tesseract" && device == "gpu") {
        return Err(USAGE.into());
    }
    if routing != "standard" && !(routing == "content" && mode == "adaptive" && ocr == "paddle") {
        return Err(USAGE.into());
    }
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
    // Split on a UTF-8 boundary to stay below Linux's per-argument limit.
    let middle = WORKER.floor_char_boundary(WORKER.len() / 2);
    let (first, second) = WORKER.split_at(middle);
    let mut child = Command::new("python3")
        .args([
            "-I",
            "-c",
            "import sys; exec(sys.argv.pop(1) + sys.argv.pop(1))",
            first,
            second,
        ])
        .arg(&root)
        .args([&mode, &device, &models, &ocr, &routing])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let result = process(&mut child, &root, &source, &mode, &device).and_then(|()| {
        if mode == "adaptive" {
            reconcile(&root)?;
        }
        Ok(())
    });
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
    fn specialist_results_need_review_and_matching_provenance() {
        let mut page = json!({"index":0,"warnings":[],"seconds":0.2,"peak_rss_kib":100,
            "decisions":[{"provider":"test","status":"candidate"}],
            "blocks":[{"kind":"equation","method":"specialist","bbox":[0,0,1,1],
            "review":true,"content":"x","decision":0,"provider":"test"}]});
        assert!(validate(&page, 0, 1).is_ok());
        page["blocks"][0]["review"] = json!(false);
        assert!(validate(&page, 0, 1).is_err());
        page["blocks"][0]["review"] = json!(true);
        page["decisions"][0]["provider"] = json!("different");
        assert!(validate(&page, 0, 1).is_err());
        page["decisions"] = json!([]);
        assert!(validate(&page, 0, 1).is_err());
    }

    #[test]
    fn checks_page_order_kind_and_geometry_before_checkpoint() {
        let mut data = json!({"index":0,"warnings":[],"seconds":0.2,"peak_rss_kib":100,
            "blocks":[{"kind":"text","method":"native","bbox":[0,0,1,1],"review":false,"content":"a"}]});
        assert!(validate(&data, 0, 1).is_ok());
        assert!(validate(&data, 1, 2).is_err());
        assert!(validate(&data, 0, 0).is_err());
        data["blocks"][0]["kind"] = json!("../../file");
        assert!(validate(&data, 0, 1).is_err());
        data["blocks"][0]["kind"] = json!("text");
        data["blocks"][0]["bbox"] = json!([0, 0, 2, 1]);
        assert!(validate(&data, 0, 1).is_err());
    }
}
