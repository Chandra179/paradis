//! Deterministic baseline for explicit dates, quantities, and relations.

use std::ops::Range;

use regex::Regex;
use serde::{Deserialize, Serialize};
use time::{Date, Month, macros::format_description};

use crate::{
    DependencyError, DependencyParse, DocumentVersion, EvidenceError, EvidenceSpan,
    quantity::{decimal_order, shift_decimal},
};

/// Maximum emitted candidates per document.
pub(crate) const MAX_CANDIDATES: usize = 2_000;
const NUMBER: &str = r"[+\-−]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?";
const SCALE: &str = "thousand|million|billion|trillion";
const DASH_RANGE: &str = r"-|[\t\x20]+-[\t\x20]+|[\t\x20]*–[\t\x20]*";
const CURRENCY_SYMBOL: &str = r"(?:US[\t\x20]*\$|[€£$])";
const MEASUREMENT_WORDS: &str = r"(?:miles?|kilomet(?:er|re)s?)[\t\x20]+per[\t\x20]+hour|
    miles?[\t\x20]+per[\t\x20]+gallon|hours?[\t\x20]+(?:a|per)[\t\x20]+week|
    milligrams?|micrograms?|(?:pico|micro|milli|centi|deci)met(?:er|re)s?|
    millilit(?:er|re)s?|miles?|yards?|inch(?:es)?|feet|foot|pounds?|ounces?|tonnes?|watts?|kilowatts?|
    megawatts?|gigawatts?|hertz|horsepower";
const MEASUREMENT_SYMBOLS: &str = r"(?-i:km[\t\x20]*/[\t\x20]*h|[µμ]m|[µμ]g|dm|g|mL|ml|L|l|
    [kMG]?Hz|[mkMG]?W|mph|hp|ft|lbs?|oz|yd|mi)";
const MONTH: &str =
    "January|February|March|April|May|June|July|August|September|October|November|December";
const EXTRACTOR_VERSION: &str = "surface-v8";
const SYNTAX_VERSION: &str = "dependency-v1";

/// Field-level UTF-8 byte spans for a relationship candidate's arguments.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct ArgumentEvidence {
    /// Exact span of the subject in the normalized document.
    pub subject: EvidenceSpan,
    /// Exact span of the predicate in the normalized document.
    pub predicate: EvidenceSpan,
    /// Exact span of the object in the normalized document.
    pub object: EvidenceSpan,
}

/// A proposed annotation with its supporting text and method.
#[derive(Debug, Clone, Serialize)]
pub struct Candidate {
    /// Version of the extraction method.
    pub extractor_version: &'static str,
    /// Identifier for the rule that found this candidate.
    pub rule_id: &'static str,
    /// Parser and model used to generate dependency annotations, when applicable.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub syntax_parser: Option<String>,
    /// Parsed value or relation arguments.
    pub value: CandidateValue,
    /// Exact matching text in the normalized document.
    pub evidence: EvidenceSpan,
    /// Exact spans for relationship subject, predicate, and object.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub argument_evidence: Option<ArgumentEvidence>,
}

/// The interpretation proposed for a text span.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Deserialize, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum CandidateValue {
    /// An unambiguous calendar date.
    Date {
        /// Full date in ISO 8601 form.
        iso_date: String,
    },
    /// A value with a recognizable unit.
    Quantity {
        /// Decimal representation that preserves precision.
        value: String,
        /// Unit in the source wording.
        unit: String,
    },
    /// A pair of explicit bounds reported in the same unit.
    QuantityRange {
        /// Lower bound in decimal form.
        lower: String,
        /// Upper bound in decimal form.
        upper: String,
        /// Shared unit in the source wording.
        unit: String,
    },
    /// An explicitly phrased relation for review.
    Relationship {
        /// Surface text of the subject.
        subject: String,
        /// Surface text of the predicate.
        predicate: String,
        /// Surface text of the object.
        object: String,
    },
}

/// The baseline extraction result for one document.
#[derive(Debug)]
pub struct Extraction {
    /// Candidates in document order.
    pub candidates: Vec<Candidate>,
    /// Additional candidates were omitted due to the configured output bound.
    pub truncated: bool,
}

/// Compiled patterns shared across a batch of inputs.
#[derive(Debug)]
pub struct Extractor {
    date: Regex,
    quantity: Regex,
    relationship: Regex,
    event_relationship: Regex,
    coordinator: Regex,
    simple_noun_tail: Regex,
    clause_boundary: Regex,
    uncertain: Regex,
}

