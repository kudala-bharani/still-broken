import { useEffect, useState } from 'react'
import { ArrowRight, BarChart3, ChevronRight, Download, Github } from 'lucide-react'
import { download, request } from './api'
import type { ComposerSeed, Decision, Plan, ReleaseStatus } from './types'
import { cls, Dialog, errorMessage, Loading, Notice, resultLabels, Status } from './ui'
import { WorkflowReview } from './WorkflowReview'
import './claim-study.css'

const planners = {
  claim: 'Claim check',
  ablation: 'Comparison off',
  guard: 'Evidence check',
  local: 'Local classifier',
  rules: 'Keyword rules',
}
type Method = keyof typeof planners
const methods = Object.keys(planners) as Method[]
const outcomes = {
  exact: 'Exact plan',
  false: 'False proposal',
  miss: 'Missed test',
  inputs: 'Wrong inputs',
  different: 'Wrong test',
  version: 'Wrong release',
  withheld: 'Held back',
  other_abstention: 'Different reason',
  error: 'Planner error',
}
type Match = keyof typeof outcomes
const routes = {
  ready: 'Test supported',
  clarify: 'Ask for details',
  unsupported: 'Outside scope',
  error: 'Planner error',
}
interface Choice extends Pick<Plan, 'probe_id' | 'params' | 'reported_version'> {
  status: keyof typeof routes
}
interface Prediction extends Choice {
  match: Match
  plan: number | null
}
interface ReportCase {
  id: string
  group: string
  text: string
  rationale: string
  expected: Choice
  results: Record<Method, Prediction>
}
interface Study {
  experiment: {
    total: number
    supported: number
    other: number
    modes: Record<Method, { exact: number; proposed: number; false: number; operations: number }>
    paired: { guard: { gained: number; lost: number; avoided: number; added: number } }
  }
  consequences: Record<Method, { upgrades: number; mismatched: number }>
  field: { total: number; supported: number; modes: Record<Method, { false: number }> }
  selection: { default: Method }
  cases: ReportCase[]
  records: (Pick<Decision, 'code' | 'candidate'> & {
    releases: Record<string, { status: ReleaseStatus; observed: Record<string, string> }>
  })[]
  release_rows: number
  target_python: string
  repeats: number
}

const replay = (study: Study, p: Prediction) => (p.plan === null ? undefined : study.records[p.plan])

function Ratio({ count, total }: { count: number; total: number }) {
  return (
    <td>
      <div className="claim-ratio">
        <span>
          <b>{count}</b> / {total}
        </span>
        <div className="meter" aria-hidden="true">
          <span style={{ width: (total ? (count / total) * 100 : 0) + '%' }} />
        </div>
      </div>
    </td>
  )
}

function Outcome({ match }: { match: Match }) {
  return (
    <span
      className={cls(
        'tag',
        match === 'exact' || match === 'withheld'
          ? 'pass'
          : match === 'other_abstention'
            ? 'partial'
            : 'fail',
      )}
    >
      {outcomes[match]}
    </span>
  )
}

function PlanDetails({ choice }: { choice: Choice }) {
  if (!choice.probe_id) return <p>{routes[choice.status]}</p>
  return (
    <div className="claim-inputs">
      <code>{choice.probe_id}</code>
      <code>
        {Object.entries(choice.params)
          .map(([k, v]) => k + '=' + JSON.stringify(v))
          .join(', ')}
      </code>
      <small>
        {choice.reported_version ? 'Reported release ' + choice.reported_version : 'No reported release'}
      </small>
    </div>
  )
}

