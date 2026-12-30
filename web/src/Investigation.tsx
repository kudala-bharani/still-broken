import { useState } from 'react'
import {
  Activity,
  Braces,
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  FileCode2,
  GitBranch,
  Github,
  Layers2,
  MessageSquareText,
  Pencil,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import { api, disputed, draftFor, getSelection, runTitle, testLabel } from './api'
import type { ComposerSeed, EditRun, Investigation, Review, Studio } from './types'
import {
  cls,
  CopyButton,
  DecisionIcon,
  External,
  errorMessage,
  Loading,
  ms,
  niceDate,
  Notice,
  pretty,
  sourceLabel,
  Status,
} from './ui'
import { Trend } from './Trend'
import { excludedFromLog, feedbackReasons, inputEdits, scopeFor, scopeQuestion } from './review'
import { FitReview } from './FitReview'
import { RelatedTests } from './RelatedTests'
import { MatrixPanel } from './Matrix'
import { TestDialog } from './TestDialog'

function findingText(run: Investigation) {
  const { decision: d, matrix: m } = run.evidence
  if (run.evidence.scope_status) {
    // Withhold advice without hiding independent limits of the experiment.
    if (d.reported && !d.versions.some((v) => v.version === d.reported))
      return `Reported release not tested (${d.reported}). ${d.detail}`
    if (d.versions.some((v) => v.status === 'error'))
      return 'Some checks failed to run or had a failing control. ' + d.detail
    const lastFailure = d.versions.findIndex((v) => v.version === d.last_failure)
    const tail = d.versions.slice(lastFailure + 1)
    if (lastFailure >= 0 && tail.length && tail.every((v) => v.status === 'pass' && !v.eligible))
      return `No eligible upgrade verified for Python ${d.target_python}. ${d.detail}`
    return d.detail
  }
  if (!d.candidate || !d.last_failure) return d.detail
  const last = d.versions.findIndex((v) => v.version === d.last_failure)
  const current = d.versions[last]
  if (!current) return d.detail
  const first = d.versions.findIndex((v) => v.version === d.candidate)
  const excluded = m.releases.filter((r) =>
    d.versions.slice(last + 1, first).some((v) => v.version === r.version),
  )
  const context =
    current.status === 'partial' &&
    current.failed.every((k) => k.startsWith('update-')) &&
    current.passed.every((k) => k.startsWith('filter-'))
      ? `Filtering passed on ${current.version}, but updates still failed.`
      : current.status === 'partial'
        ? `${current.failed.length} of ${current.failed.length + current.passed.length} checks still failed on ${current.version}.`
        : `The selected check failed on ${current.version}.`
  if (excluded.length === 1 && excluded[0].yanked)
    return `${context} ${excluded[0].version} passed but was yanked, making ${d.candidate} the first eligible pass we tested after that failure.`
  return `${context} ${d.candidate} was the first eligible release tested after that failure where all checks passed.`
}

function Finding({ run, studio, update }: { run: Investigation; studio: Studio; update: EditRun }) {
  const { decision: d, matrix } = run.evidence
  const pending =
    run.approval === 'pending' &&
    run.evidence.scope_status === 'needs_review' &&
    !run.plan?.fit_review &&
    run.review?.verdict !== 'gap'
  const probe = studio.catalog.find((p) => p.id === matrix.probe_id)!
  const report = [run.report.title, run.report.body, ...(run.report.linked ?? []).map((r) => r.body)]
    .filter(Boolean)
    .join('\n\n')
  return (
    <section className="finding">
      <div className="finding-text">
        <span className="finding-label">
          <Sparkles />
          {pending ? 'Review before sharing advice' : 'Investigation result'}
        </span>
        <h2 aria-live="polite">
          <DecisionIcon decision={d} />
          {pending ? 'Does this test match the report?' : d.heading}
        </h2>
        {pending ? (
          <>
            <p>{run.evidence.scope}</p>
            <p className="fit-exclusion">{scopeFor(probe)}</p>
            <p>
              {d.reported ? (
                <>
                  Check that the failure was on{' '}
                  <b>
                    {matrix.package} {d.reported}
                  </b>
                  .
                </>
              ) : (
                <>No reported release is selected. If the report names one, add it in Edit plan first.</>
              )}
            </p>
            <details className="fit-source">
              <summary>
                Compare with the report <ChevronRight />
              </summary>
              <div className="plain-text" role="region" aria-label="Report and linked examples" tabIndex={0}>
                {report}
              </div>
              <code>
                {Object.entries(matrix.params)
                  .map(([key, value]) => key + '=' + JSON.stringify(value))
                  .join(' · ')}
              </code>
            </details>
            <div className="fit-actions">
              <button className="btn primary" onClick={() => update({ approval: 'confirmed' })}>
                Confirm match <Check />
              </button>
              <CopyButton label="Copy question" text={scopeQuestion(probe)} />
            </div>
          </>
        ) : (
          <>
            <p>{findingText(run)}</p>
            {run.evidence.scope && !run.example && <p className="finding-scope">{run.evidence.scope}</p>}
            {run.approval === 'confirmed' && d.candidate && (
              <p className="approval-note">
                Match confirmed ·{' '}
                <button className="link-btn" onClick={() => update({ approval: 'pending' })}>
                  Undo confirmation
                </button>
              </p>
            )}
          </>
        )}
      </div>
      <div className="chart">
        <div className="chart-caption">Symptom checks passed</div>
        <Trend decision={d} />
      </div>
    </section>
  )
}

export function Reply({ run, update }: { run: Investigation; update: EditRun }) {
  const [edit, setEdit] = useState(false)
  // A personal upgrade draft must not become the follow-up after a scope warning.
  const slot = run.evidence.scope_status ? 'followup' : 'reply'
  const text = run[slot] ?? draftFor(run)
  return (
    <article className="panel reply">
      <div className="panel-head">
        <h2>
          <MessageSquareText />
          Suggested reply
        </h2>
        <div className="actions">
          {edit && run[slot] !== undefined && (
            <button
              className="icon-btn"
              title="Reset draft"
              aria-label="Reset draft"
              onClick={() => update({ [slot]: undefined })}
            >
              <RotateCcw />
            </button>
          )}
          <button
            className="icon-btn"
            title={edit ? 'Done editing' : 'Edit draft'}
            aria-label={edit ? 'Done editing' : 'Edit draft'}
            onClick={() => setEdit(!edit)}
          >
            {edit ? <Check /> : <Pencil />}
          </button>
          <CopyButton label="Copy reply" text={text} />
        </div>
      </div>
      {edit ? (
        <textarea
          autoFocus
          className="reply-editor"
          aria-label="Edit reply"
          maxLength={8000}
          value={text}
          onChange={(e) => update({ [slot]: e.target.value })}
        />
      ) : (
        <p className="reply-text">{text || 'The draft is empty. Edit to write a reply.'}</p>
      )}
      <div className="footnote">Draft only. Nothing is posted to GitHub.</div>
    </article>
  )
}

function Notes({ run, update }: { run: Investigation; update: EditRun }) {
  const { decision: d, matrix: m } = run.evidence
  const changed = Array.from(new Set(d.transitions.map((t) => t.after)))
  function rate(value: Investigation['feedback']) {
    const feedback = run.feedback === value ? undefined : value
    const elapsed = run.resultsAt ? Math.max(0, Date.now() - run.resultsAt) : undefined
    update({
      feedback,
      reviewMs: run.reviewMs ?? elapsed,
      reason: feedback === 'needs-work' ? run.reason : undefined,
    })
  }
  return (
    <article className="panel notes">
      <div className="panel-head">
        <h2>
          <GitBranch />
          Release notes
        </h2>
      </div>
      <div className="note-list">
        {m.releases.map((r) => {
          const changes = d.transitions.filter((t) => t.after === r.version)
          const warning = d.warnings.find((w) => w.version === r.version)
          const n = r.checks.filter((c) => c.kind === 'symptom' && c.status === 'fail').length
          let text = ''
          if (warning) text = warning.message.replace(r.version + ' was yanked. ', 'Yanked. ')
          else if (r.version === d.candidate) text = 'First eligible passing release after the failure.'
          else if (changed.includes(r.version))
            text =
              changes.length === 1
                ? `${changes[0].label} now ${changes[0].to_status === 'pass' ? 'passes' : 'fails'}.`
                : `${changes.length} checks changed. ${n ? n + ' still failing.' : 'All checks pass.'}`
          else if (r.version === d.last_failure || r.version === m.releases[0].version)
            text = n ? `${n} symptom check${n === 1 ? '' : 's'} failed.` : 'All checks passed.'
          if (!text) return null
          return (
            <div key={r.version}>
              <i className={cls('dot', warning ? 'partial' : r.status)} />
              <div>
                <External href={r.url}>{r.version}</External>
                <p>{text}</p>
              </div>
            </div>
          )
        })}
        {d.warnings
          .filter((w) => !w.version)
          .map((w) => (
            <p key={w.kind}>{w.message}</p>
          ))}
        {run.example === 'jsonpath-fields' && m.probe_id === 'jsonpath-nonmapping' && (
          <div className="related-change">
            <i className="dot neutral" />
            <div>
              <External href="https://github.com/jsonpath-ng/jsonpath-ng/pull/259">
                Related pull request #259
              </External>
              <p>Shown for context after testing.</p>
            </div>
          </div>
        )}
      </div>
      <div className="feedback">
        <span>
          {run.feedback
            ? excludedFromLog(run)
              ? 'Excluded from review log'
              : 'Rating recorded'
            : 'Was this useful?'}
        </span>
        {(['accepted', 'needs-work'] as const).map((v, i) => {
          const Icon = i === 0 ? ThumbsUp : ThumbsDown
          return (
            <button
              className="icon-btn"
              key={v}
              aria-label={i ? 'Needs work' : 'Useful'}
              aria-pressed={run.feedback === v}
              onClick={() => rate(v)}
            >
              <Icon />
            </button>
          )
        })}
      </div>
      {run.feedback === 'needs-work' && (
        <label className="reason">
          What needs work?
          <select
            value={run.reason ?? ''}
            onChange={(e) => update({ reason: (e.target.value || undefined) as Investigation['reason'] })}
          >
            <option value="">Choose a reason (optional)</option>
            {Object.entries(feedbackReasons).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      )}
    </article>
  )
}

export function ReviewBox({
  review,
  busy,
  onReview,
  engine,
  error,
  sharedRules,
}: {
  review?: Review
  sharedRules?: boolean
  busy: boolean
  onReview: () => void
  engine: string
  error?: string
}) {
  return (
    <div className="review-box">
      <div className="flex-between">
        <h3>
          <ShieldCheck />{' '}
          {review
            ? { covered: 'Plans agree', gap: 'Plans differ', unclear: 'Needs a closer look' }[review.verdict]
            : 'Plan cross-check'}
        </h3>
        <button className="btn" disabled={busy} onClick={onReview}>
          {busy ? <Loading>Checking</Loading> : review ? 'Check again' : 'Cross-check'}
        </button>
      </div>
      {review ? (
        <>
          <p>
            {review.summary} {review.question}
          </p>
          {review.excerpt && <blockquote>{review.excerpt}</blockquote>}
          <small>
            {review.engine} · {ms(review.duration_ms)} · shared input parser
          </small>
        </>
      ) : (
        <p>
          {sharedRules ? (
            'Compare with keyword rules alone. Evidence check uses these rules too.'
          ) : (
            <>Ask {engine} to choose a test from the report. Both planners use the same input parser.</>
          )}
        </p>
      )}
      {error && <Notice error>{error}</Notice>}
    </div>
  )
}

function Original({ run }: { run: Investigation }) {
  const r = run.report
  return (
    <article className="panel source-report">
      <div className="panel-head">
        <h2>
          <Github />
          Report
        </h2>
        {r.url && <External href={r.url}>View source</External>}
      </div>
      {r.origin === 'benchmark' && (
        <div className="footnote">Study example · excluded from the review log.</div>
      )}
      {r.edited && r.url && (
        <div className="footnote">
          Edited in this investigation. The source link opens the original report.
        </div>
      )}
      {run.example && (
        <div className="footnote">
          Editable summary of a public {r.kind === 'pull' ? 'pull request' : 'issue'}.
        </div>
      )}
      <p className="plain-text">
        {run.replay || r.origin === 'replay'
          ? 'Reconstructed from a saved evidence file. The original issue text is excluded from this format.'
          : r.body || r.title || 'This test was configured directly from the library.'}
      </p>
      {r.linked?.map((l) => (
        <div className="linked-report" key={l.url}>
          <External href={l.url!}>Linked issue {'#' + l.number}</External>
          <h3>{l.title}</h3>
          <p className="plain-text">{l.body}</p>
        </div>
      ))}
    </article>
  )
}

function Model({
  run,
  update,
  studio,
  edit,
}: {
  run: Investigation
  update: EditRun
  studio: Studio
  edit: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const {
    plan: p,
    evidence: { matrix: m },
  } = run
  const edits = inputEdits(run)
  const changed = p && (!edits || edits.test || edits.inputs || edits.reported_version)
  const engine =
    p?.mode === 'local' || p?.mode === 'guard' || p?.mode === 'claim'
      ? studio.planner.modes.find((i) => i.id === 'device')?.available
        ? 'Apple Foundation Models'
        : 'the keyword baseline'
      : 'the local classifier'
  async function compare() {
    setError(undefined)
    setBusy(true)
    try {
      const review = await api.review(run.report, p?.mode ?? 'local', m.probe_id, m.params)
      update({ review })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="model-view">
      <div className="stack">
        <Original run={run} />
        {p && <RelatedTests project={studio.project} report={run.report} initial={m.package} />}
      </div>
      <article className="panel plan-info stack">
        <div className="panel-head">
          <h2>
            <Sparkles />
            {p?.engine ?? 'Manual selection'}
          </h2>
          <button className="link-btn" onClick={edit}>
            <Pencil />
            Edit plan
          </button>
        </div>
        <div>
          <h3>{testLabel(run)}</h3>
          <p>{run.evidence.scope ?? studio.catalog.find((i) => i.id === m.probe_id)?.description}</p>
        </div>
        {changed && (
          <Notice>The plan changed during review. The excerpts below explain the original suggestion.</Notice>
        )}
        {p && (
          <>
            <FitReview plan={p} studio={studio} />
            <div>
              <h4>Evidence from the report</h4>
              {p.evidence.length ? (
                p.evidence.map((s, i) => <blockquote key={i}>{s}</blockquote>)
              ) : (
                <p>{p.explanation}</p>
              )}
            </div>
            <div>
              <h4>Selection details</h4>
              <dl className="pairs">
                <dt>Model</dt>
                <dd>{p.model}</dd>
                {p.signals.map((s) => (
                  <div className="pair-row" key={s.name}>
                    <dt>{s.name}</dt>
                    <dd>{s.value}</dd>
                  </div>
                ))}
                <dt>Analysis time</dt>
                <dd>{ms(p.duration_ms)}</dd>
                {p.usage.input_tokens != null && (
                  <>
                    <dt>Token usage</dt>
                    <dd>
                      {p.usage.input_tokens} in / {p.usage.output_tokens ?? '–'} out
                    </dd>
                  </>
                )}
              </dl>
            </div>
          </>
        )}
        <div>
          <h4>Test inputs</h4>
          <dl className="pairs">
            {Object.entries(m.params).map(([k, v]) => (
              <div className="pair-row" key={k}>
                <dt>{pretty(k)}</dt>
                <dd>
                  <code>{String(v)}</code>
                  <small>
                    {p?.params[k] === v ? (p?.parameter_sources[k] ? 'From report' : 'Default') : 'Manual'}
                  </small>
                </dd>
              </div>
            ))}
          </dl>
        </div>
        {p && (
          <ReviewBox
            sharedRules={(p.mode === 'guard' || p.mode === 'claim') && engine === 'the keyword baseline'}
            review={run.review}
            onReview={compare}
            engine={engine}
            error={error}
            busy={busy}
          />
        )}
      </article>
    </div>
  )
}

function Execution({ run, showTest }: { run: Investigation; showTest: () => void }) {
  const { evidence: e, plan: p } = run,
    m = e.matrix
  return (
    <section className="panel execution">
      <div className="panel-head">
        <h2>
          <Activity />
          Execution record
        </h2>
        <button className="link-btn" onClick={showTest}>
          <FileCode2 />
          View test
        </button>
      </div>
      <div className="trace">
        <div>
          <i>1</i>
          <div>
            <h3>{p ? p.engine : run.replay ? 'Replay from file' : 'Manual test'}</h3>
            <p>{p?.explanation || testLabel(run)}</p>
          </div>
          {p && <span>{ms(p.duration_ms)}</span>}
        </div>
        <div>
          <i>2</i>
          <div>
            <h3>Validate inputs</h3>
            <p>Only the reviewed test and its bounded parameters entered the runner.</p>
            <code>{JSON.stringify(m.params)}</code>
          </div>
        </div>
        <div>
          <i>3</i>
          <div>
            <h3>Compare {m.releases.length} releases</h3>
            <p>
              The runner checks each wheel against a pinned SHA-256 digest before loading it in a separate
              Python process.
            </p>
            {m.releases.map((r) => (
              <div className="worker" key={r.version}>
                <External href={r.url}>{r.version}</External>
                <span>{niceDate(r.published_at)}</span>
                <code title={r.sha256}>{r.sha256.slice(0, 10)}</code>
                <Status value={r.status} />
                <span>{ms(r.duration_ms)}</span>
              </div>
            ))}
            <small>Per-release times overlap because the workers run in parallel.</small>
          </div>
          <span>{ms(m.duration_ms)}</span>
        </div>
        <div>
          <i>4</i>
          <div>
            <h3>Apply release rules</h3>
            <p>
              {e.decision.detail} {e.decision.action}
            </p>
            {e.decision.warnings.map((w, i) => (
              <p key={i}>{w.message}</p>
            ))}
          </div>
        </div>
      </div>
      <div className="fingerprint">
        <div>
          <strong>Matrix fingerprint</strong>
          <code>{e.fingerprint}</code>
        </div>
        <CopyButton text={e.fingerprint} iconOnly label="Copy fingerprint" />
      </div>
      <p className="footnote">
        Export the JSON evidence and rerun it with <code>python -m stillbroken replay evidence.json</code>.
      </p>
    </section>
  )
}

export function InvestigationView({
  run,
  studio,
  update,
  compose,
}: {
  run: Investigation
  studio: Studio
  update: EditRun
  compose: (seed: ComposerSeed) => void
}) {
  const [tab, setTab] = useState('Results')
  const [test, setTest] = useState(false)
  const e = run.evidence,
    m = e.matrix
  const edits = inputEdits(run)
  const changed = run.plan && (!edits || edits.test || edits.inputs || edits.reported_version)
  const linkedExample =
    run.example && run.report.linked?.length ? studio.examples.find((r) => r.id === run.example) : undefined
  const diagnostics = e.decision.versions.some((r) => r.status === 'error')
  const edit = () =>
    compose({
      report: run.replay ? { ...run.report, origin: 'replay' } : run.report,
      plan: run.plan,
      review: run.review,
      selection: getSelection(run),
      example: run.example,
    })
  return (
    <>
      <header className="case-heading">
        <h1>{runTitle(run)}</h1>
        <div className="metadata">
          {run.report.url ? (
            <External href={run.report.url}>
              <Github />
              {sourceLabel(run.report)}
            </External>
          ) : (
            <span>
              <Braces />
              {m.package}
            </span>
          )}
          <i />
          <span>
            <span className="python-mark">Py</span>Python {m.python}
          </span>
          <i />
          <span title="Total release execution time">
            <Clock3 />
            {ms(m.duration_ms)}
          </span>
          {run.example && <span className="sample-chip">Example</span>}
          {run.report.edited && run.report.url && <span className="sample-chip">Edited</span>}
          {run.report.origin === 'benchmark' && <span className="sample-chip">Study example</span>}
          {run.plan && (
            <button className="model-link" onClick={() => setTab('Report & plan')}>
              <Sparkles />
              {run.plan.engine}
              <ChevronRight />
            </button>
          )}
        </div>
      </header>
      <nav className="tabs" aria-label="Investigation sections">
        {['Results', 'Report & plan', 'Run details'].map((name, i) => {
          const Icon = [Layers2, Sparkles, Activity][i]
          return (
            <button key={name} aria-current={tab === name ? 'page' : undefined} onClick={() => setTab(name)}>
              <Icon />
              {name}
            </button>
          )
        })}
        <button className="edit-tab" onClick={edit}>
          <Pencil />
          Edit plan
        </button>
      </nav>
      {tab === 'Results' ? (
        <div className="results-stack">
          {linkedExample && (
            <div className="linked-example">
              <span>
                This example uses the declaration from linked issue #{run.report.linked?.[0].number}.
              </span>
              <button
                className="link-btn"
                onClick={() => compose({ startExample: linkedExample, initialMode: 'local' })}
              >
                Start without linked context <ChevronRight />
              </button>
            </div>
          )}
          {run.replay && (
            <div
              className={cls('replay-note', run.replay.matches && !diagnostics ? 'match' : 'drift')}
              role="status"
            >
              <ShieldCheck />
              <div>
                <strong>
                  {run.replay.matches
                    ? diagnostics
                      ? 'Replay matched with errors'
                      : 'Replay matched'
                    : 'Replay differs'}
                </strong>
                <p>
                  {run.replay.matches
                    ? diagnostics
                      ? 'The same setup or control errors occurred. Review the failing releases before using this evidence.'
                      : 'The local observations and release decision match the saved run.'
                    : 'The observations, interpreter, or decision changed. Review these fresh results before using them.'}{' '}
                  Original fingerprint <code>{run.replay.original.slice(0, 12)}…</code>
                </p>
              </div>
            </div>
          )}
          {(changed || run.review?.verdict === 'gap') && (
            <Notice>
              <span>
                {changed ? 'The reviewed plan differs from the original proposal. ' : ''}
                {run.review?.verdict === 'gap' ? run.review.summary + ' ' : ''}The result covers only the
                selected checks.
              </span>
            </Notice>
          )}
          {disputed(run) && (
            <Notice>
              <span>
                Claim check disagreed with this plan. The measurements apply only to the selected tests.{' '}
                <button className="link-btn" onClick={() => setTab('Report & plan')}>
                  Review the disagreement <ChevronRight />
                </button>
              </span>
            </Notice>
          )}
          <Finding run={run} studio={studio} update={update} />
          <MatrixPanel matrix={m} decision={e.decision} showTest={() => setTest(true)} />
          <div className="bottom-grid">
            <Reply run={run} update={update} />
            <Notes run={run} update={update} />
          </div>
          <button className="how-btn" onClick={() => setTab('Report & plan')}>
            <CircleHelp />
            How was this test chosen?
            <ChevronRight />
          </button>
        </div>
      ) : tab === 'Report & plan' ? (
        <Model run={run} studio={studio} edit={edit} update={update} />
      ) : (
        <Execution run={run} showTest={() => setTest(true)} />
      )}
      {test && <TestDialog run={run} close={() => setTest(false)} />}
    </>
  )
}