impl Extractor {
    /// Compiles the versioned general-purpose baseline patterns.
    ///
    /// # Errors
    ///
    /// Returns an error if a built-in pattern fails to compile.
    pub fn new() -> Result<Self, regex::Error> {
        let unit = format!(
            r"%|(?:{MEASUREMENT_WORDS}|percentage[\t\x20]+points?|per[\t\x20]*cent|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|months?|years?|kilograms?|grams?|kilomet(?:er|re)s?|met(?:er|re)s?|lit(?:er|re)s?|bytes?|{MEASUREMENT_SYMBOLS}|kg|mg|km|cm|mm|kWh|USD|EUR|GBP)\b"
        );
        Ok(Self {
            date: Regex::new(&format!(
                r"(?i)\b(?:(?P<iso>[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})|(?:(?P<d1>[0-9]{{1,2}})(?P<s1>st|nd|rd|th)?[ \t]+(?P<m1>{MONTH})[ \t]+|(?P<m2>{MONTH})[ \t]+(?P<d2>[0-9]{{1,2}})(?P<s2>st|nd|rd|th)?,?[ \t]+)(?P<year>[0-9]{{4}}))\b",
            ))?,
            quantity: Regex::new(&format!(
                r"(?ix)(?:
                (?:
                    between[\t\x20]+(?P<between_currency_unit>{CURRENCY_SYMBOL})[\t\x20]*(?P<between_currency_lower>{NUMBER})\b
                        (?:[\t\x20]+(?P<between_currency_scale>{SCALE})\b)?[\t\x20]+and[\t\x20]+
                    |(?P<currency_lower_unit>{CURRENCY_SYMBOL})[\t\x20]*(?P<currency_lower>{NUMBER})\b
                        (?:[\t\x20]+(?P<currency_lower_scale>{SCALE})\b)?(?:{DASH_RANGE}|[\t\x20]+(?P<currency_to>to)[\t\x20]+)
                )
                (?P<currency_upper_unit>{CURRENCY_SYMBOL})?[\t\x20]*(?P<currency_upper>{NUMBER})\b
                    (?:[\t\x20]+(?P<currency_upper_scale>{SCALE})\b)?
                    (?:[\t\x20]+(?P<currency_cadence>(?:a|per)[\t\x20]+(?:day|week|month|year))\b)?
                    (?P<currency_suffix>[\t\x20]*(?:{unit}))?|
                (?:\bby[\t\x20]+)?(?P<prefix>{CURRENCY_SYMBOL})[\t\x20]*(?P<currency>{NUMBER})\b
                    (?:[\t\x20]+(?P<currency_scale>{SCALE})\b)?|
                (?:
                    between[\t\x20]+(?P<between_lower>{NUMBER})(?:[\t\x20]*(?P<between_unit>{unit}))?[\t\x20]+and[\t\x20]+
                    |(?P<range_lower>{NUMBER})(?:[\t\x20]*(?P<range_unit>{unit}))?
                        (?:{DASH_RANGE}|[\t\x20]+(?P<to>to)[\t\x20]+)
                )?
                (?P<number>{NUMBER})(?:[\t\x20]+(?P<unit_scale>{SCALE})\b)?[\t\x20]*(?P<unit>{unit}))",
            ))?,
            relationship: Regex::new(
                r"(?i)^(?P<subject>[\p{L}][\p{L}\p{M}\p{N}'’&/()\- ]{0,100}?) +(?P<predicate>is located in|is part of|belongs to|consists of|contains|includes|uses|produces) +(?P<object>[\p{L}\p{N}].{0,160})$",
            )?,
            event_relationship: Regex::new(
                r"(?i)^(?P<subject>[\p{L}][\p{L}\p{M}\p{N}'’&/()\- ]{0,100}?) +(?P<predicate>(?:was|were) +(?:founded|acquired|built|released|published|developed|created|launched|written|designed|established) +(?:by|in|on|for)|is +(?:based|headquartered) +in|announced|released|launched|acquired|founded|published|developed|created|weighs|supports|decreases|increases|reduces|made) +(?P<object>[\p{L}\p{N}].{0,160})$",
            )?,
            coordinator: Regex::new(r"(?i)\b(?:and|or|nor|but)\b")?,
            simple_noun_tail: Regex::new(r"(?i)^(?:and|or) +(?:a|an|the) +[\p{L}\p{M}'’\-]+$")?,
            clause_boundary: Regex::new(r"(?m)[.!?]+(?:[\t ]+|$)|\n+")?,
            uncertain: Regex::new(
                r#"(?i)\b(?:if|unless|not|never|may|might|could|would|should|reportedly|says?|said|according\s+to)\b|[":;“”]"#,
            )?,
        })
    }

    /// Finds bounded, evidence-linked candidates in document order.
    ///
    /// # Errors
    ///
    /// Returns an error if a match fails evidence validation.
    pub fn extract(&self, document: &DocumentVersion) -> Result<Extraction, EvidenceError> {
        self.extract_with_relationships(document, self.relationships(document.text()), None)
    }

    /// Compares dependency-based relations while retaining the surface date and quantity rules.
    ///
    /// # Errors
    ///
    /// Returns an error if the supplied parse does not align to the document or its evidence.
    pub fn extract_with_dependencies(
        &self,
        document: &DocumentVersion,
        dependencies: &DependencyParse,
    ) -> Result<Extraction, DependencyError> {
        let relationships = dependencies.relationships(document, &self.uncertain)?;
        self.extract_with_relationships(
            document,
            relationships.into_iter(),
            Some(dependencies.parser()),
        )
        .map_err(DependencyError::Evidence)
    }

    fn extract_with_relationships(
        &self,
        document: &DocumentVersion,
        relationships: impl Iterator<Item = Match>,
        syntax_parser: Option<&str>,
    ) -> Result<Extraction, EvidenceError> {
        let text = document.text();
        let mut matches = self
            .dates(text)
            .take(MAX_CANDIDATES + 1)
            .chain(self.quantities(text).take(MAX_CANDIDATES + 1))
            .map(|item| (item, None))
            .chain(
                relationships
                    .take(MAX_CANDIDATES + 1)
                    .map(|item| (item, syntax_parser)),
            )
            .collect::<Vec<_>>();
        matches.sort_by_key(|(item, _)| (item.range.start, item.range.end));
        let truncated = matches.len() > MAX_CANDIDATES;

        let candidates = matches
            .into_iter()
            .take(MAX_CANDIDATES)
            .map(|(item, parser)| {
                let argument_evidence = match item.argument_ranges {
                    Some([subject, predicate, object]) => Some(ArgumentEvidence {
                        subject: document.evidence(subject)?,
                        predicate: document.evidence(predicate)?,
                        object: document.evidence(object)?,
                    }),
                    None => None,
                };
                Ok(Candidate {
                    extractor_version: if parser.is_some() {
                        SYNTAX_VERSION
                    } else {
                        EXTRACTOR_VERSION
                    },
                    rule_id: item.rule_id,
                    syntax_parser: parser.map(str::to_owned),
                    value: item.value,
                    evidence: document.evidence(item.range)?,
                    argument_evidence,
                })
            })
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Extraction {
            candidates,
            truncated,
        })
    }

    fn dates<'a>(&'a self, text: &'a str) -> impl Iterator<Item = Match> + 'a {
        self.date.captures_iter(text).filter_map(|captures| {
            let mention = captures.get(0)?;
            if captures.name("iso").is_some() {
                let date = Date::parse(
                    mention.as_str(),
                    format_description!("[year]-[month]-[day]"),
                )
                .ok()?;
                return calendar_date(date, mention.range(), "iso_date");
            }
            let mut month = captures
                .name("m1")
                .or_else(|| captures.name("m2"))?
                .as_str()
                .to_ascii_lowercase();
            month.get_mut(..1)?.make_ascii_uppercase();
            let month: Month = month.parse().ok()?;
            let day = captures
                .name("d1")
                .or_else(|| captures.name("d2"))?
                .as_str()
                .parse()
                .ok()?;
            let suffix = captures.name("s1").or_else(|| captures.name("s2"));
            if suffix
                .is_some_and(|suffix| !suffix.as_str().eq_ignore_ascii_case(ordinal_suffix(day)))
            {
                return None;
            }
            let year = captures.name("year")?.as_str().parse().ok()?;
            calendar_date(
                Date::from_calendar_date(year, month, day).ok()?,
                mention.range(),
                if suffix.is_some() {
                    "named_ordinal_date"
                } else {
                    "named_date"
                },
            )
        })
    }

    fn quantities<'a>(&'a self, text: &'a str) -> impl Iterator<Item = Match> + 'a {
        self.quantity.captures_iter(text).filter_map(|captures| {
            let span = captures.get(0)?;
            let prefix = &text[..span.start()];
            let tail = &text[span.end()..];
            let trimmed_tail = tail.trim_start_matches([' ', '\t']);
            let before = prefix.chars().next_back();
            let after = tail.chars().next();
            if before.is_some_and(|ch| {
                ch.is_alphanumeric()
                    || matches!(
                        ch,
                        '.' | ',' | '_' | '+' | '-' | '−' | '–' | '—' | '$' | '€' | '£'
                    )
            }) || after.is_some_and(|ch| ch.is_alphanumeric() || ch == '_')
                || trimmed_tail.starts_with(['/', '⁄', '∕', '^', '·', '²', '³'])
                || tail
                    .strip_prefix('-')
                    .is_some_and(|suffix| suffix.starts_with(char::is_alphanumeric))
                || trimmed_tail
                    .split([' ', '\t'])
                    .next()
                    .is_some_and(|word| word.eq_ignore_ascii_case("per"))
                || prefix
                    .trim_end_matches([' ', '\t'])
                    .ends_with(['/', '⁄', '∕'])
                || matches!(tail.as_bytes(), [b'.' | b',', b'0'..=b'9', ..])
            {
                return None;
            }
            if let Some(upper) = capture_text(&captures, "currency_upper") {
                return currency_range(&captures, prefix, span.range(), upper);
            }
            let number = capture_text(&captures, "number")
                .or_else(|| capture_text(&captures, "currency"))?;
            let unit =
                capture_text(&captures, "unit").or_else(|| capture_text(&captures, "prefix"))?;
            let scale = capture_text(&captures, "currency_scale")
                .or_else(|| capture_text(&captures, "unit_scale"));
            let value = decimal(number, scale)?;
            if let Some(lower) = captures
                .name("between_lower")
                .or_else(|| captures.name("range_lower"))
            {
                let lower_unit = captures
                    .name("between_unit")
                    .or_else(|| captures.name("range_unit"));
                if (captures.name("to").is_some() && starts_transition(prefix))
                    || lower_unit.is_some_and(|bound| bound.as_str() != unit)
                    || (scale.is_some() && lower_unit.is_some())
                {
                    return None;
                }
                let lower = decimal(lower.as_str(), scale)?;
                return quantity_range(span.range(), "range_with_unit", lower, value, unit);
            }
            let start = captures
                .name("prefix")
                .map_or(span.start(), |symbol| symbol.start());
            Some(Match {
                range: start..span.end(),
                rule_id: if scale.is_some() {
                    "scaled_number_with_unit"
                } else {
                    "number_with_unit"
                },
                value: CandidateValue::Quantity {
                    value,
                    unit: unit.to_owned(),
                },
                argument_ranges: None,
            })
        })
    }

    fn relationships<'a>(&'a self, text: &'a str) -> impl Iterator<Item = Match> + 'a {
        let mut start = 0;
        self.clause_boundary
            .find_iter(text)
            .map(|separator| separator.range())
            .chain(std::iter::once(text.len()..text.len()))
            .filter_map(move |separator| {
                let clause = &text[start..separator.start];
                let leading = clause.len() - clause.trim_start().len();
                let offset = start + leading;
                start = separator.end;
                let sentence = clause.trim();
                if self.uncertain.is_match(sentence) {
                    return None;
                }
                let (captures, rule_id) = match self.relationship.captures(sentence) {
                    Some(captures) => (captures, "explicit_relationship"),
                    None => (
                        self.event_relationship.captures(sentence)?,
                        "event_relationship",
                    ),
                };
                let subject = captures.name("subject")?;
                let predicate = captures.name("predicate")?;
                let object = captures.name("object")?;
                // A compound clause and a coordinated noun phrase can start identically.
                if self.coordinator.find(object.as_str()).is_some_and(|join| {
                    !self
                        .simple_noun_tail
                        .is_match(&object.as_str()[join.start()..])
                }) {
                    return None;
                }
                Some(Match {
                    range: offset..offset + sentence.len(),
                    rule_id,
                    value: CandidateValue::Relationship {
                        subject: subject.as_str().to_owned(),
                        predicate: predicate.as_str().to_owned(),
                        object: object.as_str().to_owned(),
                    },
                    argument_ranges: Some([
                        offset + subject.start()..offset + subject.end(),
                        offset + predicate.start()..offset + predicate.end(),
                        offset + object.start()..offset + object.end(),
                    ]),
                })
            })
    }
}

