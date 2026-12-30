import { useEffect, useState } from 'react'
import { ArrowRight, ChevronRight, Download, Github } from 'lucide-react'
import { api, download } from './api'
import { cls, Dialog, errorMessage, External, Loading, niceDate, Notice, pretty } from './ui'
import type { ComposerSeed, FieldGroup, FieldMode, FieldReport, FieldStudyData } from './types'

const link = (r: FieldReport) => 'https://github.com/pallets/click/issues/' + r.number
const models: Record<FieldMode, string> = {
  guard: 'Evidence check',
  local: 'Local classifier',
  rules: 'Keyword rules',
}
const keys = Object.keys(models) as FieldMode[]
const label = (s: string) => (s === 'unsupported' || s === 'clarify' ? pretty(s) : s)
const proposed = (s: string) => s !== 'unsupported' && s !== 'clarify'

export function FieldStudy({ compose }: { compose: (s: ComposerSeed) => void }) {
  const [data, setData] = useState<FieldStudyData>()
  const [error, setError] = useState('')
  const [cohort, setCohort] = useState<FieldGroup>('all')
  const [mode, setMode] = useState<FieldMode>('local')
  const [focus, setFocus] = useState<FieldReport>()
  const [filter, setFilter] = useState('all')
  useEffect(() => {
    api
      .field()
      .then(setData)
      .catch((e) => setError(errorMessage(e)))
  }, [])
  if (error) return <Notice error>{error}</Notice>
  if (!data) return <Loading>Opening the field study</Loading>
  const overlaps = new Set(Object.values(data.overlap).flat())
  const group = data.summary[cohort]
  const predicted = (r: FieldReport) => data.predictions[String(r.number)][mode]
  const right = (r: FieldReport) => (r.probe_id ? predicted(r) === r.probe_id : !proposed(predicted(r)))
  const rows = data.labels.filter(
    (r) =>
      (cohort === 'all' || overlaps.has(r.number) === (cohort === 'prior_issue_ids')) &&
      (filter === 'all' ||
        (filter === 'eligible' && r.probe_id) ||
        (filter === 'proposed' && proposed(predicted(r))) ||
        (filter === 'miss' && !right(r))),
  )
  return (
    <div className="results-stack">
      <div className="study-intro">
        <p>
          How often would a supported test help on actual reports? This snapshot uses 50 closed Click issues
          tagged “parsing”. Only the title, body and package name went to the planners. This evaluated the
          curated tests. See <a href="#/benchmarks/coverage">example coverage</a> for the newer workflow.
        </p>
        <button
          className="btn"
          onClick={() =>
            download('click-field-study.json', JSON.stringify(data, null, 2), 'application/json')
          }
        >
          <Download />
          Study data
        </button>
      </div>
      <article className="panel scoring">
        <div className="panel-head">
          <h2>
            <Github />
            Catalog coverage
          </h2>
          <select
            value={cohort}
            onChange={(e) => {
              setCohort(e.target.value as FieldGroup)
              setFilter('all')
            }}
            aria-label="Issue group"
          >
            <option value="all">All issue IDs</option>
            <option value="other_issue_ids">New issue IDs</option>
            <option value="prior_issue_ids">Prior issue IDs</option>
          </select>
        </div>
        <div className="field-summary">
          <strong>
            {group.scope.ready} / {group.reports}
          </strong>
          <p>
            reports fit a check in the library. {group.scope.unsupported} were outside scope.{' '}
            {group.scope.clarify} needed more context.
          </p>
        </div>
        <div className="score-grid">
          {keys.map((k) => {
            const m = group.routes[k]
            return (
              <button key={k} aria-pressed={mode === k} onClick={() => setMode(k)}>
                <h3>{models[k]}</h3>
                <strong>
                  {m.matched} / {group.reports}
                </strong>
                <small>Correct proposals</small>
                <div className="meter" aria-hidden="true">
                  <span style={{ width: (m.matched / group.reports) * 100 + '%' }} />
                </div>
                <span>
                  {m.false_positive} outside scope · {m.abstained} held back
                </span>
              </button>
            )
          })}
        </div>
        <p className="paired-score">
          This measures the choice of operation. It does not score input values, release advice or human
          review time.
        </p>
      </article>
      <details className="methodology panel">
        <summary>
          How were reports selected?
          <ChevronRight />
        </summary>
        <div className="prose">
          <p>
            The sample was selected by creation date from closed parsing issues opened in 2025 and 2026. It
            includes enhancement requests. The project recorded a snapshot on{' '}
            {niceDate(data.request.fetched_at)}. GitHub content can change.
          </p>
          <p>
            {overlaps.size} issue IDs also appear in the planning studies. Five of the eight supported reports
            concern the same optional-value behavior. Among the other 29 IDs, just one was eligible, also for
            that behavior.
          </p>
          <p>
            Scope labels were assigned before predictions for this audit. They were not independently
            confirmed by maintainers. This is a descriptive sample of one repository, not an estimate of
            coverage across all Python issues.
          </p>
          <p>
            The archive contains issue numbers, text fingerprints, reasons and predictions. Opening an
            original issue or importing it again requires network access.
          </p>
        </div>
      </details>
      <article className="panel case-list">
        <div className="panel-head">
          <h2>{models[mode]}</h2>
          <select
            value={filter}
            aria-label="Filter field results"
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="all">All reports</option>
            <option value="eligible">Supported</option>
            <option value="proposed">Test proposed</option>
            <option value="miss">Routing misses</option>
          </select>
        </div>
        <div className="bench-header">
          <span>Issue and scope</span>
          <span>Planner choice</span>
          <span>Routing</span>
        </div>
        {rows.map((r) => (
          <button key={r.number} className="bench-row" onClick={() => setFocus(r)}>
            <span>
              <strong>
                Click {'#' + r.number} · {label(r.probe_id ?? r.status)}
              </strong>
              <small>{r.reason}</small>
            </span>
            <code>{label(predicted(r))}</code>
            <span className={cls('tag', right(r) ? 'pass' : 'fail')}>
              {right(r) ? (r.probe_id ? 'Matched' : 'Held back') : 'Miss'}
            </span>
            <ChevronRight />
          </button>
        ))}
        {!rows.length && <p className="empty">No matching reports in this group.</p>}
      </article>
      {focus && (
        <Dialog
          title={'Click #' + focus.number}
          kicker={overlaps.has(focus.number) ? 'Prior issue ID' : 'New issue ID'}
          onClose={() => setFocus(undefined)}
        >
          <div className="dialog-body stack">
            <div>
              <h3>{label(focus.probe_id ?? focus.status)}</h3>
              <p>{focus.reason}</p>
            </div>
            <div className="arm-results">
              {keys.map((k) => (
                <div className="flex-between" key={k}>
                  <span>{models[k]}</span>
                  <code>{label(data.predictions[String(focus.number)][k])}</code>
                </div>
              ))}
            </div>
            <p className="muted">
              SHA-256 of normalized text
              <br />
              <code>{focus.text_sha256}</code>
            </p>
            <External href={link(focus)}>Original issue</External>
          </div>
          <div className="dialog-actions">
            <button
              className="btn primary"
              onClick={() => {
                setFocus(undefined)
                compose({ githubUrl: link(focus), fromStudy: true })
              }}
            >
              Open in importer
              <ArrowRight />
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
