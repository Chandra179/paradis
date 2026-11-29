import { useEffect, useState, type FormEvent } from "react"
import { useSearchParams } from "react-router-dom"

import { getDiscovery, importDiscovery, type DiscoveryFormat, type DiscoveryReceipt } from "@/api/discovery"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"

const inputClass = "w-full rounded-md border bg-background px-3 py-2 text-sm"

export function DiscoveryPage() {
  const [params, setParams] = useSearchParams()
  const requestedReceipt = params.get("receipt")
  const [receipt, setReceipt] = useState<DiscoveryReceipt | null>(null)
  const [parent, setParent] = useState("")
  const [content, setContent] = useState("")
  const [format, setFormat] = useState<DiscoveryFormat>("html")
  const [paths, setPaths] = useState("/")
  const [budget, setBudget] = useState(50)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!requestedReceipt) return
    let canceled = false
    getDiscovery(requestedReceipt)
      .then((stored) => { if (!canceled) setReceipt(stored) })
      .catch((failure: unknown) => {
        if (!canceled) setError(failure instanceof Error ? failure.message : "Could not open discovery receipt")
      })
    return () => { canceled = true }
  }, [requestedReceipt])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      const origin = new URL(parent).origin
      const saved = await importDiscovery(parent, format, content, {
        source_id: origin,
        origin,
        allowed_paths: paths.split(/\s+/).filter(Boolean),
        permitted_modes: ["http_get"],
        max_requests: budget,
        crawl_delay_seconds: 0,
      })
      setReceipt(saved)
      setParams({ receipt: saved.attempt_id }, { replace: true })
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Discovery failed")
    } finally {
      setSubmitting(false)
    }
  }

  const scan = receipt?.discovery

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-3xl font-semibold tracking-tight">Link discovery</h1>
        <p className="text-sm text-muted-foreground">Inspect links in a saved HTML page or sitemap against a source policy. This scan makes zero network requests.</p>
      </div>
      <Card>
        <CardHeader><CardTitle>Scan a snapshot</CardTitle></CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={submit}>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block space-y-1 text-sm">
                <span>Parent URL</span>
                <input className={inputClass} onChange={(event) => setParent(event.target.value)} placeholder="https://example.org/docs/index.html" required type="url" value={parent} />
              </label>
              <label className="block space-y-1 text-sm">
                <span>Snapshot format</span>
                <select className={inputClass} onChange={(event) => setFormat(event.target.value === "sitemap" ? "sitemap" : "html")} value={format}>
                  <option value="html">HTML page</option>
                  <option value="sitemap">XML sitemap</option>
                </select>
              </label>
              <label className="block space-y-1 text-sm">
                <span>Allowed path prefixes</span>
                <input className={inputClass} onChange={(event) => setPaths(event.target.value)} placeholder="/docs /sitemap.xml" required value={paths} />
              </label>
              <label className="block space-y-1 text-sm">
                <span>Maximum eligible targets</span>
                <input className={inputClass} max={500} min={0} onChange={(event) => setBudget(Number(event.target.value))} required type="number" value={budget} />
              </label>
            </div>
            <label className="block space-y-1 text-sm">
              <span>Snapshot content</span>
              <textarea className={inputClass + " min-h-36 font-mono"} onChange={(event) => setContent(event.target.value)} required value={content} />
            </label>
            <Button disabled={submitting} type="submit">{submitting ? "Scanning…" : "Scan links"}</Button>
          </form>
          {error ? <p className="mt-3 text-sm text-destructive" role="alert">{error}</p> : null}
        </CardContent>
      </Card>
      {receipt ? (
        <Card>
          <CardHeader><CardTitle>Discovery receipt</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <p className="break-all text-xs text-muted-foreground">{receipt.attempt_id}</p>
            <p className="text-sm">{receipt.disposition}{receipt.reason ? ` · ${receipt.reason.replaceAll("_", " ")}` : ""}</p>
            {scan ? (
              <>
                <p className="break-all text-sm">{scan.parent_url}</p>
                <p className="text-sm">{scan.targets.filter((target) => target.eligible).length} eligible of {scan.targets.length} inspected{scan.truncated ? " · scan limit reached" : ""}</p>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="text-muted-foreground"><tr><th className="py-2 pr-3">Position</th><th className="pr-3">Destination</th><th>Decision</th></tr></thead>
                    <tbody>
                      {scan.targets.map((target) => (
                        <tr className="border-t" key={target.position}>
                          <td className="py-2 pr-3">{target.position}</td>
                          <td className="max-w-96 break-all pr-3">{target.url ?? "Withheld"}{target.kind === "sitemap" ? " · sitemap" : ""}</td>
                          <td>{target.reason?.replaceAll("_", " ") ?? "Eligible under registry"}{target.duplicate_of ? ` of ${target.duplicate_of}` : ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : null}
          </CardContent>
        </Card>
      ) : null}
    </div>
  )
}
