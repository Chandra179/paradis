//! Declared reporting revisions and aggregation of explicitly selected candidates.

use std::collections::{BTreeMap, BTreeSet};

use extraction::{CandidateValue, QUANTITY_COMPARISON_VERSION};
use serde::{Deserialize, Serialize};
use sqlx::{FromRow, SqliteConnection};

use crate::error::AppError;

use super::documents::{EvidenceAssessment, VerifiedSelection};

/// Stable reporting identity shared by an original and its known copies.
#[derive(Debug, Deserialize, Serialize, PartialEq, Eq, FromRow)]
#[serde(deny_unknown_fields)]
pub struct ReportingRevision {
    /// Upstream reporting lineage shared across updates and copies.
    pub lineage_id: String,
    /// Revision shared across copies of the same report, including edited reprints.
    pub revision_id: String,
    /// Previous revision in this lineage that this report corrects.
    pub supersedes_revision_id: Option<String>,
}

/// A declared revision's status as of the review or inspection.
#[derive(Debug, Deserialize, Serialize, FromRow)]
pub struct ReportingStatus {
    /// Declared revision identity and predecessor.
    #[serde(flatten)]
    #[sqlx(flatten)]
    pub revision: ReportingRevision,
    /// Whether a newer revision explicitly supersedes this one.
    pub historical: bool,
}

/// Selected current candidate values grouped by their declared support.
#[derive(Debug, Deserialize, Serialize)]
pub struct LineageReview {
    /// Values with at least one current, unambiguous reporting lineage.
    pub current_values: Vec<ValueSupport>,
    /// Lineages with different selected current values, excluded from support.
    pub conflicting_lineage_ids: Vec<String>,
    /// Count of distinct supporting candidates with no declared lineage.
    pub unknown_lineage_count: usize,
    /// Version of the quantity comparison applied to selected evidence.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub quantity_comparison_version: Option<String>,
}

/// One typed value and the distinct declared lineages that reported it.
#[derive(Debug, Deserialize, Serialize)]
pub struct ValueSupport {
    /// Comparison value, normalized for supported quantities.
    pub value: CandidateValue,
    /// Each contributing lineage appears once.
    pub lineage_ids: Vec<String>,
    /// Each group contributes one support. Members are linked by shared exact content.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub support_groups: Option<Vec<Vec<String>>>,
}

pub(super) async fn status(
    conn: &mut SqliteConnection,
    document_id: &str,
) -> Result<Option<ReportingStatus>, AppError> {
    Ok(sqlx::query_as(
        "SELECT r.lineage_id, r.revision_id, r.supersedes_revision_id, EXISTS (\
            SELECT 1 FROM reporting_revisions newer \
            WHERE newer.lineage_id = r.lineage_id AND newer.supersedes_revision_id = r.revision_id\
         ) AS historical \
         FROM document_reporting d JOIN reporting_revisions r USING (lineage_id, revision_id) \
         WHERE d.document_version_id = ?",
    )
    .bind(document_id)
    .fetch_optional(conn)
    .await?)
}

impl ReportingRevision {
    pub(super) fn validate(&self) -> Result<(), AppError> {
        if [
            Some(&self.lineage_id),
            Some(&self.revision_id),
            self.supersedes_revision_id.as_ref(),
        ]
        .into_iter()
        .flatten()
        .any(|value| {
            value.is_empty()
                || value.len() > 128
                || value.trim() != value
                || value.chars().any(char::is_control)
        }) {
            return Err(AppError::BadRequest(
                "reporting IDs must be 1 to 128 bytes without surrounding whitespace or control characters",
            ));
        }
        if self.supersedes_revision_id.as_ref() == Some(&self.revision_id) {
            return Err(AppError::BadRequest("a revision cannot supersede itself"));
        }
        Ok(())
    }

    pub(super) async fn attach(
        &self,
        conn: &mut SqliteConnection,
        document_id: &str,
    ) -> Result<(), AppError> {
        if let Some(attached) = status(conn, document_id).await? {
            if attached.revision == *self {
                return Ok(());
            }
            return Err(AppError::BadRequest(
                "document already has a different reporting revision",
            ));
        }

        let existing: Option<ReportingRevision> = sqlx::query_as(
            "SELECT lineage_id, revision_id, supersedes_revision_id FROM reporting_revisions \
             WHERE lineage_id = ? AND revision_id = ?",
        )
        .bind(&self.lineage_id)
        .bind(&self.revision_id)
        .fetch_optional(&mut *conn)
        .await?;

        if let Some(existing) = existing {
            if existing != *self {
                return Err(AppError::BadRequest(
                    "reporting revision already has a different predecessor",
                ));
            }
        } else {
            if let Some(previous) = &self.supersedes_revision_id {
                let exists: bool = sqlx::query_scalar(
                    "SELECT EXISTS (SELECT 1 FROM reporting_revisions WHERE lineage_id = ? AND revision_id = ?)",
                )
                .bind(&self.lineage_id)
                .bind(previous)
                .fetch_one(&mut *conn)
                .await?;
                if !exists {
                    return Err(AppError::BadRequest(
                        "predecessor revision must already exist in the same reporting lineage",
                    ));
                }
            }
            sqlx::query(
                "INSERT INTO reporting_revisions (lineage_id, revision_id, supersedes_revision_id) VALUES (?, ?, ?)",
            )
            .bind(&self.lineage_id)
            .bind(&self.revision_id)
            .bind(&self.supersedes_revision_id)
            .execute(&mut *conn)
            .await?;
        }
        sqlx::query(
            "INSERT INTO document_reporting (document_version_id, lineage_id, revision_id) VALUES (?, ?, ?)",
        )
        .bind(document_id)
        .bind(&self.lineage_id)
        .bind(&self.revision_id)
        .execute(conn)
        .await?;
        Ok(())
    }
}

