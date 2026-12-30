import { useEffect, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import type { Prepared, RepositoryConfig, Send } from './repoApi'

type Item = {
  kind: 'dependency' | 'metadata' | 'module' | 'root' | 'identical'
  side: 'base' | 'target' | 'both'
  text: string
}

// The advisory request is independent of approval and of the model.
// An edit, expired preview or slow inspection cannot replace a newer warning.
export function RepoReadiness({
  config,
  prepared,
  send,
  openSetup,
}: {
  config: RepositoryConfig
  prepared: Prepared
  send: Send
  openSetup: () => void
}) {
  const [report, setReport] = useState<{ ticket: string; items: Item[] }>()
  const { ticket } = prepared
  useEffect(() => {
    const ctrl = new AbortController()
    void send<{ items: Item[] }>('setup', { ticket }, ctrl.signal).then(
      ({ items }) => {
        if (!ctrl.signal.aborted) setReport({ ticket, items })
      },
      () => {
        // Only show a positive clue. Missing advice never counts as a check.
        if (!ctrl.signal.aborted) setReport(undefined)
      },
    )
    return () => ctrl.abort()
  }, [ticket, send])
  if (!report?.items?.length || report.ticket !== ticket) return null
  const labels = { base: config.base_label, target: config.target_label, both: 'Both versions' }
  const same = report.items.every((r) => r.kind === 'identical')
  return (
    <details key={ticket} className="repo-disclosure repo-readiness">
      <summary>{same ? 'The indexed code is identical' : 'Check package setup before running'}</summary>
      <p>These clues come from source files. No project code has run for this preview.</p>
      {report.items.map(({ side, text }, i) => (
        <p key={i}>
          {config.target && <strong>{labels[side]} · </strong>}
          {text}
        </p>
      ))}
      <button type="button" className="link-btn" onClick={openSetup}>
        Review project setup <ArrowRight />
      </button>
    </details>
  )
}
