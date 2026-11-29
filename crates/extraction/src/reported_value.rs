//! Question-focused reported-value analysis over retained, normalized documents.

use std::collections::{BTreeMap, HashMap, HashSet};

use serde::{Deserialize, Serialize};

use crate::{CandidateValue, DocumentVersion, Extractor, QUANTITY_COMPARISON_VERSION};

const ANALYSIS_VERSION: &str = "reported-value-v1";
const BM25_K1: f64 = 1.2;
const BM25_B: f64 = 0.75;

/// A retained document provided to question-focused analysis.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ReportedDocument {
    /// Stable identifier for the source, such as a registry source ID.
    pub source_id: String,
    /// Stable identifier for the normalized document version.
    pub document_version_id: String,
    /// Source URL, when known.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub source_url: Option<String>,
    /// Exact normalized UTF-8 text used for candidate extraction and evidence offsets.
    pub normalized_text: String,
    /// Operator supplied source attestation that establishes a reporting lineage.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub attestation_id: Option<String>,
    /// Snapshot ID from which this source explicitly derives, when known.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub copied_from: Option<String>,
    /// Snapshot ID this document explicitly corrects or supersedes, when known.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub supersedes: Option<String>,
    /// Stable input snapshot ID used by `copied_from` and `supersedes` references.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub snapshot_id: Option<String>,
    /// Source IDs resolved from explicit citation metadata, when available.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub cited_source_ids: Vec<String>,
}

/// A half-open byte range for a labeled section in normalized document text.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DocumentSection {
    /// Heading text without Markdown heading markers.
    pub heading: Option<String>,
    /// Classification used to screen answer evidence.
    pub kind: SectionKind,
    /// Start byte in the exact normalized document.
    pub start_byte: usize,
    /// End byte in the exact normalized document.
    pub end_byte: usize,
}

/// A coarse section label that retains provenance while filtering answer evidence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SectionKind {
    /// Main article or body section.
    Body,
    /// Bibliography, references, works cited, or source list.
    References,
}

/// Evidence from one quantity mention and its local statement context.
#[derive(Debug, Clone, Serialize)]
pub struct ReportedEvidence {
    /// Source identifier.
    pub source_id: String,
    /// Stable document-version identifier supplied by acquisition.
    pub document_version_id: String,
    /// URL, when known.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub source_url: Option<String>,
    /// Exact quantity string from normalized document text.
    pub quote: String,
    /// Exact byte span of `quote` in normalized document text.
    pub start_byte: usize,
    /// Exclusive byte end of `quote` in normalized document text.
    pub end_byte: usize,
    /// Exact surrounding sentence used as answer evidence.
    pub context: String,
    /// Exact byte span of `context` in normalized document text.
    pub context_start_byte: usize,
    /// Exclusive byte end of `context` in normalized document text.
    pub context_end_byte: usize,
    /// Non-stopword terms shared by the question and this context.
    pub matched_question_terms: Vec<String>,
    /// Heading / section label for this evidence.
    pub section: Option<String>,
    /// BM25 question-to-context relevance score; this score is not a support probability.
    pub relevance_bm25: f64,
    /// Deterministic evidence assessment. No truth claim is implied.
    pub support_status: EvidenceStatus,
    /// Attribution phrase detected in the statement, when present.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub attribution: Option<String>,
    /// Reason for the deterministic assessment.
    pub assessment_reason: String,
    /// Raw local NLI probabilities, when a model was explicitly loaded.
    pub nli_scores: Option<NliScores>,
    /// Highest raw NLI class before calibration; it does not change support status.
    pub nli_prediction: Option<NliLabel>,
    /// Calibrated confidence is absent until thresholds are validated on held-out data.
    pub confidence: Option<f64>,
    /// Source-lineage identifier established from positive input provenance, when known.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lineage_id: Option<String>,
    /// How the lineage was established.
    pub lineage_method: LineageMethod,
    /// Whether this source report was superseded by a later observation.
    pub historical: bool,
}

/// Three-class NLI softmax scores in the model's label order.
#[derive(Debug, Clone, Copy, Serialize)]
pub struct NliScores {
    /// Probability for contradiction (raw model score, not calibrated).
    pub contradiction: f64,
    /// Probability for entailment (raw model score, not calibrated).
    pub entailment: f64,
    /// Probability for neutral (raw model score, not calibrated).
    pub neutral: f64,
}

impl NliScores {
    /// Returns the raw maximum-probability class. This prediction is not calibrated.
    pub fn predicted_label(self) -> NliLabel {
        if self.contradiction >= self.entailment && self.contradiction >= self.neutral {
            NliLabel::Contradiction
        } else if self.entailment >= self.neutral {
            NliLabel::Entailment
        } else {
            NliLabel::Neutral
        }
    }
}

/// Three-way NLI label predicted from raw model scores.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum NliLabel {
    /// The premise conflicts with the hypothesis.
    Contradiction,
    /// The premise supports the hypothesis.
    Entailment,
    /// The premise neither supports nor conflicts with the hypothesis.
    Neutral,
}

/// Pluggable local evidence comparator.
pub trait NliClassifier {
    /// Stable model identifier included in the answer report.
    fn model_id(&self) -> &str {
        "custom_local_nli"
    }

    /// Scores whether a premise entails, contradicts, or is neutral toward a hypothesis.
    fn score(&mut self, premise: &str, hypothesis: &str) -> Result<NliScores, String>;
}

/// Deterministic assessment of how a passage relates to the requested reported value.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum EvidenceStatus {
    /// A relevant, assertive statement directly reports the value.
    DirectReport,
    /// The passage explicitly negates the value or the target claim.
    ContradictedByText,
    /// A quantity is present but subject or surrounding context is insufficient.
    InsufficientContext,
    /// The quantity is in a references section and is retained only as provenance.
    ReferenceOnly,
}

/// Provenance evidence for a source-lineage assignment.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum LineageMethod {
    /// An operator supplied attestation identifier.
    OperatorAttestation,
    /// An operator supplied copy/supersedes relationship or the same stable source ID.
    OperatorSourceRelationship,
    /// Exact or near-duplicate retained text links two observations as dependent.
    ContentSimilarity,
    /// No positive lineage signal was available.
    Unknown,
}

/// Relation between two sources for the purpose of independent-support counting.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum SourceRelationStatus {
    /// Positive provenance shows the sources are separate reporting lineages.
    Independent,
    /// Positive provenance or copied content shows a shared reporting lineage.
    Dependent,
    /// The available evidence cannot establish independence or dependence.
    Unknown,
}

/// A source relation used when reporting independent support.
#[derive(Debug, Clone, Serialize)]
pub struct SourceRelation {
    /// First source identifier.
    pub left_source_id: String,
    /// Second source identifier.
    pub right_source_id: String,
    /// Relationship decision.
    pub status: SourceRelationStatus,
    /// Reported value for which the relation was assessed.
    pub reported_value: CandidateValue,
    /// Positive evidence used for the decision.
    pub evidence: String,
}