pub(super) fn summarize(selections: &[VerifiedSelection]) -> LineageReview {
    let mut by_lineage: BTreeMap<&str, BTreeMap<_, Vec<&VerifiedSelection>>> = BTreeMap::new();
    let mut unknown = BTreeSet::new();
    let mut compares_quantities = false;
    for item in selections {
        if item.assessment.unwrap_or_default() != EvidenceAssessment::Supports {
            continue;
        }
        let Some(candidate) = &item.candidate else {
            continue;
        };
        compares_quantities |= matches!(
            candidate.value,
            CandidateValue::Quantity { .. } | CandidateValue::QuantityRange { .. }
        );
        match &item.reporting {
            Some(status) if !status.historical => {
                by_lineage
                    .entry(&status.revision.lineage_id)
                    .or_default()
                    .entry(candidate.value.comparison_value())
                    .or_default()
                    .push(item);
            }
            Some(_) => {}
            None => {
                unknown.insert((
                    &item.document_version_id,
                    item.start_byte,
                    item.end_byte,
                    &candidate.value,
                ));
            }
        }
    }

    let mut by_value: BTreeMap<_, Vec<_>> = BTreeMap::new();
    let mut conflicting_lineage_ids = Vec::new();
    for (lineage_id, values) in by_lineage {
        if values.len() > 1 {
            conflicting_lineage_ids.push(lineage_id.to_owned());
        } else if let Some((value, items)) = values.into_iter().next() {
            by_value.entry(value).or_default().push((lineage_id, items));
        }
    }
    LineageReview {
        current_values: by_value
            .into_iter()
            .map(|(value, lineages)| ValueSupport {
                value: value.into_owned(),
                lineage_ids: lineages.iter().map(|(id, _)| (*id).to_owned()).collect(),
                support_groups: Some(group_support(&lineages)),
            })
            .collect(),
        conflicting_lineage_ids,
        unknown_lineage_count: unknown.len(),
        quantity_comparison_version: compares_quantities
            .then(|| QUANTITY_COMPARISON_VERSION.to_owned()),
    }
}

fn group_support(lineages: &[(&str, Vec<&VerifiedSelection>)]) -> Vec<Vec<String>> {
    let mut parents: Vec<_> = (0..lineages.len()).collect();
    let mut first_match = BTreeMap::new();
    for (index, (_, selections)) in lineages.iter().enumerate() {
        for hashes in selections
            .iter()
            .filter_map(|selection| selection.content_hashes.as_ref())
        {
            for key in [
                (false, &hashes.payload_sha256),
                (true, &hashes.normalized_text_sha256),
            ] {
                let previous = *first_match.entry(key).or_insert(index);
                let left = root(&mut parents, previous);
                let right = root(&mut parents, index);
                parents[left.max(right)] = left.min(right);
            }
        }
    }
    let mut groups = BTreeMap::<_, Vec<_>>::new();
    for (index, (id, _)) in lineages.iter().enumerate() {
        groups
            .entry(root(&mut parents, index))
            .or_default()
            .push((*id).to_owned());
    }
    groups.into_values().collect()
}

fn root(parents: &mut [usize], mut index: usize) -> usize {
    while parents[index] != index {
        parents[index] = parents[parents[index]];
        index = parents[index];
    }
    index
}

#[cfg(test)]
mod tests {
    use super::group_support;
    use crate::routes::documents::{ReviewContentHashes, VerifiedSelection};

    #[test]
    fn groups_shared_payloads_and_normalized_content_without_mixing_hash_kinds() {
        fn selection(payload: &str, text: &str) -> VerifiedSelection {
            VerifiedSelection {
                document_version_id: String::new(),
                source_id: String::new(),
                quote: String::new(),
                start_byte: 0,
                end_byte: 0,
                assessment: None,
                candidate: None,
                reporting: None,
                content_hashes: Some(ReviewContentHashes {
                    payload_sha256: payload.to_owned(),
                    normalized_text_sha256: text.to_owned(),
                }),
            }
        }

        let first = selection("a", "b");
        let bridge = selection("a", "c");
        let copy = selection("d", "c");
        let independent = selection("b", "e");
        assert_eq!(
            group_support(&[
                ("first", vec![&first]),
                ("bridge", vec![&bridge]),
                ("copy", vec![&copy]),
                ("independent", vec![&independent]),
            ]),
            [vec!["first", "bridge", "copy"], vec!["independent"]]
        );
    }
}
