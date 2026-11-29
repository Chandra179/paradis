import { useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"

import {
  extractDocument,
  getDocument,
  getFeedImport,
  importFeed,
  importHackerNews,
  listAttempts,
  listDocuments,
  listReviews,
  runReview,
  type AttemptSummary,
  type CandidateValue,
  type DocumentDetail,
  type DocumentSummary,
  type EvidenceAssessment,
  type FeedImport,
  type HackerNewsChannel,
  type ReviewResponse,
  type ReviewSelection,
  type StoredCandidate,
} from "@/api/extraction"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"

const utf8Encoder = new TextEncoder()
const utf8Decoder = new TextDecoder()
const expiredReason = "retention_expired"

type TextSegment = {
  text: string
  role: "plain" | "match" | "subject" | "predicate" | "object"
}

type QueuedSelection = ReviewSelection & {
  key: string
  source_id: string
  retain_until_unix?: number
  assessment: EvidenceAssessment
}

const evidenceAssessments: Record<EvidenceAssessment, string> = {
  supports: "Supports the reported value",
  different_subject: "Different subject",
  insufficient_context: "Insufficient context",
}

function expiredAttempt(attempt: AttemptSummary): AttemptSummary {
  return {
    ...attempt, disposition: "skipped", reason: expiredReason, document_version_id: null,
    page_screening: null, metadata: null, metadata_only: true,
  }
}

function deadlineLabel(unixSeconds: number) {
  return new Date(unixSeconds * 1000).toLocaleString()
}

type SnapshotFormat = "html" | "html_body" | "text" | "feed"

const hackerNewsChannels = [
  ["rss", "Import Hacker News RSS titles"],
  ["api", "Import Hacker News API titles"],
  ["page", "Import Hacker News front-page titles"],
] as const satisfies ReadonlyArray<readonly [HackerNewsChannel, string]>

function candidateKey(documentId: string, candidate: StoredCandidate) {
  return JSON.stringify([documentId, candidate.start_byte, candidate.quote, candidate.extractor_version, candidate.rule_id])
}

function formatValue(value: CandidateValue) {
  switch (value.kind) {
    case "date":
      return value.iso_date
    case "quantity":
      return value.unit === "%" ? `${value.value}%` : `${value.value} ${value.unit}`
    case "quantity_range": {
      const currency = /^(US\s*\$|[$£€])/i.exec(value.unit)?.[0]
      if (currency) {
        return `${currency}${value.lower}–${currency}${value.upper}${value.unit.slice(currency.length)}`
      }
      return value.unit === "%" ? `${value.lower}%–${value.upper}%` : `${value.lower}–${value.upper} ${value.unit}`
    }
    case "relationship":
      return `${value.subject} ${value.predicate} ${value.object}`
  }
}

const reportingFields = [
  ["lineage_id", "Reporting lineage ID"],
  ["revision_id", "Reporting revision ID"],
  ["supersedes_revision_id", "Previous revision ID (for a correction)"],
] as const

function buildHighlightedSegments(
  text: string,
  candidate: StoredCandidate,
): TextSegment[] {
  const bytes = utf8Encoder.encode(text)
  const clamp = (pos: number) => Math.max(0, Math.min(pos, bytes.length))
  const decode = (start: number, end: number) =>
    utf8Decoder.decode(bytes.slice(start, end))

  const args = candidate.argument_evidence
  if (args) {
    const spans = [
      {
        start: clamp(args.subject.start_byte),
        end: clamp(args.subject.end_byte),
        role: "subject" as const,
      },
      {
        start: clamp(args.predicate.start_byte),
        end: clamp(args.predicate.end_byte),
        role: "predicate" as const,
      },
      {
        start: clamp(args.object.start_byte),
        end: clamp(args.object.end_byte),
        role: "object" as const,
      },
    ].sort((a, b) => a.start - b.start)

    const segments: TextSegment[] = []
    let cursor = 0
    for (const span of spans) {
      if (span.start > cursor) {
        segments.push({ text: decode(cursor, span.start), role: "plain" })
      }
      if (span.end > span.start) {
        segments.push({ text: decode(span.start, span.end), role: span.role })
      }
      cursor = Math.max(cursor, span.end)
    }
    if (cursor < bytes.length) {
      segments.push({ text: decode(cursor, bytes.length), role: "plain" })
    }
    return segments
  }

  const start = clamp(candidate.start_byte)
  const end = Math.max(start, clamp(candidate.end_byte))
  return [
    { text: decode(0, start), role: "plain" },
    { text: decode(start, end), role: "match" },
    { text: decode(end, bytes.length), role: "plain" },
  ]
}

const roleHighlightClass: Record<Exclude<TextSegment["role"], "plain">, string> = {
  match: "rounded bg-yellow-300/80 px-0.5 text-foreground",
  subject: "rounded bg-sky-200 px-0.5 text-foreground",
  predicate: "rounded bg-amber-200 px-0.5 text-foreground",
  object: "rounded bg-emerald-200 px-0.5 text-foreground",
}

const dispositionBadgeClass: Record<AttemptSummary["disposition"], string> = {
  accepted: "bg-emerald-100 text-emerald-900",
  skipped: "bg-slate-200 text-slate-800",
  uncertain: "bg-amber-100 text-amber-900",
  restricted: "bg-red-100 text-red-900",
  deferred: "bg-amber-100 text-amber-900",
}

export function DocumentsPage() {
  const [sourceId, setSourceId] = useState("sample-article")
  const [format, setFormat] = useState<SnapshotFormat>("html")
  const [content, setContent] = useState(
    "<main><p>Northwind Labs announced the new wing on 2026-11-27. The gallery is located in the west wing and holds 30 kg.</p></main>",
  )
  const [metadataOnly, setMetadataOnly] = useState(false)
  const [retainUntil, setRetainUntil] = useState("")
  const [feedBase, setFeedBase] = useState("")
  const [titleOnly, setTitleOnly] = useState(false)
  const [feedImport, setFeedImport] = useState<FeedImport | null>(null)
  const [capturing, setCapturing] = useState<HackerNewsChannel | null>(null)
  const [reporting, setReporting] = useState({
    lineage_id: "",
    revision_id: "",
    supersedes_revision_id: "",
  })
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastAttempt, setLastAttempt] = useState<AttemptSummary | null>(null)

  const [attempts, setAttempts] = useState<AttemptSummary[]>([])
  const [documents, setDocuments] = useState<DocumentSummary[]>([])
  const [selectedDoc, setSelectedDoc] = useState<DocumentDetail | null>(null)
  const [selectedCandidate, setSelectedCandidate] =
    useState<StoredCandidate | null>(null)

  const [reviewQuestion, setReviewQuestion] = useState(
    "Verify selected claims across sources",
  )
  const [reviewQueue, setReviewQueue] = useState<QueuedSelection[]>([])
  const [reviews, setReviews] = useState<ReviewResponse[]>([])
  const [reviewing, setReviewing] = useState(false)

  async function refreshAll() {
    try {
      const [docs, attemptRows, reviewRows] = await Promise.all([
        listDocuments(),
        listAttempts(),
        listReviews(),
      ])
      setDocuments(docs)
      setAttempts(attemptRows)
      setReviews(reviewRows)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load data")
    }
  }

  useEffect(() => {
    let cancelled = false
    Promise.all([listDocuments(), listAttempts(), listReviews()])
      .then(([docs, attemptRows, reviewRows]) => {
        if (!cancelled) {
          setDocuments(docs)
          setAttempts(attemptRows)
          setReviews(reviewRows)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load data")
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const nextExpiry = Math.min(
    selectedDoc?.retain_until_unix ?? Infinity,
    feedImport?.reason === expiredReason ? Infinity : feedImport?.retain_until_unix ?? Infinity,
    lastAttempt?.reason === expiredReason ? Infinity : lastAttempt?.retain_until_unix ?? Infinity,
    documents.reduce((time, item) => Math.min(time, item.retain_until_unix ?? Infinity), Infinity),
    ...attempts.filter((item) => item.reason !== expiredReason).map((item) => item.retain_until_unix ?? Infinity),
    ...reviews.filter((item) => !item.retention_expired).map((item) => item.retain_until_unix ?? Infinity),
    ...reviewQueue.map((item) => item.retain_until_unix ?? Infinity),
  )

  useEffect(() => {
    if (!Number.isFinite(nextExpiry)) return
    let timer: ReturnType<typeof setTimeout>
    function expireVisibleEvidence() {
      const remaining = nextExpiry * 1000 - Date.now()
      if (remaining > 0) {
        timer = setTimeout(expireVisibleEvidence, Math.min(remaining, 2_147_000_000))
        return
      }
      const now = Date.now() / 1000
      const expired = (item: { retain_until_unix?: number }) =>
        item.retain_until_unix !== undefined && item.retain_until_unix <= now
      setSelectedDoc((item) => item && expired(item) ? null : item)
      setDocuments((items) => items.filter((item) => !expired(item)))
      setReviewQueue((items) => items.filter((item) => !expired(item)))
      setAttempts((items) => items.map((item) => expired(item) ? expiredAttempt(item) : item))
      setLastAttempt((item) => item && expired(item) ? expiredAttempt(item) : item)
      setFeedImport((item) => item && expired(item) ? {
        ...item, disposition: "skipped", reason: expiredReason, entries: [], pagination: [],
      } : item)
      setReviews((items) => items.map((item) => expired(item) ? {
        ...item, question: "", total_verified: 0, tallies: {}, lineage_review: null,
        verified: [], unresolved: [], retention_expired: true,
      } : item))
    }
    timer = setTimeout(expireVisibleEvidence, Math.max(0, Math.min(nextExpiry * 1000 - Date.now(), 2_147_000_000)))
    return () => clearTimeout(timer)
  }, [nextExpiry])

  async function handleExtract(event: React.FormEvent) {
    event.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const deadline = retainUntil ? new Date(retainUntil).toISOString() : undefined
      if (format === "feed") {
        const receipt = await importFeed({
          source_id: sourceId,
          content,
          base_url: feedBase.trim() || undefined,
          retention: metadataOnly ? "metadata_only" : titleOnly ? "title_only" : "fields",
          retain_until: deadline,
        })
        setFeedImport(receipt)
        setLastAttempt(null)
        await refreshAll()
        return
      }
      const reportingRevision = {
        lineage_id: reporting.lineage_id.trim(),
        revision_id: reporting.revision_id.trim(),
        supersedes_revision_id: reporting.supersedes_revision_id.trim() || null,
      }
      const response = await extractDocument({
        source_id: sourceId,
        format,
        content,
        metadata_only: metadataOnly,
        retain_until: deadline,
        reporting: !metadataOnly && Object.values(reportingRevision).some(Boolean)
          ? reportingRevision
          : undefined,
      })
      setFeedImport(null)
      setLastAttempt(response.attempt)
      if (response.document) {
        setSelectedDoc(response.document)
        setSelectedCandidate(response.document.candidates[0] ?? null)
      }
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Extraction failed")
    } finally {
      setSubmitting(false)
    }
  }

  async function handleSelectFeedImport(id: string) {
    setError(null)
    try {
      setFeedImport(await getFeedImport(id))
      setLastAttempt(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load feed import")
    }
  }

  async function handleHackerNewsImport(channel: HackerNewsChannel) {
    setError(null)
    setCapturing(channel)
    try {
      setFeedImport(await importHackerNews(channel))
      setLastAttempt(null)
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Hacker News import failed")
    } finally {
      setCapturing(null)
    }
  }

  async function handleSelectDoc(id: string, evidence?: ReviewResponse["verified"][number]) {
    setError(null)
    try {
      const detail = await getDocument(id)
      const selected = evidence
        ? detail.candidates.find((candidate) =>
            candidate.start_byte === evidence.start_byte && candidate.quote === evidence.quote &&
            (!evidence.candidate || (candidate.extractor_version === evidence.candidate.method.extractor_version &&
              candidate.rule_id === evidence.candidate.method.rule_id)),
          )
        : detail.candidates[0]
      setSelectedDoc(detail)
      setSelectedCandidate(selected ?? null)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load document")
    }
  }

  function handleToggleQueue(cand: StoredCandidate) {
    if (!selectedDoc) return
    const key = candidateKey(selectedDoc.id, cand)
    setReviewQueue((prev) =>
      prev.some((item) => item.key === key)
        ? prev.filter((item) => item.key !== key)
        : [
            ...prev,
            {
              key,
              source_id: selectedDoc.source_id,
              retain_until_unix: selectedDoc.retain_until_unix,
              document_version_id: selectedDoc.id,
              quote: cand.quote,
              start_byte: cand.start_byte,
              assessment: "supports",
              method: { extractor_version: cand.extractor_version, rule_id: cand.rule_id },
            },
          ],
    )
  }

  async function handleRunQueuedReview(event: React.FormEvent) {
    event.preventDefault()
    if (reviewQueue.length === 0) return
    setReviewing(true)
    setError(null)
    try {
      await runReview({
        question: reviewQuestion,
        selections: reviewQueue.map((item) => ({
          document_version_id: item.document_version_id,
          quote: item.quote,
          start_byte: item.start_byte,
          method: item.method,
          assessment: item.assessment,
        })),
      })
      setReviewQueue([])
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Review failed")
    } finally {
      setReviewing(false)
    }
  }

  const highlightedSegments = useMemo(() => {
    if (!selectedDoc || !selectedCandidate) return null
    return buildHighlightedSegments(selectedDoc.normalized_text, selectedCandidate)
  }, [selectedDoc, selectedCandidate])

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">
          Evidence Extraction &amp; Review
        </h1>
        <p className="text-muted-foreground">
          Submit saved UTF-8 HTML or text snapshots to inspect screening
          dispositions, publisher metadata, UTF-8 byte-offset spans, and
          cross-source review tallies.
        </p>
      </div>

      {error ? (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          {error}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Submit Snapshot</CardTitle>
            <CardDescription>
              Parses saved input locally without outbound network fetches.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form className="space-y-4" onSubmit={handleExtract}>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className="space-y-1 text-sm">
                  <span className="font-medium">Source ID</span>
                  <input
                    className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                    onChange={(e) => setSourceId(e.target.value)}
                    required
                    value={sourceId}
                  />
                </label>
                <label className="space-y-1 text-sm">
                  <span className="font-medium">Format</span>
                  <select
                    className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                    onChange={(e) =>
                      setFormat(e.target.value as SnapshotFormat)
                    }
                    value={format}
                  >
                    <option value="html">HTML (screened + legible)</option>
                    <option value="html_body">HTML body (unpruned)</option>
                    <option value="text">Plain text</option>
                    <option value="feed">Saved RSS or Atom</option>
                  </select>
                </label>
              </div>

              <label className="block space-y-1 text-sm">
                <span className="font-medium">Snapshot Content</span>
                <textarea
                  className="min-h-36 w-full rounded-md border bg-background p-3 font-mono text-xs"
                  onChange={(e) => setContent(e.target.value)}
                  required
                  value={content}
                />
              </label>

              <label className="block space-y-1 text-sm">
                <span className="font-medium">Retain until (optional, local time)</span>
                <input
                  className="block rounded-md border bg-background px-3 py-2 text-sm"
                  onChange={(event) => setRetainUntil(event.target.value)}
                  step={1}
                  type="datetime-local"
                  value={retainUntil}
                />
              </label>

              <label className="flex items-center gap-2 text-sm">
                <input
                  checked={metadataOnly}
                  onChange={(e) => setMetadataOnly(e.target.checked)}
                  type="checkbox"
                />
                <span>Metadata-only retention (withhold text and quotes)</span>
              </label>

              {format === "feed" ? (
                <div className="space-y-2 text-sm">
                  <label className="block space-y-1">
                    <span className="font-medium">Feed base URL (optional)</span>
                    <input
                      className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                      onChange={(event) => setFeedBase(event.target.value)}
                      type="url"
                      value={feedBase}
                    />
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      checked={titleOnly}
                      disabled={metadataOnly}
                      onChange={(event) => setTitleOnly(event.target.checked)}
                      type="checkbox"
                    />
                    Keep only titles and item IDs
                  </label>
                </div>
              ) : <details className="rounded-md border p-3 text-sm">
                <summary className="cursor-pointer font-medium">Reporting provenance (optional)</summary>
                <p className="my-2 text-xs text-muted-foreground">
                  Use the same lineage and revision IDs for known copies. For a
                  correction, give it a new revision ID and enter the previous revision ID.
                </p>
                <fieldset className="grid gap-2" disabled={metadataOnly}>
                  {reportingFields.map(([field, label]) => (
                    <label className="space-y-1" key={field}>
                      <span>{label}</span>
                      <input
                        className="w-full rounded-md border bg-background px-3 py-2 text-sm disabled:opacity-50"
                        onChange={(event) => setReporting({ ...reporting, [field]: event.target.value })}
                        value={reporting[field]}
                      />
                    </label>
                  ))}
                </fieldset>
              </details>}

              <Button disabled={submitting || capturing !== null} type="submit">
                {submitting ? "Extracting..." : "Extract & Store"}
              </Button>
            </form>

            <div className="mt-3 flex flex-wrap gap-2">
              {hackerNewsChannels.map(([channel, label]) => (
                <Button
                  disabled={submitting || capturing !== null}
                  key={channel}
                  onClick={() => void handleHackerNewsImport(channel)}
                  type="button"
                  variant="outline"
                >
                  {capturing === channel ? "Importing…" : label}
                </Button>
              ))}
            </div>
            {capturing && capturing !== "api" ? (
              <p className="mt-2 text-xs text-muted-foreground" role="status">
                A fresh robots check can add at least 30 seconds before acquisition.
              </p>
            ) : null}

            {lastAttempt ? (
              <div className="mt-4 space-y-1 rounded-md border bg-muted/40 p-3 text-xs">
                <div>
                  <span className="font-semibold">Last Attempt:</span>{" "}
                  {lastAttempt.disposition}
                  {lastAttempt.reason ? ` (${lastAttempt.reason})` : ""}
                </div>
                {lastAttempt.page_screening ? (
                  <div>
                    <span className="font-semibold">Screening signals:</span>{" "}
                    {lastAttempt.page_screening.signals.join(", ") || "none"}
                  </div>
                ) : null}
              </div>
            ) : null}
            {feedImport ? (
              <div className="mt-4 space-y-2 rounded-md border bg-muted/40 p-3 text-sm">
                <p className="font-medium">{feedImport.acquisition ? "Live import" : "Feed import"} · {feedImport.source_id}</p>
                <p>{feedImport.disposition}{feedImport.reason ? ` (${feedImport.reason})` : ""} · {feedImport.entries_seen} entries{feedImport.entries_truncated ? " · partial capture" : ""}</p>
                {feedImport.retain_until_unix ? (
                  <p className="text-xs text-muted-foreground">Retention deadline {deadlineLabel(feedImport.retain_until_unix)}</p>
                ) : null}
                {feedImport.acquisition ? (
                  <details className="text-xs">
                    <summary className="cursor-pointer font-medium">Acquisition details</summary>
                    <p className="break-all font-mono">Receipt {feedImport.attempt_id}</p>
                    {feedImport.acquisition.robots ? (
                      <p>Robots {feedImport.acquisition.robots.allowed ? "allows this path" : "disallows this path"} · {feedImport.acquisition.robots.crawl_delay_seconds}s request interval</p>
                    ) : null}
                    <ul className="space-y-1 break-all">
                      {feedImport.acquisition.requests.map((request) => (
                        <li key={request.url}>{request.url} · {request.status ?? request.disposition}{request.reason ? ` · ${request.reason}` : ""}{request.retry_after_seconds === null ? "" : ` · retry after ${Math.ceil(request.retry_after_seconds)}s`}</li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                {feedImport.pagination.length ? (
                  <p className="break-all text-muted-foreground">
                    Pagination {feedImport.pagination.map((link) => link.url ?? link.reason).join(", ")}
                  </p>
                ) : null}
                <ul className="max-h-64 space-y-3 overflow-y-auto">
                  {feedImport.entries.map((entry) => (
                    <li className="space-y-1 border-t pt-2" key={entry.position}>
                      <p className="break-all font-medium">{entry.item_id ?? `Entry ${entry.position}`}</p>
                      {entry.title_locator ? <p className="break-all font-mono text-xs text-muted-foreground">{entry.title_locator}</p> : null}
                      {entry.published_at ? <p>Published {entry.published_at}</p> : null}
                      {entry.updated_at ? <p>Updated {entry.updated_at}</p> : null}
                      {entry.fields.map((field) => (
                        <button
                          className="mr-3 underline"
                          key={field.locator}
                          onClick={() => void handleSelectDoc(field.document_version_id)}
                          type="button"
                        >
                          {field.locator} · {field.candidates_stored} candidates{field.candidates_truncated ? " (limited)" : ""}
                        </button>
                      ))}
                      {entry.fields_omitted.length ? <p>Import limit reached before {entry.fields_omitted.join(", ")}</p> : null}
                      {entry.links.length ? (
                        <ul className="break-all text-muted-foreground">
                          {entry.links.map((link, index) => (
                            <li key={index}>{link.relation} · {link.url ?? link.reason}</li>
                          ))}
                        </ul>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Stored Document Versions ({documents.length})</CardTitle>
            <CardDescription>
              Select a version to inspect normalized text, metadata, and candidates.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {documents.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No retained documents yet.
              </p>
            ) : (
              <div className="max-h-80 space-y-2 overflow-y-auto">
                {documents.map((doc) => (
                  <button
                    className={`w-full rounded-md border p-3 text-left text-sm transition-colors hover:bg-accent ${
                      selectedDoc?.id === doc.id ? "border-primary bg-accent" : ""
                    }`}
                    key={doc.id}
                    onClick={() => void handleSelectDoc(doc.id)}
                    type="button"
                  >
                    <div className="flex items-center justify-between font-medium">
                      <span>{doc.source_id}</span>
                      <span className="text-xs text-muted-foreground">
                        {doc.candidate_count} candidates
                      </span>
                    </div>
                    <div className="mt-1 truncate font-mono text-xs text-muted-foreground">
                      {doc.normalizer_version} · {doc.id.slice(0, 16)}…
                    </div>
                  </button>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {selectedDoc ? (
        <Card>
          <CardHeader>
            <CardTitle>{selectedDoc.source_id}</CardTitle>
            <CardDescription className="font-mono text-xs">
              version {selectedDoc.id} · {selectedDoc.normalizer_version}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-6">
            {selectedDoc.feed_locations.length ? (
              <details className="text-sm">
                <summary className="cursor-pointer font-medium">Saved feed captures</summary>
                <ul className="mt-2 space-y-1">
                  {selectedDoc.feed_locations.map((location) => (
                    <li key={`${location.attempt_id}:${location.entry_position}:${location.locator}`}>
                      <button
                        className="text-primary underline"
                        onClick={() => void handleSelectFeedImport(location.attempt_id)}
                        type="button"
                      >
                        Entry {location.entry_position} · {location.locator} · {location.attempt_id.slice(0, 8)}
                      </button>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
            {selectedDoc.retain_until_unix ? (
              <p className="text-sm text-muted-foreground">Retained until {deadlineLabel(selectedDoc.retain_until_unix)}</p>
            ) : null}
            <p className="text-sm text-muted-foreground">
              {selectedDoc.reporting
                ? `${selectedDoc.reporting.historical ? "Historical" : "Current"} reporting revision ${selectedDoc.reporting.revision_id} in lineage ${selectedDoc.reporting.lineage_id}`
                : "Reporting lineage unknown"}
              {selectedDoc.reporting?.supersedes_revision_id
                ? ` · supersedes ${selectedDoc.reporting.supersedes_revision_id}`
                : ""}
            </p>
            {selectedDoc.metadata ? (
              <div className="rounded-md border bg-muted/30 p-3 text-xs space-y-1">
                <div className="font-semibold">Publisher Metadata</div>
                <div className="flex flex-wrap gap-x-6 gap-y-1 text-muted-foreground">
                  {selectedDoc.metadata.title ? (
                    <span>
                      <strong className="text-foreground">Title:</strong>{" "}
                      {selectedDoc.metadata.title} ({selectedDoc.metadata.title_origin})
                    </span>
                  ) : null}
                  {selectedDoc.metadata.published_at ? (
                    <span>
                      <strong className="text-foreground">Published:</strong>{" "}
                      {selectedDoc.metadata.published_at} (
                      {selectedDoc.metadata.published_origin})
                    </span>
                  ) : null}
                  {selectedDoc.metadata.authors?.length ? (
                    <span>
                      <strong className="text-foreground">Authors:</strong>{" "}
                      {selectedDoc.metadata.authors.join(", ")}
                    </span>
                  ) : null}
                </div>
                {selectedDoc.metadata.disagreements?.length ? (
                  <div className="pt-1 text-amber-800">
                    <strong>Metadata disagreements:</strong>{" "}
                    {selectedDoc.metadata.disagreements
                      .map(
                        (d) =>
                          `${d.field}: ${d.primary_origin}="${d.primary_value}" vs ${d.secondary_origin}="${d.secondary_value}"`,
                      )
                      .join("; ")}
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="grid gap-6 lg:grid-cols-2">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold">Normalized Text</h2>
                  {selectedCandidate?.argument_evidence ? (
                    <div className="flex gap-2 text-[11px]">
                      <span className="rounded bg-sky-200 px-1.5 py-0.5">
                        Subject
                      </span>
                      <span className="rounded bg-amber-200 px-1.5 py-0.5">
                        Predicate
                      </span>
                      <span className="rounded bg-emerald-200 px-1.5 py-0.5">
                        Object
                      </span>
                    </div>
                  ) : null}
                </div>
                <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md border bg-muted/30 p-3 text-xs leading-relaxed">
                  {highlightedSegments
                    ? highlightedSegments.map((seg, idx) =>
                        seg.role === "plain" ? (
                          <span key={idx}>{seg.text}</span>
                        ) : (
                          <mark className={roleHighlightClass[seg.role]} key={idx}>
                            {seg.text}
                          </mark>
                        ),
                      )
                    : selectedDoc.normalized_text}
                </pre>
              </div>

              <div className="space-y-3">
                <h2 className="text-sm font-semibold">
                  Candidates ({selectedDoc.candidates.length})
                </h2>
                <div className="max-h-96 space-y-2 overflow-y-auto">
                  {selectedDoc.candidates.map((cand) => {
                    const queueKey = candidateKey(selectedDoc.id, cand)
                    const isQueued = reviewQueue.some((item) => item.key === queueKey)
                    return (
                      <div
                        className={`space-y-1.5 rounded-md border p-3 text-xs ${
                          selectedCandidate?.id === cand.id
                            ? "border-primary bg-accent/50"
                            : ""
                        }`}
                        key={cand.id}
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-semibold uppercase tracking-wide">
                            {cand.kind} · {cand.rule_id}
                          </span>
                          <span className="font-mono text-muted-foreground">
                            [{cand.start_byte}..{cand.end_byte}]
                          </span>
                        </div>
                        <div className="font-mono text-muted-foreground">
                          {JSON.stringify(cand.value)}
                        </div>
                        <div className="text-muted-foreground">{cand.extractor_version}</div>
                        <div className="flex flex-wrap gap-2 pt-1">
                          <Button
                            onClick={() => setSelectedCandidate(cand)}
                            size="sm"
                            type="button"
                            variant="outline"
                          >
                            Highlight span
                          </Button>
                          <Button
                            onClick={() => handleToggleQueue(cand)}
                            size="sm"
                            type="button"
                            variant={isQueued ? "default" : "secondary"}
                          >
                            {isQueued ? "Queued for review" : "Add to review"}
                          </Button>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>
              Claim Review &amp; Corroboration ({reviewQueue.length} queued)
            </CardTitle>
            <CardDescription>
              Verify selected candidates and see which reports support each current value.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form className="space-y-3" onSubmit={handleRunQueuedReview}>
              <label className="block space-y-1 text-sm">
                <span className="font-medium">Review Question</span>
                <input
                  className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                  onChange={(e) => setReviewQuestion(e.target.value)}
                  required
                  value={reviewQuestion}
                />
              </label>

              {reviewQueue.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  Select candidates above with &ldquo;Add to review&rdquo; to
                  verify them together.
                </p>
              ) : (
                <div className="max-h-40 space-y-1.5 overflow-y-auto">
                  {reviewQueue.map((item) => (
                    <div
                      className="flex flex-wrap items-center gap-2 rounded border px-2.5 py-1.5 text-xs"
                      key={item.key}
                    >
                      <span className="min-w-0 flex-1 truncate">
                        <strong>{item.source_id}:</strong> &ldquo;{item.quote}&rdquo;
                      </span>
                      <label>
                        <span className="sr-only">Assessment for {item.source_id}</span>
                        <select
                          className="rounded border bg-background px-1.5 py-1"
                          value={item.assessment}
                          onChange={(event) => {
                            const assessment = event.target.value as EvidenceAssessment
                            setReviewQueue((prev) => prev.map((queued) =>
                              queued.key === item.key ? { ...queued, assessment } : queued,
                            ))
                          }}
                        >
                          {Object.entries(evidenceAssessments).map(([value, label]) => (
                            <option key={value} value={value}>{label}</option>
                          ))}
                        </select>
                      </label>
                      <button
                        className="ml-2 text-muted-foreground hover:text-foreground"
                        onClick={() =>
                          setReviewQueue((prev) =>
                            prev.filter((q) => q.key !== item.key),
                          )
                        }
                        type="button"
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <Button
                disabled={reviewing || reviewQueue.length === 0}
                type="submit"
              >
                {reviewing ? "Verifying..." : "Verify & Save Review"}
              </Button>
            </form>

            {reviews.length > 0 ? (
              <div className="space-y-2 border-t pt-4">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Saved Reviews ({reviews.length})
                </h3>
                <div className="max-h-56 space-y-2 overflow-y-auto">
                  {reviews.map((rev) => (
                    <div className="rounded-md border p-2.5 text-xs space-y-1" key={rev.id}>
                      <div className="flex items-center justify-between font-medium">
                        <span>{rev.retention_expired ? "Evidence retention expired" : rev.question}</span>
                        <span className="text-muted-foreground">
                          {rev.total_verified} {rev.total_verified === 1 ? "quote" : "quotes"} verified
                        </span>
                      </div>
                      {rev.lineage_review ? (
                        <div className="space-y-1">
                          {rev.lineage_review.quantity_comparison_version && rev.lineage_review.current_values.some(({ value }) => value.kind === "quantity" || value.kind === "quantity_range") ? (
                            <p className="text-muted-foreground">Equivalent quantities share a common unit.</p>
                          ) : null}
                          {rev.lineage_review.current_values.length ? (
                            <ul className="space-y-1">
                              {rev.lineage_review.current_values.map(({ value, lineage_ids, support_groups }) => (
                                <li key={JSON.stringify(value)}>
                                  <strong>{formatValue(value)}</strong> · {support_groups
                                    ? `${support_groups.length} ${support_groups.length === 1 ? "supporting group" : "supporting groups"}`
                                    : `${lineage_ids.length} declared lineages (earlier review)`}
                                  <ul className="ml-3 mt-1 list-disc text-muted-foreground">
                                    {(support_groups ?? lineage_ids.map((id) => [id])).map((group) => (
                                      <li key={JSON.stringify(group)}>
                                        {group.join(", ")}{group.length > 1 ? " · matching content" : ""}
                                      </li>
                                    ))}
                                  </ul>
                                </li>
                              ))}
                            </ul>
                          ) : <p>Zero current values with declared support.</p>}
                          {rev.lineage_review.conflicting_lineage_ids.length ? (
                            <p>Conflicting lineages {rev.lineage_review.conflicting_lineage_ids.join(", ")}</p>
                          ) : null}
                          {rev.lineage_review.unknown_lineage_count > 0 ? (
                            <p>{rev.lineage_review.unknown_lineage_count} supporting candidates with unknown lineage</p>
                          ) : null}
                        </div>
                      ) : !rev.retention_expired ? (
                        <p className="text-muted-foreground">Sources per supporting quote {JSON.stringify(rev.tallies)}</p>
                      ) : null}
                      {rev.verified.length > 0 ? (
                        <details>
                          <summary className="cursor-pointer font-medium">Verified evidence</summary>
                          <ul className="mt-1 space-y-2">
                            {rev.verified.map((item, index) => (
                              <li key={`${item.document_version_id}:${item.start_byte}:${index}`}>
                                <button
                                  className="font-medium underline"
                                  onClick={() => void handleSelectDoc(item.document_version_id, item)}
                                  type="button"
                                >{item.source_id}</button>
                                {item.reporting?.historical ? " · historical" : ""}
                                {item.reporting ? ` · ${item.reporting.lineage_id}` : ""}
                                {!item.reporting ? " · lineage unknown" : ""}
                                {item.assessment ? ` · ${evidenceAssessments[item.assessment]}` : ""}
                                <blockquote>&ldquo;{item.quote}&rdquo; [{item.start_byte}–{item.end_byte}]</blockquote>
                              </li>
                            ))}
                          </ul>
                        </details>
                      ) : null}
                      {rev.unresolved.length > 0 ? (
                        <div className="text-destructive">
                          unresolved: {rev.unresolved.join("; ")}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Acquisition Attempts ({attempts.length})</CardTitle>
            <CardDescription>
              Audit log of snapshot imports and live acquisition attempts.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {attempts.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No acquisition attempts recorded yet.
              </p>
            ) : (
              <div className="max-h-96 space-y-2 overflow-y-auto">
                {attempts.map((attempt) => (
                  <div
                    className="rounded-md border p-3 text-xs space-y-1"
                    key={attempt.id}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium">
                        {attempt.source_id} ({attempt.format})
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 font-medium ${dispositionBadgeClass[attempt.disposition]}`}
                      >
                        {attempt.disposition}
                        {attempt.reason ? `: ${attempt.reason}` : ""}
                      </span>
                    </div>
                    {attempt.page_screening?.signals.length ? (
                      <div className="text-muted-foreground">
                        signals: {attempt.page_screening.signals.join(", ")}
                      </div>
                    ) : null}
                    {attempt.document_version_id ? (
                      <button
                        className="font-mono text-primary hover:underline"
                        onClick={() =>
                          void handleSelectDoc(attempt.document_version_id!)
                        }
                        type="button"
                      >
                        Inspect version {attempt.document_version_id.slice(0, 16)}…
                      </button>
                    ) : null}
                    {attempt.format === "feed" ? (
                      <button
                        className="font-medium text-primary hover:underline"
                        onClick={() => void handleSelectFeedImport(attempt.id)}
                        type="button"
                      >
                        Inspect feed import
                      </button>
                    ) : null}
                    {attempt.format === "discovery" ? (
                      <Link className="font-medium text-primary hover:underline" to={`/discovery?receipt=${attempt.id}`}>
                        Inspect discovery receipt
                      </Link>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