/// One normalized value and all distinct reports of that value.
#[derive(Debug, Clone, Serialize)]
pub struct ReportedValueGroup {
    /// Unit-normalized comparison value. Literal values remain in each evidence record.
    pub normalized_value: CandidateValue,
    /// Literal values as extracted from their source text.
    pub literal_values: Vec<CandidateValue>,
    /// Nonhistorical source passages that report this value.
    pub evidence: Vec<ReportedEvidence>,
    /// Distinct, positively identified lineages supporting the value.
    pub independent_lineage_ids: Vec<String>,
    /// Independent groups after merging known copies and same-lineage observations.
    pub independent_support_groups: Vec<Vec<String>>,
    /// Evidence count with an unresolved source lineage.
    pub unknown_lineage_evidence_count: usize,
    /// Number of positively identified independent reporting lineages.
    pub independent_support_count: usize,
    /// Conflicts with another current value for the same question are preserved.
    pub conflicts_with: Vec<CandidateValue>,
}

/// Full machine-readable answer report for a question.
#[derive(Debug, Clone, Serialize)]
pub struct ReportedValueReport {
    /// Version of the deterministic analysis contract.
    pub analysis_version: &'static str,
    /// Question supplied by the operator.
    pub question: String,
    /// Normalized lexical target terms used by deterministic subject matching.
    /// These are question terms, not resolved entity identifiers.
    pub target_terms: Vec<String>,
    /// Candidate extraction and relevance methods used.
    pub methods: AnalysisMethods,
    /// Labeled sections retained as document provenance.
    pub sections: Vec<SectionRecord>,
    /// Values currently reported in eligible body sections.
    pub values: Vec<ReportedValueGroup>,
    /// Superseded reports retained for historical context.
    pub historical: Vec<ReportedEvidence>,
    /// Candidate quantities withheld from answer groups, with a specific reason.
    pub excluded_evidence: Vec<ReportedEvidence>,
    /// Extractor candidates in references sections, retained as provenance only.
    pub reference_candidates: Vec<ReferenceCandidate>,
    /// Relations between sources represented among emitted reports.
    pub source_relations: Vec<SourceRelation>,
    /// Number of quantity mentions found in references sections.
    pub reference_quantity_count: usize,
    /// All baseline candidates inside references sections, including dates and relations.
    pub reference_candidate_count: usize,
    /// Overall outcome when there are no relevant direct reports.
    pub answer_status: AnswerStatus,
}

/// The methods actually used, with no implied NLI or truth validation.
#[derive(Debug, Clone, Serialize)]
pub struct AnalysisMethods {
    /// Quantity extraction implementation.
    pub quantity_extractor: &'static str,
    /// Passage ranking implementation.
    pub passage_ranking: &'static str,
    /// Assessment implementation.
    pub support_assessment: &'static str,
    /// Current comparator runtime status.
    pub nli_classifier: &'static str,
    /// Model identifier when raw NLI scores were emitted.
    pub nli_model_id: Option<String>,
    /// Shared unit conversion version.
    pub quantity_comparison_version: &'static str,
    /// Why calibrated support thresholds are not emitted.
    pub calibration_status: &'static str,
}

/// Whether the question received direct answer evidence.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum AnswerStatus {
    /// At least one relevant direct report was found.
    Answered,
    /// Candidates existed but did not provide sufficient relevant context.
    InsufficientEvidence,
    /// No eligible quantity candidate was found.
    NoReportedValueFound,
}

/// One retained section locator for a source document.
#[derive(Debug, Clone, Serialize)]
pub struct SectionRecord {
    /// Source identifier.
    pub source_id: String,
    /// Document-version identifier.
    pub document_version_id: String,
    /// Section heading and byte range.
    pub section: DocumentSection,
}

/// An exact candidate locator retained from a references section.
#[derive(Debug, Clone, Serialize)]
pub struct ReferenceCandidate {
    /// Source identifier.
    pub source_id: String,
    /// Document-version identifier.
    pub document_version_id: String,
    /// Extractor interpretation retained for provenance.
    pub value: CandidateValue,
    /// Exact candidate quote.
    pub quote: String,
    /// Starting UTF-8 byte offset in the normalized document.
    pub start_byte: usize,
    /// Exclusive ending UTF-8 byte offset.
    pub end_byte: usize,
    /// Reference heading covering the candidate.
    pub section: Option<String>,
}

#[derive(Debug)]
struct PendingEvidence {
    value: CandidateValue,
    evidence: ReportedEvidence,
    tokens: Vec<String>,
    section_kind: Option<SectionKind>,
}

/// Converts retained documents in a saved crawl report into reusable analysis inputs.
///
/// Raw response bodies are not inspected; only normalized text already retained by
/// the acquisition report is passed to the analyzer.
pub fn documents_from_crawl_report(
    report: &serde_json::Value,
) -> Result<Vec<ReportedDocument>, String> {
    let acquisition = report.get("acquisition_report").unwrap_or(report);
    let pages = acquisition
        .get("pages")
        .and_then(serde_json::Value::as_array)
        .ok_or_else(|| "crawl report must contain a pages array".to_owned())?;
    let mut documents = Vec::new();
    for page in pages {
        let Some(document) = page
            .get("extraction")
            .and_then(|value| value.get("document"))
        else {
            continue;
        };
        let get_text = |object: &serde_json::Value, field: &str| {
            object
                .get(field)
                .and_then(serde_json::Value::as_str)
                .map(str::to_owned)
        };
        let Some(source_id) = get_text(page, "source_id") else {
            return Err("retained crawl page is missing source_id".to_owned());
        };
        let Some(document_version_id) = get_text(document, "id") else {
            return Err("retained crawl document is missing id".to_owned());
        };
        let Some(normalized_text) = get_text(document, "normalized_text") else {
            return Err("retained crawl document is missing normalized_text".to_owned());
        };
        documents.push(ReportedDocument {
            source_id,
            document_version_id,
            source_url: get_text(page, "url"),
            normalized_text,
            attestation_id: None,
            copied_from: None,
            supersedes: None,
            snapshot_id: None,
            cited_source_ids: Vec::new(),
        });
    }
    Ok(documents)
}

/// Runs deterministic reported-value analysis over already-retained documents.
///
/// Reference sections remain visible in `sections` and their quantities are counted,
/// but they cannot contribute answer evidence. BM25 ranks passages; it never
/// determines entailment or source independence. In the absence of a calibrated
/// local NLI model, the report explicitly identifies the deterministic rules used.
///
/// # Errors
///
/// Returns an error if a built-in extractor cannot be initialized or evidence cannot
/// be anchored against the supplied normalized text.
pub fn analyze_reported_values(
    question: &str,
    documents: &[ReportedDocument],
) -> Result<ReportedValueReport, String> {
    analyze_reported_values_with_nli(question, documents, None)
}

