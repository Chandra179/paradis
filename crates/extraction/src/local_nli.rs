//! Optional local DeBERTa NLI inference using Hugging Face tokenizers and Sonos tract.

use std::{path::Path, sync::Arc};

use tokenizers::{Tokenizer, TruncationDirection, TruncationParams, TruncationStrategy};
use tract_onnx::prelude::{
    Framework, InferenceModelExt, IntoRunnable, Tensor, TypedRunnableModel, tvec,
};

use crate::reported_value::{NliClassifier, NliScores};

/// Local NLI comparator backed by an operator-provided ONNX model and tokenizer.
///
/// Model weights are deliberately external to the repository. Use the official
/// `cross-encoder/nli-deberta-v3-base` ONNX export and its matching `tokenizer.json`.
#[derive(Debug)]
pub struct DebertaNli {
    tokenizer: Tokenizer,
    model: Arc<TypedRunnableModel>,
    input_names: Vec<String>,
}

impl DebertaNli {
    /// Loads the model and Hugging Face tokenizer from local files.
    ///
    /// # Errors
    ///
    /// Returns a model-loading or tokenizer error if the paths are invalid or the
    /// ONNX graph cannot be compiled by tract.
    pub fn from_files(model_path: &Path, tokenizer_path: &Path) -> Result<Self, String> {
        let mut tokenizer = Tokenizer::from_file(tokenizer_path)
            .map_err(|error| format!("cannot load tokenizer: {error}"))?;
        tokenizer
            .with_truncation(Some(TruncationParams {
                max_length: 512,
                strategy: TruncationStrategy::LongestFirst,
                stride: 0,
                direction: TruncationDirection::Right,
            }))
            .map_err(|error| format!("cannot configure tokenizer: {error}"))?;
        let model = tract_onnx::onnx()
            .model_for_path(model_path)
            .map_err(|error| format!("cannot load ONNX model: {error}"))?;
        let input_names = model
            .input_outlets()
            .map_err(|error| format!("cannot inspect ONNX inputs: {error}"))?
            .iter()
            .map(|outlet| model.node(outlet.node).name.clone())
            .collect::<Vec<_>>();
        if input_names.is_empty() {
            return Err("ONNX model has no inputs".to_owned());
        }
        let model = model
            .into_optimized()
            .map_err(|error| format!("cannot optimize ONNX model: {error}"))?
            .into_runnable()
            .map_err(|error| format!("cannot prepare ONNX model: {error}"))?;
        Ok(Self {
            tokenizer,
            model,
            input_names,
        })
    }
}

impl NliClassifier for DebertaNli {
    fn model_id(&self) -> &str {
        "cross-encoder/nli-deberta-v3-base"
    }

    fn score(&mut self, premise: &str, hypothesis: &str) -> Result<NliScores, String> {
        let encoding = self
            .tokenizer
            .encode((premise, hypothesis), true)
            .map_err(|error| format!("cannot tokenize NLI pair: {error}"))?;
        let input_ids = encoding
            .get_ids()
            .iter()
            .map(|id| i64::from(*id))
            .collect::<Vec<_>>();
        let attention_mask = encoding
            .get_attention_mask()
            .iter()
            .map(|value| i64::from(*value))
            .collect::<Vec<_>>();
        let token_type_ids = encoding
            .get_type_ids()
            .iter()
            .map(|value| i64::from(*value))
            .collect::<Vec<_>>();
        let mut inputs = tvec![];
        for name in &self.input_names {
            let values = match name.as_str() {
                "input_ids" => &input_ids,
                "attention_mask" => &attention_mask,
                "token_type_ids" => &token_type_ids,
                _ => return Err(format!("unsupported ONNX input {name:?}")),
            };
            let tensor = Tensor::from_shape(&[1, values.len()], values.as_slice())
                .map_err(|error| format!("cannot shape ONNX input {name:?}: {error}"))?;
            inputs.push(tensor.into());
        }
        let outputs = self
            .model
            .run(inputs)
            .map_err(|error| format!("ONNX inference failed: {error}"))?;
        let logits = outputs
            .first()
            .ok_or_else(|| "ONNX model produced no output".to_owned())?
            .to_plain_array_view::<f32>()
            .map_err(|error| format!("ONNX output is not float32: {error}"))?
            .iter()
            .copied()
            .collect::<Vec<_>>();
        if logits.len() != 3 || logits.iter().any(|value| !value.is_finite()) {
            return Err("DeBERTa NLI model must return three finite logits".to_owned());
        }
        let max = logits.iter().copied().fold(f32::NEG_INFINITY, f32::max);
        let probabilities = logits
            .iter()
            .map(|value| (value - max).exp())
            .collect::<Vec<_>>();
        let total = probabilities.iter().sum::<f32>();
        if !total.is_finite() || total == 0.0 {
            return Err("DeBERTa NLI softmax was not finite".to_owned());
        }
        // Model config maps class 0 to contradiction, 1 to entailment, 2 to neutral.
        Ok(NliScores {
            contradiction: f64::from(probabilities[0] / total),
            entailment: f64::from(probabilities[1] / total),
            neutral: f64::from(probabilities[2] / total),
        })
    }
}