pub(crate) struct Match {
    pub(crate) range: Range<usize>,
    pub(crate) rule_id: &'static str,
    pub(crate) value: CandidateValue,
    pub(crate) argument_ranges: Option<[Range<usize>; 3]>,
}

fn capture_text<'a>(captures: &regex::Captures<'a>, key: &str) -> Option<&'a str> {
    captures.name(key).map(|matched| matched.as_str())
}

fn starts_transition(prefix: &str) -> bool {
    let mut words = prefix
        .rsplit('\n')
        .next()
        .unwrap_or_default()
        .split_ascii_whitespace()
        .rev();
    words
        .next()
        .is_some_and(|word| word.eq_ignore_ascii_case("from"))
        && !words.next().is_some_and(|word| {
            ["range", "ranges", "ranged", "ranging"]
                .iter()
                .any(|cue| word.eq_ignore_ascii_case(cue))
        })
}

fn currency_range(
    captures: &regex::Captures<'_>,
    prefix: &str,
    span: Range<usize>,
    upper: &str,
) -> Option<Match> {
    let between = capture_text(captures, "between_currency_lower");
    let lower = between.or_else(|| capture_text(captures, "currency_lower"))?;
    let unit = capture_text(captures, "between_currency_unit")
        .or_else(|| capture_text(captures, "currency_lower_unit"))?;
    let upper_unit = capture_text(captures, "currency_upper_unit");
    let joined_by_to = captures.name("currency_to").is_some();
    if (joined_by_to && starts_transition(prefix))
        || ((between.is_some() || joined_by_to) && upper_unit.is_none())
        || upper_unit.is_some_and(|other| {
            other != unit
                && !(other.len() > 1
                    && unit.len() > 1
                    && other.ends_with('$')
                    && unit.ends_with('$'))
        })
        || captures.name("currency_suffix").is_some()
    {
        return None;
    }
    let upper_scale = capture_text(captures, "currency_upper_scale");
    let lower_scale = capture_text(captures, "between_currency_scale")
        .or_else(|| capture_text(captures, "currency_lower_scale"))
        .or(upper_scale.filter(|_| upper_unit.is_none()));
    let cadence = capture_text(captures, "currency_cadence");
    let display_unit = cadence.map(|cadence| format!("{unit} {cadence}"));
    quantity_range(
        span,
        "range_with_currency_symbol",
        decimal(lower, lower_scale)?,
        decimal(upper, upper_scale)?,
        display_unit.as_deref().unwrap_or(unit),
    )
}

