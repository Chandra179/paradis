//! Operator CLI for live crawls.

use std::{
    error::Error,
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
};

#[cfg(feature = "local-nli")]
use extraction::local_nli::DebertaNli;
use paradis_server::{config::Config, crawl, db};

const USAGE: &str = "Usage: paradis-crawl --profile <profile.json> --question TEXT --output <report.json> [--nli-onnx PATH --tokenizer-json PATH]";

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let mut profile = None;
    let mut question = None;
    let mut output = None;
    let mut nli_onnx = None;
    let mut tokenizer_json = None;
    let mut args = std::env::args_os().skip(1);
    while let Some(option) = args.next() {
        match option.to_str() {
            Some("--help" | "-h") => {
                println!("{USAGE}");
                return Ok(());
            }
            Some("--profile") if profile.is_none() => {
                profile = Some(PathBuf::from(args.next().ok_or("--profile needs a path")?));
            }
            Some("--question") if question.is_none() => {
                question = Some(
                    args.next()
                        .and_then(|value| value.into_string().ok())
                        .ok_or("--question needs UTF-8 text")?,
                );
            }
            Some("--output") if output.is_none() => {
                output = Some(PathBuf::from(args.next().ok_or("--output needs a path")?));
            }
            Some("--nli-onnx") if nli_onnx.is_none() => {
                nli_onnx = Some(PathBuf::from(args.next().ok_or("--nli-onnx needs a path")?));
            }
            Some("--tokenizer-json") if tokenizer_json.is_none() => {
                tokenizer_json = Some(PathBuf::from(
                    args.next().ok_or("--tokenizer-json needs a path")?,
                ));
            }
            _ => return Err(USAGE.into()),
        }
    }
    let profile = profile.ok_or(USAGE)?;
    let question = question.ok_or(USAGE)?;
    if question.trim().is_empty() || question.len() > 2_000 {
        return Err("--question must contain 1–2,000 UTF-8 bytes".into());
    }
    let output = output.ok_or(USAGE)?;
    if profile == output {
        return Err("profile and output must use different paths".into());
    }
    if output.exists() {
        return Err("output already exists; choose a new report path".into());
    }
    #[cfg(feature = "local-nli")]
    let mut classifier = match (nli_onnx.as_deref(), tokenizer_json.as_deref()) {
        (Some(model), Some(tokenizer)) => Some(DebertaNli::from_files(model, tokenizer)?),
        (None, None) => None,
        _ => return Err("--nli-onnx and --tokenizer-json must be supplied together".into()),
    };
    #[cfg(not(feature = "local-nli"))]
    if nli_onnx.is_some() || tokenizer_json.is_some() {
        return Err("rebuild with --features local-nli to enable ONNX inference".into());
    }
    let file = fs::File::open(profile)?;
    let mut profile_json = String::new();
    file.take(128 * 1024 + 1)
        .read_to_string(&mut profile_json)?;

    let config = Config::load(Path::new("crates/server/config/config_dev.yaml"))?;
    let pool = db::connect(&config.sqlite.dsn).await?;
    db::migrate(&pool).await?;
    #[cfg(feature = "local-nli")]
    let report = crawl::run_profile(
        &pool,
        &profile_json,
        &question,
        classifier
            .as_mut()
            .map(|model| model as &mut dyn extraction::reported_value::NliClassifier),
    )
    .await?;
    #[cfg(not(feature = "local-nli"))]
    let report = crawl::run_profile(&pool, &profile_json, &question, None).await?;
    let mut bytes = serde_json::to_vec_pretty(&report)?;
    bytes.push(b'\n');
    let parent = output
        .parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)?;
    let mut file = tempfile::NamedTempFile::new_in(parent)?;
    file.write_all(&bytes)?;
    file.persist_noclobber(&output)?;
    println!("Saved {}", output.display());
    Ok(())
}