function CaseDetails({ report, study }: { report: ReportCase; study: Study }) {
  // The archive shares one replay index across methods that proposed identical plans.
  const groups = new Map<string, Method[]>()
  for (const method of methods) {
    const p = report.results[method]
    const key = p.status + '/' + p.plan + '/' + p.reported_version
    groups.set(key, [...(groups.get(key) ?? []), method])
  }
  return (
    <div className="dialog-body stack">
      <div>
        <h3>Report</h3>
        <blockquote>{report.text}</blockquote>
      </div>
      <div>
        <h3>Reference decision</h3>
        <PlanDetails choice={report.expected} />
        <p className="muted">{report.rationale}</p>
      </div>
      {Array.from(groups, ([key, group]) => {
        const p = report.results[group[0]]
        const run = replay(study, p)
        return (
          <div key={key} className="case-decision claim-decision">
            <div className="flex-between">
              <h3>
                {group.length === methods.length
                  ? 'All five planners'
                  : group.map((m) => planners[m]).join(', ')}
              </h3>
              <Outcome match={p.match} />
            </div>
            <PlanDetails choice={p} />
            {run && (
              <>
                <p className="replay-outcome">
                  {run.candidate ? (
                    <>
                      <b>Replay suggested {run.candidate}.</b>{' '}
                      {p.match !== 'exact' && 'This plan does not support an upgrade for the reported issue.'}
                    </>
                  ) : (
                    resultLabels[run.code]
                  )}
                </p>
                <details>
                  <summary>
                    <ChevronRight />
                    {Object.keys(run.releases).length} measured releases
                  </summary>
                  <div className="arm-results">
                    {Object.entries(run.releases).map(([version, release]) => (
                      <div key={version}>
                        <div className="flex-between">
                          <code>{version}</code>
                          <Status value={release.status} />
                        </div>
                        <code>
                          {Object.entries(release.observed)
                            .map(([k, v]) => k + '=' + v)
                            .join(', ')}
                        </code>
                      </div>
                    ))}
                  </div>
                </details>
              </>
            )}
          </div>
        )
      })}
    </div>
  )
}

function CaseList({ study, inspect }: { study: Study; inspect: (r: ReportCase) => void }) {
  const [method, setMethod] = useState<Method>('claim')
  const [filter, setFilter] = useState('false')
  const rows = study.cases.filter((r) => {
    const p = r.results[method]
    return (
      filter === 'all' ||
      p.match === filter ||
      (filter === 'mismatch' && p.match !== 'exact' && replay(study, p)?.candidate) ||
      (filter === 'proposed' && p.status === 'ready') ||
      (filter === 'held' && (p.match === 'withheld' || p.match === 'other_abstention'))
    )
  })
  return (
    <article className="panel case-list claim-cases">
      <div className="panel-head">
        <h2>
          Synthetic cases{' '}
          <span className="muted" role="status">
            {rows.length} of {study.cases.length}
          </span>
        </h2>
        <div className="actions">
          <select
            aria-label="Case planner"
            value={method}
            onChange={(e) => setMethod(e.target.value as Method)}
          >
            {methods.map((m) => (
              <option value={m} key={m}>
                {planners[m]}
              </option>
            ))}
          </select>
          <select aria-label="Filter claim cases" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">All reports</option>
            <option value="false">False proposals</option>
            <option value="mismatch">Mismatched upgrades</option>
            <option value="miss">Missed tests</option>
            <option value="inputs">Wrong inputs</option>
            <option value="proposed">All proposals</option>
            <option value="exact">Exact plans</option>
            <option value="held">Held back</option>
            <option value="other_abstention">Different reason</option>
          </select>
        </div>
      </div>
      {rows.map((r) => {
        const p = r.results[method]
        const run = replay(study, p)
        return (
          <button key={r.id} className="claim-case-row" onClick={() => inspect(r)}>
            <span>
              <small>
                <code>{r.id}</code> · {r.group} · {routes[r.expected.status]}
              </small>
              <strong>{r.text}</strong>
            </span>
            <span className="claim-case-score">
              <Outcome match={p.match} />
              {run?.candidate && <small>Replay suggested {run.candidate}</small>}
            </span>
            <ChevronRight aria-hidden="true" />
          </button>
        )
      })}
      {!rows.length && <p className="empty">No matching reports for this planner.</p>}
    </article>
  )
}