/// Runs analysis and optionally attaches raw scores from a local NLI comparator.
///
/// The comparator's uncalibrated scores are diagnostic only. They do not change
/// the deterministic support status or independent-support count.
pub fn analyze_reported_values_with_nli(
    question: &str,
    documents: &[ReportedDocument],
    mut classifier: Option<&mut dyn NliClassifier>,
) -> Result<ReportedValueReport, String> {
    if question.trim().is_empty() || question.len() > 2_000 {
        return Err("question must contain 1–2,000 UTF-8 bytes".to_owned());
    }
    let extractor = Extractor::new().map_err(|error| error.to_string())?;
    let question_terms = query_terms(question);
    let mut pending = Vec::new();
    let mut excluded_evidence = Vec::new();
    let mut reference_candidates = Vec::new();
    let mut sections_out = Vec::new();
    let mut reference_quantity_count = 0;
    let mut snapshot_lineages = HashMap::<String, (String, LineageMethod)>::new();

    for document in documents {
        if let Some(snapshot_id) = &document.snapshot_id {
            let lineage = if let Some(attestation) = &document.attestation_id {
                Some((
                    format!("attestation:{attestation}"),
                    LineageMethod::OperatorAttestation,
                ))
            } else if let Some(parent) = document
                .copied_from
                .as_ref()
                .and_then(|id| snapshot_lineages.get(id))
            {
                Some((parent.0.clone(), LineageMethod::OperatorSourceRelationship))
            } else {
                None
            };
            if let Some(lineage) = lineage {
                snapshot_lineages.insert(snapshot_id.clone(), lineage);
            }
        }
    }

    for document in documents {
        if document.source_id.trim().is_empty() || document.document_version_id.trim().is_empty() {
            return Err("source and document version identifiers must not be blank".to_owned());
        }
        let doc = DocumentVersion::from_normalized(
            &document.source_id,
            document.normalized_text.as_bytes(),
            "reported-value-input-v1",
            document.normalized_text.clone(),
        )
        .map_err(|error| error.to_string())?;
        let extraction = extractor.extract(&doc).map_err(|error| error.to_string())?;
        let sections = label_sections(&document.normalized_text);
        for section in &sections {
            sections_out.push(SectionRecord {
                source_id: document.source_id.clone(),
                document_version_id: document.document_version_id.clone(),
                section: section.clone(),
            });
        }
        for candidate in extraction.candidates {
            let start = candidate.evidence.start_byte();
            let end = candidate.evidence.end_byte();
            let section = section_for(&sections, start);
            if section.is_some_and(|section| section.kind == SectionKind::References) {
                reference_candidates.push(ReferenceCandidate {
                    source_id: document.source_id.clone(),
                    document_version_id: document.document_version_id.clone(),
                    value: candidate.value.clone(),
                    quote: candidate.evidence.quote().to_owned(),
                    start_byte: start,
                    end_byte: end,
                    section: section.and_then(|section| section.heading.clone()),
                });
            }
            if !matches!(
                candidate.value,
                CandidateValue::Quantity { .. } | CandidateValue::QuantityRange { .. }
            ) {
                continue;
            }
            let context_range = sentence_range(&document.normalized_text, start, end);
            let Some(context) = document.normalized_text.get(context_range.clone()) else {
                return Err("quantity context split a UTF-8 code point".to_owned());
            };
            if section.is_some_and(|section| section.kind == SectionKind::References) {
                reference_quantity_count += 1;
            }
            let (lineage_id, lineage_method) = lineage_for(document, documents, &snapshot_lineages);
            let attribution = detect_attribution(context);
            let context_terms = tokenize(context).into_iter().collect::<HashSet<_>>();
            let mut matched_question_terms = question_terms
                .intersection(&context_terms)
                .cloned()
                .collect::<Vec<_>>();
            matched_question_terms.sort();
            let nli_scores =
                if section.is_some_and(|section| section.kind == SectionKind::References) {
                    None
                } else if let Some(classifier) = classifier.as_deref_mut() {
                    let hypothesis = nli_hypothesis(question, &candidate.value);
                    Some(classifier.score(context, &hypothesis)?)
                } else {
                    None
                };
            pending.push(PendingEvidence {
                value: candidate.value,
                evidence: ReportedEvidence {
                    source_id: document.source_id.clone(),
                    document_version_id: document.document_version_id.clone(),
                    source_url: document.source_url.clone(),
                    quote: candidate.evidence.quote().to_owned(),
                    start_byte: start,
                    end_byte: end,
                    context: context.to_owned(),
                    context_start_byte: context_range.start,
                    context_end_byte: context_range.end,
                    matched_question_terms,
                    section: section.and_then(|section| section.heading.clone()),
                    relevance_bm25: 0.0,
                    support_status: EvidenceStatus::InsufficientContext,
                    attribution,
                    assessment_reason: String::new(),
                    nli_scores,
                    nli_prediction: nli_scores.map(NliScores::predicted_label),
                    confidence: None,
                    lineage_id,
                    lineage_method,
                    historical: false,
                },
                tokens: tokenize(context),
                section_kind: section.map(|section| section.kind),
            });
        }
    }

    let corpus_terms = pending
        .iter()
        .map(|item| item.tokens.clone())
        .collect::<Vec<_>>();
    let relevance_scores = bm25_scores(&question_terms, &corpus_terms);
    let mut evidence = pending
        .into_iter()
        .zip(relevance_scores)
        .map(|(mut pending, relevance)| {
            let (support_status, assessment_reason) = assess_evidence(
                &question_terms,
                &pending.evidence.context,
                pending.section_kind,
                relevance,
                pending.evidence.start_byte - pending.evidence.context_start_byte,
                pending.evidence.quote.len(),
            );
            pending.evidence.relevance_bm25 = relevance;
            pending.evidence.support_status = support_status;
            pending.evidence.assessment_reason = assessment_reason;
            (pending.value, pending.evidence)
        })
        .collect::<Vec<_>>();

    let superseded = superseded_snapshot_ids(documents);
    for (_, item) in &mut evidence {
        if documents.iter().any(|document| {
            document.document_version_id == item.document_version_id
                && document
                    .snapshot_id
                    .as_ref()
                    .is_some_and(|id| superseded.contains(id))
        }) {
            item.historical = true;
        }
    }

    let source_relations = build_source_relations(&evidence, documents);
    let mut grouped = BTreeMap::<String, ReportedValueGroup>::new();
    let mut historical = Vec::new();
    for (value, item) in evidence {
        if item.historical {
            historical.push(item);
            continue;
        }
        if item.support_status != EvidenceStatus::DirectReport {
            excluded_evidence.push(item);
            continue;
        }
        let normalized = value.comparison_value().into_owned();
        let key = serde_json::to_string(&normalized).map_err(|error| error.to_string())?;
        let group = grouped.entry(key).or_insert_with(|| ReportedValueGroup {
            normalized_value: normalized,
            literal_values: Vec::new(),
            evidence: Vec::new(),
            independent_lineage_ids: Vec::new(),
            independent_support_groups: Vec::new(),
            unknown_lineage_evidence_count: 0,
            independent_support_count: 0,
            conflicts_with: Vec::new(),
        });
        if !group.literal_values.contains(&value) {
            group.literal_values.push(value);
        }
        if let Some(lineage) = item
            .lineage_id
            .as_ref()
            .filter(|lineage| lineage.starts_with("attestation:"))
        {
            if !group.independent_lineage_ids.contains(lineage) {
                group.independent_lineage_ids.push(lineage.clone());
            }
        } else {
            group.unknown_lineage_evidence_count += 1;
        }
        group.evidence.push(item);
    }

    let mut values = grouped.into_values().collect::<Vec<_>>();
    for index in 0..values.len() {
        values[index].independent_lineage_ids.sort();
        values[index].independent_support_groups =
            support_lineage_groups(&values[index], &source_relations);
        values[index].independent_support_count = values[index].independent_support_groups.len();
        let conflicts = values
            .iter()
            .enumerate()
            .filter(|(other, _)| *other != index)
            .map(|(_, group)| group.normalized_value.clone())
            .collect();
        values[index].conflicts_with = conflicts;
        values[index]
            .evidence
            .sort_by_key(|item| (item.source_id.clone(), item.start_byte));
    }
    historical.sort_by_key(|item| (item.source_id.clone(), item.start_byte));
    let answer_status = if !values.is_empty() {
        AnswerStatus::Answered
    } else if reference_quantity_count == 0 && evidence_status_missing(documents, &extractor)? {
        AnswerStatus::NoReportedValueFound
    } else {
        AnswerStatus::InsufficientEvidence
    };

    let mut target_terms = question_terms.into_iter().collect::<Vec<_>>();
    target_terms.sort();
    Ok(ReportedValueReport {
        analysis_version: ANALYSIS_VERSION,
        question: question.trim().to_owned(),
        target_terms,
        methods: AnalysisMethods {
            quantity_extractor: "surface-v8",
            passage_ranking: "bm25-k1-1.2-b-0.75",
            support_assessment: "deterministic_subject_negation_attribution_rules_v1",
            nli_classifier: if classifier.is_some() {
                "configured_raw_uncalibrated"
            } else {
                "not_configured"
            },
            nli_model_id: classifier
                .as_deref()
                .map(|model| model.model_id().to_owned()),
            quantity_comparison_version: QUANTITY_COMPARISON_VERSION,
            calibration_status: "not_calibrated; NLI scores diagnostic only; confidence withheld",
        },
        sections: sections_out,
        values,
        historical,
        excluded_evidence,
        reference_candidate_count: reference_candidates.len(),
        reference_candidates,
        source_relations,
        reference_quantity_count,
        answer_status,
    })
}

