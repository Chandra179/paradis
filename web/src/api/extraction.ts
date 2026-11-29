import { apiRequest } from "./client"

export type EvidenceSpan = {
  document_version_id: string
  start_byte: number
  end_byte: number
  quote: string
}

export type ArgumentEvidence = {
  subject: EvidenceSpan
  predicate: EvidenceSpan
  object: EvidenceSpan
}

export type MetadataDisagreement = {
  field: string
  primary_origin: string
  primary_value: string
  secondary_origin: string
  secondary_value: string
}

export type DocumentMetadata = {
  title?: string
  title_origin?: string
  published_at?: string
  published_origin?: string
  modified_at?: string
  modified_origin?: string
  authors?: string[]
  author_origin?: string
  disagreements?: MetadataDisagreement[]
}

export type StoredCandidate = {
  id: string
  extractor_version: string
  rule_id: string
  kind: CandidateValue["kind"]
  value: Record<string, string>
  start_byte: number
  end_byte: number
  quote: string
  argument_evidence?: ArgumentEvidence | null
}

export type ReportingRevision = {
  lineage_id: string
  revision_id: string
  supersedes_revision_id?: string | null
}

type ReportingStatus = ReportingRevision & { historical: boolean }

export type CandidateValue =
  | { kind: "date"; iso_date: string }
  | { kind: "quantity"; value: string; unit: string }
  | { kind: "quantity_range"; lower: string; upper: string; unit: string }
  | { kind: "relationship"; subject: string; predicate: string; object: string }

type CandidateMethod = Pick<StoredCandidate, "extractor_version" | "rule_id">

export type DocumentSummary = {
  retain_until_unix?: number
  id: string
  source_id: string
  normalizer_version: string
  normalized_text_sha256: string
  created_at: string
  candidate_count: number
}

export type DocumentDetail = {
  retain_until_unix?: number
  id: string
  source_id: string
  normalizer_version: string
  payload_sha256: string
  normalized_text_sha256: string
  normalized_text: string
  created_at: string
  metadata?: DocumentMetadata | null
  reporting: ReportingStatus | null
  feed_locations: Array<{ attempt_id: string; entry_position: number; locator: string }>
  candidates: StoredCandidate[]
}

export type AttemptSummary = {
  retain_until_unix?: number
  id: string
  source_id: string
  format: string
  disposition: "accepted" | "skipped" | "uncertain" | "restricted" | "deferred"
  reason: string | null
  document_version_id: string | null
  page_screening: { version: string; signals: string[] } | null
  metadata: DocumentMetadata | null
  metadata_only: boolean
  created_at: string
}

export type ExtractResponse = {
  attempt: AttemptSummary
  document: DocumentDetail | null
}

type FeedLink = { relation: string; url: string | null; reason: string | null }

export type FeedImport = {
  retain_until_unix?: number
  attempt_id: string
  source_id: string
  kind: "rss2" | "atom" | null
  disposition: "accepted" | "skipped" | "restricted" | "deferred"
  reason: string | null
  entries_seen: number
  entries_truncated: boolean
  pagination: FeedLink[]
  entries: Array<{
    position: number
    item_id: string | null
    item_id_locator?: string
    title_locator?: string
    published_at: string | null
    updated_at: string | null
    links: FeedLink[]
    fields: Array<{
      locator: "title" | "summary" | "content"
      document_version_id: string
      candidates_stored: number
      candidates_truncated: boolean
    }>
    fields_omitted: string[]
  }>
  acquisition?: {
    policy: string
    robots: { allowed: boolean; crawl_delay_seconds: number } | null
    requests: Array<{ url: string; status: number | null; disposition: string; reason: string | null; retry_after_seconds: number | null }>
  }
}

export type EvidenceAssessment = "supports" | "different_subject" | "insufficient_context"

export type ReviewSelection = {
  document_version_id: string
  quote: string
  start_byte?: number
  method?: CandidateMethod
  assessment?: EvidenceAssessment
}

export type ReviewResponse = {
  retain_until_unix?: number
  retention_expired: boolean
  id: string
  question: string
  total_verified: number
  tallies: Record<string, number>
  lineage_review: {
    current_values: Array<{ value: CandidateValue; lineage_ids: string[]; support_groups?: string[][] }>
    conflicting_lineage_ids: string[]
    unknown_lineage_count: number
    quantity_comparison_version?: string
  } | null
  verified: Array<{
    document_version_id: string
    source_id: string
    quote: string
    start_byte: number
    end_byte: number
    assessment?: EvidenceAssessment
    candidate?: {
      value: CandidateValue
      method: CandidateMethod
      argument_evidence: ArgumentEvidence | null
    }
    reporting?: ReportingStatus
  }>
  unresolved: string[]
  created_at: string
}

export function extractDocument(payload: {
  source_id: string
  format: "html" | "html_body" | "text"
  content: string
  metadata_only: boolean
  retain_until?: string
  reporting?: ReportingRevision
}) {
  return apiRequest<ExtractResponse>("/documents/extract", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function listAttempts() {
  return apiRequest<AttemptSummary[]>("/attempts")
}

export function importFeed(payload: {
  source_id: string
  content: string
  base_url?: string
  retention: "fields" | "title_only" | "metadata_only"
  retain_until?: string
}) {
  return apiRequest<FeedImport>("/feeds/imports", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}

export function getFeedImport(id: string) {
  return apiRequest<FeedImport>(`/feeds/imports/${encodeURIComponent(id)}`)
}

export type HackerNewsChannel = "rss" | "api" | "page"

export function importHackerNews(channel: HackerNewsChannel) {
  return apiRequest<FeedImport>(`/feeds/imports/hacker-news/${channel}`, { method: "POST", body: "{}" })
}

export function listDocuments() {
  return apiRequest<DocumentSummary[]>("/documents")
}

export function getDocument(id: string) {
  return apiRequest<DocumentDetail>(`/documents/${encodeURIComponent(id)}`)
}

export function listReviews() {
  return apiRequest<ReviewResponse[]>("/reviews")
}

export function runReview(payload: {
  question: string
  selections: ReviewSelection[]
}) {
  return apiRequest<ReviewResponse>("/reviews", {
    method: "POST",
    body: JSON.stringify(payload),
  })
}