export function ClaimStudy({ compose }: { compose: (s: ComposerSeed) => void }) {
  const [study, setStudy] = useState<Study>()
  const [error, setError] = useState('')
  const [focus, setFocus] = useState<ReportCase>()
  useEffect(() => {
    const controller = new AbortController()
    request<Study>('benchmarks/prospective', undefined, controller.signal)
      .then(setStudy)
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorMessage(e))
      })
    return () => controller.abort()
  }, [])
  if (error) return <Notice error>{error}</Notice>
  if (!study) return <Loading>Opening the Claim check study</Loading>
  const { experiment, field, consequences } = study
  const { claim } = experiment.modes
  const pair = experiment.paired.guard
  const changed = study.cases.find(
    (r) => r.results.ablation.match === 'false' && r.results.claim.match !== 'false',
  )
  return (
    <div className="results-stack claim-study">
      <div className="study-intro">
        <p>
          On the frozen synthetic challenge, Claim check made{' '}
          <b>{pair.avoided - pair.added} fewer false proposals</b> and found{' '}
          <b>{pair.gained - pair.lost} more exact plans</b> than Evidence check.
        </p>
        <button
          className="btn"
          onClick={() => download('claim-study.json', JSON.stringify(study, null, 2), 'application/json')}
        >
          <Download />
          Study data
        </button>
      </div>
      <article className="panel scoring claim-scores">
        <div className="panel-head">
          <h2>
            <BarChart3 />
            Synthetic challenge
          </h2>
          <span className="muted">{experiment.total} reports · 10 tests</span>
        </div>
        <table aria-label="Planner results on synthetic reports">
          <thead>
            <tr>
              <th scope="col">Planner</th>
              <th scope="col">
                Exact<span> / proposed</span>
              </th>
              <th scope="col">
                False<span> proposals</span>
              </th>
              <th scope="col">
                <span>Upgrade </span>mismatch
              </th>
            </tr>
          </thead>
          <tbody>
            {methods.map((m) => {
              const score = experiment.modes[m]
              const effect = consequences[m]
              return (
                <tr key={m} className={m === 'claim' ? 'claim-candidate' : undefined}>
                  <th scope="row">{planners[m]}</th>
                  <Ratio count={score.exact} total={score.proposed} />
                  <Ratio count={score.false} total={experiment.other} />
                  <Ratio count={effect.mismatched} total={effect.upgrades} />
                </tr>
              )
            })}
          </tbody>
        </table>
        <p className="muted">
          Exact proposals match the test, inputs and release. False proposals pick a test when the planner
          should hold back. In the Claim check replay,{' '}
          <b>
            {consequences.claim.mismatched} of {consequences.claim.upgrades} upgrade suggestions
          </b>{' '}
          came from mismatched plans.
        </p>
        <div className="claim-verdict">
          <h3>{planners[study.selection.default]} stays the default</h3>
          <p>
            Claim check remains experimental. It chose the right test for{' '}
            <b>
              {claim.operations} of {experiment.supported}
            </b>{' '}
            reports (minimum 24) and made <b>{claim.false} false proposals</b> (limit 3).
          </p>
        </div>
        {changed && (
          <p className="paired-score">
            A second model compares similar reports. It prevented one false proposal and left the exact plans
            unchanged.{' '}
            <button className="link-btn" onClick={() => setFocus(changed)}>
              Inspect {changed.id}
              <ArrowRight />
            </button>
          </p>
        )}
      </article>
      <article className="panel methodology claim-methods">
        <div className="panel-head">
          <h2>
            <Github />
            Public issues
          </h2>
          <span className="muted">Separate sample</span>
        </div>
        <p>
          <b>
            {field.supported} / {field.total}
          </b>{' '}
          issues fit a supported test. Claim check made {field.modes.claim.false} false proposals. This sample
          cannot tell us how often it would get an eligible report right.
        </p>
        <details>
          <summary>
            How were the two samples tested?
            <ChevronRight />
          </summary>
          <div className="prose">
            <p>
              These scores reflect the frozen planners. Later checks in the editor can pause an ambiguous
              report before it runs. AI agents prepared the reports and labels before the first predictions.
              They shared a model family. The labels lack independent human review. Each planner had one
              attempt per report.
            </p>
            <p>
              The synthetic challenge gave no package hint. Each test had three supported reports, two needing
              clarification and four outside scope. “Comparison off” keeps the local classifier and explicit
              checks in Claim check. It disables only the second model.
            </p>
            <p>
              A local replay measured {study.records.length} distinct plans across {study.release_rows}{' '}
              release runs with {study.repeats} repeats and a Python {study.target_python} target. An upgrade
              mismatch means the test, inputs or reported release differed from the reference plan, or the
              report called for no test.
            </p>
            <p>
              The public sample used 30 issues each from Click, jsonpath-ng and pydash. Planners received the
              package name. The local classifier made the only false proposal. The download omits public issue
              text.
            </p>
          </div>
        </details>
      </article>
      <WorkflowReview compose={compose} />
      <CaseList study={study} inspect={setFocus} />
      {focus && (
        <Dialog
          className="drawer"
          title={focus.group}
          kicker={'Synthetic report · ' + focus.id}
          onClose={() => setFocus(undefined)}
        >
          <CaseDetails report={focus} study={study} />
          <div className="dialog-actions">
            <button
              className="btn primary"
              onClick={() => {
                setFocus(undefined)
                compose({
                  report: { title: '', body: focus.text, origin: 'benchmark' },
                  initialMode: 'claim',
                })
              }}
            >
              Try this report
              <ArrowRight />
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