fn nli_hypothesis(question: &str, value: &CandidateValue) -> String {
    let value = match value {
        CandidateValue::Quantity { value, unit } => format!("{value} {unit}"),
        CandidateValue::QuantityRange { lower, upper, unit } => {
            format!("{lower} to {upper} {unit}")
        }
        _ => String::new(),
    };
    let mut target_terms = query_terms(question).into_iter().collect::<Vec<_>>();
    target_terms.sort();
    if target_terms.is_empty() {
        format!("A source reports the value {value}.")
    } else {
        format!(
            "The reported value for {} is {value}.",
            target_terms.join(" ")
        )
    }
}

fn evidence_status_missing(
    documents: &[ReportedDocument],
    extractor: &Extractor,
) -> Result<bool, String> {
    for document in documents {
        let doc = DocumentVersion::from_normalized(
            &document.source_id,
            document.normalized_text.as_bytes(),
            "reported-value-input-v1",
            document.normalized_text.clone(),
        )
        .map_err(|error| error.to_string())?;
        if extractor
            .extract(&doc)
            .map_err(|error| error.to_string())?
            .candidates
            .iter()
            .any(|candidate| {
                matches!(
                    candidate.value,
                    CandidateValue::Quantity { .. } | CandidateValue::QuantityRange { .. }
                )
            })
        {
            return Ok(false);
        }
    }
    Ok(true)
}

fn label_sections(text: &str) -> Vec<DocumentSection> {
    let mut headings = Vec::<(usize, usize, String, SectionKind)>::new();
    for (line_start, line) in line_ranges(text) {
        let trimmed = line.trim_start();
        let marks = trimmed.bytes().take_while(|byte| *byte == b'#').count();
        if marks == 0 || marks > 6 || trimmed.as_bytes().get(marks) != Some(&b' ') {
            continue;
        }
        let heading = trimmed[marks..].trim().trim_matches('#').trim().to_owned();
        let normalized = heading
            .trim_matches([' ', ':', '.', '#'])
            .to_ascii_lowercase();
        let kind = if [
            "reference",
            "references",
            "bibliography",
            "works cited",
            "sources",
        ]
        .iter()
        .any(|label| normalized == *label || normalized.starts_with(&format!("{label} ")))
        {
            SectionKind::References
        } else {
            SectionKind::Body
        };
        headings.push((line_start, line_start + line.len(), heading, kind));
    }
    let mut sections = Vec::new();
    let mut section_start = 0;
    let mut current_heading = None;
    let mut current_kind = SectionKind::Body;
    for (start, _heading_end, heading, kind) in headings {
        if section_start < start {
            sections.push(DocumentSection {
                heading: current_heading.clone(),
                kind: current_kind,
                start_byte: section_start,
                end_byte: start,
            });
        }
        section_start = start;
        current_heading = Some(heading);
        current_kind = kind;
    }
    if section_start < text.len() || sections.is_empty() {
        sections.push(DocumentSection {
            heading: current_heading,
            kind: current_kind,
            start_byte: section_start,
            end_byte: text.len(),
        });
    }
    sections
}

fn line_ranges(text: &str) -> impl Iterator<Item = (usize, &str)> {
    let mut start = 0;
    text.split_inclusive('\n').map(move |line| {
        let current = start;
        start += line.len();
        (current, line.trim_end_matches(['\r', '\n']))
    })
}

fn section_for(sections: &[DocumentSection], offset: usize) -> Option<&DocumentSection> {
    sections
        .iter()
        .find(|section| section.start_byte <= offset && offset < section.end_byte)
}

fn sentence_range(text: &str, start: usize, end: usize) -> std::ops::Range<usize> {
    let left = text.get(..start).unwrap_or_default();
    let right = text.get(end..).unwrap_or_default();
    let sentence_start = left
        .char_indices()
        .rev()
        .find(|(_, character)| matches!(character, '.' | '!' | '?' | '\n'))
        .map_or(0, |(offset, character)| offset + character.len_utf8());
    let sentence_end = right
        .char_indices()
        .find(|(_, character)| matches!(character, '.' | '!' | '?' | '\n'))
        .map_or(text.len(), |(offset, character)| {
            end + offset + character.len_utf8()
        });
    let mut start = sentence_start;
    let mut end = sentence_end;
    while text
        .get(start..end)
        .and_then(|value| value.chars().next())
        .is_some_and(char::is_whitespace)
    {
        start += text[start..].chars().next().map_or(0, char::len_utf8);
    }
    while end > start
        && text[..end]
            .chars()
            .next_back()
            .is_some_and(char::is_whitespace)
    {
        end -= text[..end].chars().next_back().map_or(0, char::len_utf8);
    }
    start..end
}

