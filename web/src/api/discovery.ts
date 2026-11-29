import { apiRequest } from "./client"

export type DiscoveryFormat = "html" | "sitemap"

type DiscoveryPolicy = {
  source_id: string
  origin: string
  allowed_paths: string[]
  permitted_modes: ["http_get"]
  max_requests: number
  crawl_delay_seconds: number
}

export type DiscoveryReceipt = {
  attempt_id: string
  format: DiscoveryFormat
  disposition: "accepted" | "restricted" | "skipped"
  reason: string | null
  snapshot_sha256: string | null
  registry_sha256: string
  discovery: {
    source_id: string
    parent_url: string
    registry_version: number
    truncated: boolean
    targets: Array<{
      position: number
      kind: "page" | "sitemap"
      url: string | null
      lastmod: string | null
      eligible: boolean
      reason: string | null
      duplicate_of: number | null
    }>
  } | null
}

export function importDiscovery(
  parent_url: string,
  format: DiscoveryFormat,
  content: string,
  policy: DiscoveryPolicy,
) {
  return apiRequest<DiscoveryReceipt>("/discovery/imports", {
    method: "POST",
    body: JSON.stringify({ parent_url, format, content, registry: { schema_version: 1, sources: [policy] } }),
  })
}

export function getDiscovery(id: string) {
  return apiRequest<DiscoveryReceipt>(`/discovery/imports/${encodeURIComponent(id)}`)
}