fn quantity_range(
    range: Range<usize>,
    rule_id: &'static str,
    lower: String,
    upper: String,
    unit: &str,
) -> Option<Match> {
    if decimal_order(&lower, &upper)?.is_gt() {
        return None;
    }
    Some(Match {
        range,
        rule_id,
        value: CandidateValue::QuantityRange {
            lower,
            upper,
            unit: unit.to_owned(),
        },
        argument_ranges: None,
    })
}

fn decimal(value: &str, scale: Option<&str>) -> Option<String> {
    let value = value.replace(',', "").replace('−', "-");
    match scale {
        Some(scale) => scale_decimal(&value, scale),
        None => Some(value),
    }
}

fn calendar_date(date: Date, range: Range<usize>, rule_id: &'static str) -> Option<Match> {
    let iso_date = date
        .format(format_description!("[year]-[month]-[day]"))
        .ok()?;
    Some(Match {
        range,
        rule_id,
        value: CandidateValue::Date { iso_date },
        argument_ranges: None,
    })
}

fn scale_decimal(value: &str, scale: &str) -> Option<String> {
    let places = match scale.to_ascii_lowercase().as_str() {
        "thousand" => 3,
        "million" => 6,
        "billion" => 9,
        "trillion" => 12,
        _ => return None,
    };
    shift_decimal(value, places, true)
}

fn ordinal_suffix(day: u8) -> &'static str {
    if (11..=13).contains(&day) {
        return "th";
    }
    match day % 10 {
        1 => "st",
        2 => "nd",
        3 => "rd",
        _ => "th",
    }
}