fn assess_evidence(
    query: &HashSet<String>,
    context: &str,
    section: Option<SectionKind>,
    relevance: f64,
    quote_start: usize,
    quote_len: usize,
) -> (EvidenceStatus, String) {
    if section == Some(SectionKind::References) {
        return (
            EvidenceStatus::ReferenceOnly,
            "quantity occurs in a references section".to_owned(),
        );
    }
    let context_terms = tokenize(context).into_iter().collect::<HashSet<_>>();
    let overlap = query.intersection(&context_terms).count();
    let has_target_terms = !query.is_empty();
    let generic_question = !has_target_terms;
    let is_relevant = if generic_question {
        !context.trim().is_empty()
    } else {
        overlap >= 2
    };
    if !is_relevant {
        return (
            EvidenceStatus::InsufficientContext,
            "the statement does not identify the subject requested by the question".to_owned(),
        );
    }
    let scope_start = context
        .char_indices()
        .find(|(offset, _)| *offset >= quote_start.saturating_sub(40))
        .map_or(0, |(offset, _)| offset);
    let quote_end = quote_start.saturating_add(quote_len);
    let scope_end = context
        .char_indices()
        .find(|(offset, _)| *offset >= quote_end.saturating_add(20))
        .map_or(context.len(), |(offset, _)| offset);
    let scope = context.get(scope_start..scope_end).unwrap_or(context);
    let lower = scope.to_ascii_lowercase();
    let value_negated = ["not ", "never ", "no ", "without ", "isn't ", "wasn't "]
        .iter()
        .any(|marker| lower.contains(marker));
    if value_negated {
        return (
            EvidenceStatus::ContradictedByText,
            "the relevant statement contains an explicit negation cue".to_owned(),
        );
    }
    let hedged = [
        "may ",
        "might ",
        "could ",
        "possibly",
        "unconfirmed",
        "not clear",
    ]
    .iter()
    .any(|marker| lower.contains(marker));
    if hedged {
        return (
            EvidenceStatus::InsufficientContext,
            "the relevant statement is hedged or uncertain".to_owned(),
        );
    }
    if relevance == 0.0 && !generic_question {
        return (
            EvidenceStatus::InsufficientContext,
            "the passage has no BM25 overlap with the question terms".to_owned(),
        );
    }
    (
        EvidenceStatus::DirectReport,
        "the quantity occurs in a relevant, assertive sentence".to_owned(),
    )
}

fn detect_attribution(context: &str) -> Option<String> {
    let lower = context.to_ascii_lowercase();
    for marker in ["according to ", "reported by ", "records from "] {
        if let Some(position) = lower.find(marker) {
            let start = position + marker.len();
            let tail = context.get(start..)?;
            let end = tail
                .char_indices()
                .find(|(_, character)| matches!(character, ',' | ';' | '.' | '\n'))
                .map_or(tail.len(), |(offset, _)| offset);
            let value = tail[..end].trim();
            if !value.is_empty() {
                return Some(value.to_owned());
            }
        }
    }
    for marker in [" said ", " says "] {
        if let Some(position) = lower.find(marker) {
            let prefix = context.get(..position)?;
            let speaker = prefix
                .rsplit([',', ';', ':'])
                .next()
                .unwrap_or(prefix)
                .rsplit('}')
                .next()
                .unwrap_or(prefix)
                .trim()
                .trim_start_matches('^')
                .trim()
                .trim_matches(['"', '\'', '“', '”']);
            if !speaker.is_empty() {
                return Some(speaker.to_owned());
            }
        }
    }
    None
}

fn query_terms(question: &str) -> HashSet<String> {
    tokenize(question)
        .into_iter()
        .filter(|token| !is_question_stopword(token))
        .collect()
}

fn tokenize(text: &str) -> Vec<String> {
    text.split(|character: char| !character.is_alphanumeric())
        .filter(|token| token.len() > 1)
        .map(str::to_lowercase)
        .collect()
}

fn is_question_stopword(token: &str) -> bool {
    matches!(
        token,
        "a" | "an"
            | "and"
            | "are"
            | "as"
            | "at"
            | "be"
            | "by"
            | "does"
            | "for"
            | "from"
            | "how"
            | "in"
            | "is"
            | "it"
            | "its"
            | "of"
            | "on"
            | "or"
            | "reported"
            | "reports"
            | "source"
            | "sources"
            | "support"
            | "supported"
            | "independent"
            | "independently"
            | "the"
            | "their"
            | "them"
            | "this"
            | "to"
            | "value"
            | "was"
            | "were"
            | "what"
            | "which"
            | "who"
            | "with"
    )
}

fn bm25_scores(query: &HashSet<String>, passages: &[Vec<String>]) -> Vec<f64> {
    if query.is_empty() || passages.is_empty() {
        return vec![0.0; passages.len()];
    }
    let corpus_size = passages.len() as f64;
    let average_length = passages.iter().map(Vec::len).sum::<usize>() as f64 / corpus_size;
    let document_frequency = query
        .iter()
        .map(|term| {
            let count = passages
                .iter()
                .filter(|passage| passage.iter().any(|token| token == term))
                .count();
            (term, count as f64)
        })
        .collect::<HashMap<_, _>>();
    passages
        .iter()
        .map(|passage| {
            let counts = passage
                .iter()
                .fold(HashMap::<&str, usize>::new(), |mut counts, token| {
                    *counts.entry(token.as_str()).or_default() += 1;
                    counts
                });
            let length = passage.len() as f64;
            query
                .iter()
                .map(|term| {
                    let frequency = counts.get(term.as_str()).copied().unwrap_or_default() as f64;
                    if frequency == 0.0 {
                        return 0.0;
                    }
                    let document_frequency =
                        document_frequency.get(term).copied().unwrap_or_default();
                    let inverse_document_frequency = (1.0
                        + (corpus_size - document_frequency + 0.5) / (document_frequency + 0.5))
                        .ln();
                    inverse_document_frequency * frequency * (BM25_K1 + 1.0)
                        / (frequency
                            + BM25_K1 * (1.0 - BM25_B + BM25_B * length / average_length.max(1.0)))
                })
                .sum()
        })
        .collect()
}

fn lineage_for(
    document: &ReportedDocument,
    documents: &[ReportedDocument],
    snapshots: &HashMap<String, (String, LineageMethod)>,
) -> (Option<String>, LineageMethod) {
    if let Some((lineage, _)) = document
        .copied_from
        .as_ref()
        .and_then(|parent| snapshots.get(parent))
    {
        return (
            Some(lineage.clone()),
            LineageMethod::OperatorSourceRelationship,
        );
    }
    if let Some(attestation) = &document.attestation_id {
        return (
            Some(format!("attestation:{attestation}")),
            LineageMethod::OperatorAttestation,
        );
    }
    if let Some(other) = documents
        .iter()
        .find(|other| other.source_id == document.source_id && other.attestation_id.is_some())
    {
        if let Some(attestation) = &other.attestation_id {
            return (
                Some(format!("attestation:{attestation}")),
                LineageMethod::OperatorSourceRelationship,
            );
        }
    }
    if let Some((lineage, method)) = document
        .snapshot_id
        .as_ref()
        .and_then(|snapshot| snapshots.get(snapshot))
    {
        return (Some(lineage.clone()), *method);
    }
    if documents.iter().any(|other| {
        other.document_version_id != document.document_version_id
            && content_similarity(&other.normalized_text, &document.normalized_text)
            && other.attestation_id.is_some()
    }) {
        return (None, LineageMethod::ContentSimilarity);
    }
    if documents
        .iter()
        .filter(|other| other.source_id == document.source_id)
        .count()
        > 1
    {
        return (
            Some(format!("source:{}", document.source_id)),
            LineageMethod::OperatorSourceRelationship,
        );
    }
    (None, LineageMethod::Unknown)
}

fn normalized_fingerprint(text: &str) -> String {
    tokenize(text).join(" ")
}

fn content_similarity(left: &str, right: &str) -> bool {
    let left = tokenize(left);
    let right = tokenize(right);
    if left == right {
        return true;
    }
    if left.len() < 20 || right.len() < 20 {
        return false;
    }
    let shingles = |tokens: &[String]| {
        tokens
            .windows(5)
            .map(|window| window.join(" "))
            .collect::<HashSet<_>>()
    };
    let left = shingles(&left);
    let right = shingles(&right);
    let intersection = left.intersection(&right).count() as f64;
    let union = left.union(&right).count().max(1) as f64;
    intersection / union >= 0.9
}

fn superseded_snapshot_ids(documents: &[ReportedDocument]) -> HashSet<String> {
    let mut superseded = documents
        .iter()
        .filter_map(|document| document.supersedes.clone())
        .collect::<HashSet<_>>();
    loop {
        let previous = superseded.clone();
        let old_sources = documents
            .iter()
            .filter(|document| {
                document
                    .snapshot_id
                    .as_ref()
                    .is_some_and(|id| previous.contains(id))
            })
            .map(|document| {
                (
                    document.source_id.clone(),
                    document.attestation_id.clone(),
                    normalized_fingerprint(&document.normalized_text),
                )
            })
            .collect::<Vec<_>>();
        for document in documents {
            let copied_from_old = document
                .copied_from
                .as_ref()
                .is_some_and(|parent| previous.contains(parent));
            let replay_of_old =
                old_sources
                    .iter()
                    .any(|(source_id, attestation_id, fingerprint)| {
                        &document.source_id == source_id
                            && normalized_fingerprint(&document.normalized_text) == *fingerprint
                            || document
                                .attestation_id
                                .as_ref()
                                .is_some_and(|id| Some(id) == attestation_id.as_ref())
                                && normalized_fingerprint(&document.normalized_text) == *fingerprint
                    });
            if copied_from_old || replay_of_old {
                if let Some(id) = &document.snapshot_id {
                    superseded.insert(id.clone());
                }
            }
        }
        if superseded == previous {
            break;
        }
    }
    superseded
}

fn build_source_relations(
    evidence: &[(CandidateValue, ReportedEvidence)],
    documents: &[ReportedDocument],
) -> Vec<SourceRelation> {
    let mut values = BTreeMap::<
        String,
        (
            CandidateValue,
            BTreeMap<String, (Option<String>, LineageMethod, HashSet<String>)>,
        ),
    >::new();
    for (value, item) in evidence {
        let normalized = value.comparison_value().into_owned();
        let Ok(key) = serde_json::to_string(&normalized) else {
            continue;
        };
        values
            .entry(key)
            .or_insert_with(|| (normalized, BTreeMap::new()))
            .1
            .entry(item.source_id.clone())
            .and_modify(|current| {
                if current.0.is_none() && item.lineage_id.is_some() {
                    current.0 = item.lineage_id.clone();
                    current.1 = item.lineage_method;
                }
            })
            .or_insert_with(|| {
                (
                    item.lineage_id.clone(),
                    item.lineage_method,
                    HashSet::from([item.document_version_id.clone()]),
                )
            })
            .2
            .insert(item.document_version_id.clone());
    }
    let mut relations = Vec::new();
    for (_, (reported_value, sources)) in values {
        let sources = sources.into_iter().collect::<Vec<_>>();
        for left in 0..sources.len() {
            for right in left + 1..sources.len() {
                let (left_id, (left_lineage, left_method, left_docs)) = &sources[left];
                let (right_id, (right_lineage, right_method, right_docs)) = &sources[right];
                let similar_content = left_docs.iter().any(|left_id| {
                    let Some(left) = documents
                        .iter()
                        .find(|document| document.document_version_id == *left_id)
                    else {
                        return false;
                    };
                    right_docs.iter().any(|right_id| {
                        documents
                            .iter()
                            .find(|document| document.document_version_id == *right_id)
                            .is_some_and(|right| {
                                content_similarity(&left.normalized_text, &right.normalized_text)
                            })
                    })
                });
                let explicit_citation = left_docs.iter().any(|document_id| {
                    documents
                        .iter()
                        .find(|document| document.document_version_id == *document_id)
                        .is_some_and(|document| document.cited_source_ids.contains(right_id))
                }) || right_docs.iter().any(|document_id| {
                    documents
                        .iter()
                        .find(|document| document.document_version_id == *document_id)
                        .is_some_and(|document| document.cited_source_ids.contains(left_id))
                });
                let attributed_source = evidence.iter().any(|(value, item)| {
                    if value.comparison_value().as_ref() != &reported_value {
                        return false;
                    }
                    if item.source_id == *left_id {
                        item.attribution.as_deref().is_some_and(|attribution| {
                            attribution_identifies_source(attribution, right_id)
                        })
                    } else if item.source_id == *right_id {
                        item.attribution.as_deref().is_some_and(|attribution| {
                            attribution_identifies_source(attribution, left_id)
                        })
                    } else {
                        false
                    }
                });
                let (status, explanation) = if explicit_citation {
                    (
                        SourceRelationStatus::Dependent,
                        "explicit citation names the other configured source".to_owned(),
                    )
                } else if attributed_source {
                    (
                        SourceRelationStatus::Dependent,
                        "statement attribution matches the other configured source ID".to_owned(),
                    )
                } else {
                    match (left_lineage, right_lineage) {
                        (Some(left_lineage), Some(right_lineage))
                            if left_lineage == right_lineage =>
                        {
                            (
                                SourceRelationStatus::Dependent,
                                "same positive reporting-lineage identifier".to_owned(),
                            )
                        }
                        _ if similar_content => (
                            SourceRelationStatus::Dependent,
                            "exact or near-duplicate normalized content".to_owned(),
                        ),
                        (Some(left_lineage), Some(right_lineage))
                            if left_lineage.starts_with("attestation:")
                                && right_lineage.starts_with("attestation:") =>
                        {
                            (
                                SourceRelationStatus::Independent,
                                "distinct positive operator lineage identifiers".to_owned(),
                            )
                        }
                        _ if *left_method == LineageMethod::ContentSimilarity
                            || *right_method == LineageMethod::ContentSimilarity =>
                        {
                            (
                                SourceRelationStatus::Unknown,
                                "duplicate-content signal found, but lineage direction is unproven"
                                    .to_owned(),
                            )
                        }
                        _ => (
                            SourceRelationStatus::Unknown,
                            format!("lineage not established ({left_method:?}, {right_method:?})"),
                        ),
                    }
                };
                relations.push(SourceRelation {
                    left_source_id: left_id.clone(),
                    right_source_id: right_id.clone(),
                    status,
                    reported_value: reported_value.clone(),
                    evidence: explanation,
                });
            }
        }
    }
    resolve_transitive_source_relations(&mut relations);
    relations
}

fn attribution_identifies_source(attribution: &str, source_id: &str) -> bool {
    let attribution_terms = tokenize(attribution).into_iter().collect::<HashSet<_>>();
    let source_terms = tokenize(source_id);
    !source_terms.is_empty()
        && source_terms
            .iter()
            .all(|term| attribution_terms.contains(term))
}

fn resolve_transitive_source_relations(relations: &mut [SourceRelation]) {
    for index in 0..relations.len() {
        if relations[index].status != SourceRelationStatus::Independent {
            continue;
        }
        let value = relations[index]
            .reported_value
            .comparison_value()
            .into_owned();
        let start = relations[index].left_source_id.clone();
        let target = relations[index].right_source_id.clone();
        let mut pending = vec![start];
        let mut visited = HashSet::new();
        let mut connected = false;
        while let Some(source) = pending.pop() {
            if !visited.insert(source.clone()) {
                continue;
            }
            if source == target {
                connected = true;
                break;
            }
            for relation in relations.iter().filter(|relation| {
                relation.status == SourceRelationStatus::Dependent
                    && relation.reported_value.comparison_value().as_ref() == &value
                    && (relation.left_source_id == source || relation.right_source_id == source)
            }) {
                let neighbor = if relation.left_source_id == source {
                    &relation.right_source_id
                } else {
                    &relation.left_source_id
                };
                pending.push(neighbor.clone());
            }
        }
        if connected {
            relations[index].status = SourceRelationStatus::Dependent;
            relations[index].evidence =
                "connected through a shared dependent lineage group".to_owned();
        }
    }
}

fn support_lineage_groups(
    group: &ReportedValueGroup,
    relations: &[SourceRelation],
) -> Vec<Vec<String>> {
    let mut by_source = HashMap::<&str, HashSet<&str>>::new();
    for evidence in &group.evidence {
        if let Some(lineage) = evidence
            .lineage_id
            .as_deref()
            .filter(|lineage| lineage.starts_with("attestation:"))
        {
            by_source
                .entry(&evidence.source_id)
                .or_default()
                .insert(lineage);
        }
    }
    let mut edges = HashMap::<String, HashSet<String>>::new();
    for relation in relations.iter().filter(|relation| {
        relation.status == SourceRelationStatus::Dependent
            && relation.reported_value.comparison_value().as_ref() == &group.normalized_value
    }) {
        let Some(left) = by_source.get(relation.left_source_id.as_str()) else {
            continue;
        };
        let Some(right) = by_source.get(relation.right_source_id.as_str()) else {
            continue;
        };
        for left in left {
            for right in right {
                if left != right {
                    edges
                        .entry((*left).to_owned())
                        .or_default()
                        .insert((*right).to_owned());
                    edges
                        .entry((*right).to_owned())
                        .or_default()
                        .insert((*left).to_owned());
                }
            }
        }
    }

    let mut remaining = group
        .independent_lineage_ids
        .iter()
        .cloned()
        .collect::<HashSet<_>>();
    let mut components = Vec::new();
    while let Some(seed) = remaining.iter().next().cloned() {
        remaining.remove(&seed);
        let mut stack = vec![seed.clone()];
        let mut component = vec![seed];
        while let Some(lineage) = stack.pop() {
            if let Some(neighbors) = edges.get(&lineage) {
                for neighbor in neighbors {
                    if remaining.remove(neighbor) {
                        stack.push(neighbor.clone());
                        component.push(neighbor.clone());
                    }
                }
            }
        }
        component.sort();
        components.push(component);
    }
    components.sort();
    components
}

#[cfg(test)]
mod tests {
    use super::*;

    fn document(id: &str, text: &str) -> ReportedDocument {
        ReportedDocument {
            source_id: id.to_owned(),
            document_version_id: format!("version-{id}-{}", crate::sha256_hex(text.as_bytes())),
            source_url: None,
            normalized_text: text.to_owned(),
            attestation_id: None,
            copied_from: None,
            supersedes: None,
            snapshot_id: None,
            cited_source_ids: Vec::new(),
        }
    }

    #[test]
    fn excludes_reference_dates_from_answer_evidence_and_keeps_section_spans() {
        let report = analyze_reported_values(
            "What value was reported?",
            &[document(
                "article",
                "## Report\nThe shelf has a load limit of 5 kg.\n\n## References\nPublished on 2024-01-02.\nRetrieved 2025-02-03.",
            )],
        )
        .unwrap();
        assert_eq!(report.values.len(), 1);
        assert_eq!(
            report.values[0].normalized_value,
            CandidateValue::Quantity {
                value: "5".to_owned(),
                unit: "kg".to_owned()
            }
        );
        assert_eq!(report.reference_quantity_count, 0);
        assert_eq!(report.reference_candidate_count, 2);
        assert!(
            report
                .sections
                .iter()
                .any(|section| section.section.heading.as_deref() == Some("References"))
        );
        assert!(
            report.values[0]
                .evidence
                .iter()
                .all(|item| item.quote == "5 kg")
        );
        let reference = report.reference_candidates.first().unwrap();
        assert_eq!(reference.section.as_deref(), Some("References"));
        assert!(reference.quote.starts_with("2024-"));
    }

    #[test]
    fn hacker_news_article_reference_dates_are_provenance_not_answers() {
        let dates = (0..75)
            .map(|year| format!("{}-02-03", 2000 + year))
            .collect::<Vec<_>>()
            .join("\n");
        let snapshot =
            format!("The article reports an account-policy change.\n\n## References\n{dates}");
        let report = analyze_reported_values(
            "What value was reported, and which sources independently support it?",
            &[document("hn-article", &snapshot)],
        )
        .unwrap();
        assert_eq!(report.answer_status, AnswerStatus::NoReportedValueFound);
        assert!(report.values.is_empty());
        assert_eq!(report.reference_candidate_count, 75);
        assert!(
            report
                .reference_candidates
                .iter()
                .all(|candidate| candidate.section.as_deref() == Some("References"))
        );
        assert!(report.reference_candidates.iter().all(|candidate| {
            snapshot.get(candidate.start_byte..candidate.end_byte) == Some(candidate.quote.as_str())
        }));
    }

    #[test]
    fn withholds_wrong_subject_negated_and_context_free_quantities() {
        let report = analyze_reported_values(
            "What load limit was reported for the west gallery shelf?",
            &[
                document("wrong", "The empty case weighs 9 kg."),
                document(
                    "negative",
                    "The west gallery shelf does not have a load limit of 5 kg.",
                ),
                document("snippet", "9 kg"),
            ],
        )
        .unwrap();
        assert!(report.values.is_empty());
        assert_eq!(report.answer_status, AnswerStatus::InsufficientEvidence);
        assert!(
            report
                .excluded_evidence
                .iter()
                .any(|item| item.support_status == EvidenceStatus::ContradictedByText)
        );
        assert!(
            report
                .excluded_evidence
                .iter()
                .any(|item| item.support_status == EvidenceStatus::InsufficientContext)
        );
    }

    #[test]
    fn a_negation_in_a_later_clause_does_not_cancel_an_earlier_quantity() {
        let report = analyze_reported_values(
            "What value was reported?",
            &[document(
                "article",
                "The release note says to wait 24 to 48 hours, as it is rate-limiting, not a software bug.",
            )],
        )
        .unwrap();
        assert_eq!(report.values.len(), 1);
        assert_eq!(
            report.values[0].evidence[0].support_status,
            EvidenceStatus::DirectReport
        );
    }

    #[test]
    fn detects_report_attribution_and_preserves_distinct_values_and_corrections() {
        let mut original = document(
            "gallery",
            "The west gallery shelf has a load limit of 3 kg.",
        );
        original.snapshot_id = Some("original".to_owned());
        original.attestation_id = Some("gallery".to_owned());
        let mut correction = document(
            "gallery",
            "Correction to the earlier notice. The west gallery shelf has a load limit of 5 kg.",
        );
        correction.snapshot_id = Some("correction".to_owned());
        correction.attestation_id = Some("gallery".to_owned());
        correction.supersedes = Some("original".to_owned());
        let mut audit = document(
            "inspector",
            "Our inspection records a load limit of 5 kg for the west gallery shelf.",
        );
        audit.attestation_id = Some("audit".to_owned());
        let mut archive = document(
            "archive",
            "Correction to the earlier notice. The west gallery shelf has a load limit of 5 kg.",
        );
        archive.attestation_id = Some("archive".to_owned());
        let mut digest = document(
            "digest",
            "The gallery's correction puts the west shelf load limit at 5 kg.",
        );
        digest.attestation_id = Some("gallery".to_owned());
        let mut survey = document(
            "surveyor",
            "Our survey reports a load limit of 7 kg for the west gallery shelf.",
        );
        survey.attestation_id = Some("survey".to_owned());
        let mirror = document(
            "mirror",
            "Our survey reports a load limit of 7 kg for the west gallery shelf.",
        );
        let report = analyze_reported_values(
            "What load limit was reported for the west gallery shelf?",
            &[original, correction, audit, archive, digest, survey, mirror],
        )
        .unwrap();
        assert_eq!(report.values.len(), 2);
        assert_eq!(report.historical.len(), 1, "{:#?}", report.historical);
        assert_eq!(report.historical[0].quote, "3 kg");
        let five = report
            .values
            .iter()
            .find(|value| {
                value.normalized_value
                    == CandidateValue::Quantity {
                        value: "5".to_owned(),
                        unit: "kg".to_owned(),
                    }
            })
            .unwrap();
        assert_eq!(five.independent_support_count, 2);
        assert!(five.independent_support_groups.contains(&vec![
            "attestation:archive".to_owned(),
            "attestation:gallery".to_owned(),
        ]));
        assert!(report.source_relations.iter().any(|relation| {
            relation.left_source_id == "archive"
                && relation.right_source_id == "digest"
                && relation.status == SourceRelationStatus::Dependent
                && relation.evidence.contains("shared dependent")
        }));
        let seven = report
            .values
            .iter()
            .find(|value| {
                value.normalized_value
                    == CandidateValue::Quantity {
                        value: "7".to_owned(),
                        unit: "kg".to_owned(),
                    }
            })
            .unwrap();
        assert_eq!(seven.independent_support_count, 1);
        assert_eq!(seven.unknown_lineage_evidence_count, 1);
        assert!(report.source_relations.iter().any(|relation| {
            relation.reported_value == seven.normalized_value
                && relation.status == SourceRelationStatus::Dependent
                && relation.evidence.contains("duplicate")
        }));
        assert!(
            five.evidence
                .iter()
                .any(|item| item.context.contains("Our inspection"))
        );
    }

    #[test]
    fn normalizes_unit_equivalence_without_losing_literal_evidence() {
        let report = analyze_reported_values(
            "What load limit was reported for the west gallery shelf?",
            &[
                document("a", "The west gallery shelf has a load limit of 5 kg."),
                document(
                    "b",
                    "Our audit records a load limit of 5,000 grams for the west gallery shelf.",
                ),
            ],
        )
        .unwrap();
        assert_eq!(report.values.len(), 1);
        assert_eq!(report.values[0].evidence.len(), 2);
        assert!(
            report.values[0]
                .evidence
                .iter()
                .any(|item| item.quote == "5,000 grams")
        );
        assert_eq!(report.values[0].independent_support_count, 0);
        assert_eq!(report.values[0].unknown_lineage_evidence_count, 2);
    }

    #[test]
    fn records_attribution_and_raw_nli_without_claiming_calibrated_confidence() {
        struct MockNli;
        impl NliClassifier for MockNli {
            fn score(&mut self, _premise: &str, _hypothesis: &str) -> Result<NliScores, String> {
                Ok(NliScores {
                    contradiction: 0.1,
                    entailment: 0.8,
                    neutral: 0.1,
                })
            }
        }
        let report = analyze_reported_values_with_nli(
            "What load limit was reported for the west gallery shelf?",
            &[document(
                "gallery",
                "According to the gallery's notice, the west gallery shelf has a load limit of 5 kg.",
            )],
            Some(&mut MockNli),
        )
        .unwrap();
        let evidence = &report.values[0].evidence[0];
        assert_eq!(
            evidence.attribution.as_deref(),
            Some("the gallery's notice")
        );
        assert_eq!(evidence.nli_prediction, Some(NliLabel::Entailment));
        assert_eq!(evidence.nli_scores.unwrap().entailment, 0.8);
        assert_eq!(evidence.confidence, None);
        assert!(report.methods.calibration_status.contains("not_calibrated"));
    }

    #[test]
    fn said_that_attribution_identifies_the_speaker_not_the_following_clause() {
        assert_eq!(
            detect_attribution(
                "^{[[29]]} Libation's release notes said that users should wait 24 to 48 hours."
            )
            .as_deref(),
            Some("Libation's release notes")
        );
    }

    #[test]
    fn attribution_to_a_configured_source_withholds_independent_support() {
        let mut reporter = document(
            "weekly/reporter",
            "According to Civic Standards Board, the west gallery shelf is limited to 5 kg.",
        );
        reporter.attestation_id = Some("weekly".to_owned());
        let mut cited = document(
            "civic/standards-board",
            "Civic Standards Board confirms a 5 kg maximum for the west gallery shelf.",
        );
        cited.attestation_id = Some("civic".to_owned());
        let report = analyze_reported_values(
            "What load limit was reported for the west gallery shelf?",
            &[reporter, cited],
        )
        .unwrap();
        assert_eq!(report.values.len(), 1);
        assert_eq!(report.values[0].independent_support_count, 1);
        assert!(report.source_relations.iter().any(|relation| {
            relation.status == SourceRelationStatus::Dependent
                && relation.evidence.contains("attribution")
        }));
    }

    #[test]
    fn explicit_citation_to_a_configured_source_withholds_independent_support() {
        let mut reporter = document(
            "weekly/reporter",
            "The west gallery shelf load limit is 5 kg, source note 47.",
        );
        reporter.attestation_id = Some("weekly".to_owned());
        reporter.cited_source_ids = vec!["regional/authority".to_owned()];
        let mut cited = document(
            "regional/authority",
            "Regional Authority records a 5 kg maximum for the west gallery shelf.",
        );
        cited.attestation_id = Some("regional".to_owned());
        let report = analyze_reported_values(
            "What load limit was reported for the west gallery shelf?",
            &[reporter, cited],
        )
        .unwrap();
        assert_eq!(report.values.len(), 1);
        assert_eq!(report.values[0].independent_support_count, 1);
        assert!(report.source_relations.iter().any(|relation| {
            relation.status == SourceRelationStatus::Dependent
                && relation.evidence.contains("explicit citation")
        }));
    }
}
