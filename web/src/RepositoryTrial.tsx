import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ChartNoAxesColumn,
  ChevronRight,
  Download,
  GitBranch,
  Search,
} from 'lucide-react'
import { cls, Dialog, errorMessage, External, Loading, ms, Notice } from './ui'
import { download } from './api'
import { connect, type RepositoryConfig } from './repoApi'
import './trial.css'
import { GroundingPicker, GroundingTrial, newestTrial } from './GroundingTrial'

const original = ['workbench', 'literal', 'mini', 'aider'] as const
const revised = ['workbench', 'v1', 'literal', 'mini', 'aider'] as const
const current = ['workbench', 'v2', 'literal', 'mini', 'aider'] as const
const latest = ['workbench', 'v3', 'literal', 'mini', 'aider'] as const
type Arm = (typeof revised)[number] | (typeof current)[number] | (typeof latest)[number]
const groups = ['A', 'B', 'C'] as const
const later = ['D', 'E', 'F', 'G'] as const
type First = (typeof groups)[number]
type Followup = (typeof later)[number]
type Cohort = First | Followup
type Timing = { n: number; median: number | null; p95: number | null; total: number }
type Stats = {
  primary: number
  proposed: number
  stable: number
  relevant_change: number
  primary_exact: number
  primary_visible: number
  relevant: number
  relevant_stable: number
  changed: number
  visible: number
  red_green: number
  characterized: number
  upstream_exact: number
  planner_errors: number
  expectation: number
  verified: number
  probes: number
  usage: {
    calls: number
    input_tokens: number
    output_tokens: number
    rejections: number
    dropped_expectations: number
  }
  planner_ms: Timing
  execution_ms: Timing
}
type Pair = { win: number; loss: number; tie: number; both: number; neither: number }
type Ranking = Record<string, number>
type Panel = {
  n: number
  arms: Record<Arm, Stats>
  paired: Record<Exclude<Arm, 'workbench'>, Pair>
  locations: Record<'runtime' | 'tests' | 'test_name' | 'assertion', Ranking> | null
}
type Card = {
  reason: string
  need: string | null
  elapsed_ms: number | null
  status: string
  api?: string
  origin?: string
  tests?: string[]
  direct?: string[]
  endorsement?: string[]
  symptom?: string[]
  stable?: boolean
  changed?: boolean
  red_green?: boolean
  relevant_change?: boolean
  visible?: boolean
  characterized?: boolean
  upstream?: string[]
}
type Item = {
  case: string
  repo: string
  url: string
  number: number
  revision: string
  created: string
  merge?: string
  pr?: number
  assertion?: [string, number]
  arms: Record<Arm, Card>
}
type Study = {
  record_digest: string
  trial: string
  frozen: string
  paired_at: string
  cases: Item[]
  groups: Record<First, Panel>
  execution: { revision: string }
  versions: { aider: string; mini: string }
  reviews: { relevance: number; symptom: number; upstream: number }
}
type Round = Pick<Study, 'record_digest' | 'frozen' | 'paired_at' | 'execution' | 'cases' | 'reviews'> & {
  group: Followup
  summary: Panel
  plan: string
}
type EditorArm = 'original' | 'local' | 'rules'
type EditorResults = {
  field: {
    n: number
    resolved: number
    positive: number
    totals: Record<EditorArm, { offered: number; exact: number; overreach: number; wrong_value: number }>
  }
  replay: {
    rows: Array<{ id: string; suggested: boolean; result: string; matches_characterization: boolean }>
  }
  pairs: {
    pairs: number
    totals: Record<
      EditorArm,
      { complete_pairs: number; exact: number; overreach: number; offered: number; wrong_value: number }
    >
  }
}
type Archive = Study & { followup?: Partial<Record<Followup, Round>>; editor?: EditorResults }

const baseLabels: Record<Arm, string> = {
  v1: 'Still Broken? v1',
  v2: 'Still Broken? v2',
  v3: 'Still Broken? v3',
  workbench: 'Still Broken? v1',
  literal: 'Literal parser',
  mini: 'mini-SWE-agent',
  aider: 'Aider',
}
const revisedLabels = {
  ...baseLabels,
  workbench: 'Still Broken? v2',
  v1: 'Still Broken? v1',
  literal: 'Rules v2',
}
const display = (series: object) =>
  'v3' in series
    ? {
        arms: latest,
        labels: { ...baseLabels, workbench: 'Still Broken? v4', literal: 'Rules v4' },
      }
    : 'v2' in series
      ? {
          arms: current,
          labels: { ...baseLabels, workbench: 'Still Broken? v3', literal: 'Rules v3' },
        }
      : 'v1' in series
        ? { arms: revised, labels: revisedLabels }
        : { arms: original, labels: baseLabels }
const methods: Record<Arm, string> = {
  v1: 'Single call',
  v2: 'Earlier planner',
  v3: 'Earlier planner',
  workbench: 'Guided planner',
  literal: 'No model',
  mini: 'DefaultAgent',
  aider: 'AskCoder',
}
const selection = {
  G: {
    name: 'Exact outputs',
    title: 'Can it turn an expected output into a test?',
    text: 'Five approaches saw the same 16 reports from ten projects. Each described a transformation and its expected result. Two AI reviewers must endorse the test, and it must fail before the fix and pass afterward.',
  },
  F: {
    name: 'Small examples',
    title: 'Can a short example become a regression test?',
    text: 'The third planner saw 32 issues from 20 new projects. Each had a self-contained input and a stated goal. Both AI reviewers must accept the check, and its test must fail before the fix and pass afterward.',
  },
  D: {
    name: 'New repositories',
    title: 'Could the agent predict a passing test?',
    text: 'Unseen Python projects. Each report included an example and a linked fix. A test counts only if both reviewers accept the input and expectation, and it fails before the merge and passes afterward.',
  },
  E: {
    name: 'Stated expectations',
    title: 'What if the reporter explained the desired result?',
    text: 'New issues with examples, explicit expectations and linked fixes. Some projects appeared in earlier samples. The same strict fail-to-pass test applies. This selected group cannot estimate general coverage.',
  },
  A: {
    name: 'Recent issues',
    title: 'Could the planner propose a useful check?',
    text: 'The newest 12 unseen issues per project, including questions and feature requests. The checkout could already contain a fix. Two reports were withheld and still count.',
  },
  B: {
    name: 'Linked fixes',
    title: 'Did the check detect a change?',
    text: 'These reports have a linked fix and a regression assertion in one of the six original projects. Each planner saw only the report and pre-merge source.',
  },
  C: {
    name: 'Other projects',
    title: 'Did that work in ten other repositories?',
    text: 'The same linked-fix protocol on ten additional projects. This sample favors bugs with documented fixes. It cannot estimate performance on a general issue queue.',
  },
}
const reasons: Record<string, string> = {
  success: 'Meets criteria',
  no_prediction: 'Change only',
  direction: 'No fail → pass',
  withheld: 'Withheld',
  budget: 'Turn limit',
  planner_error: 'Planning error',
  abstained: 'No proposal',
  relevance: 'Relevance not confirmed',
  expectation: 'Expectation not supported',
  unchanged: 'No change',
  unstable: 'Inconsistent runs',
  unsupported: 'Unsupported output',
  arguments: 'Invalid arguments',
  constructor: 'Constructor failed',
  runtime: 'Worker error',
  api: 'API unavailable',
  import: 'Import failed',
  unavailable: 'Runner unavailable',
  timeout: 'Timed out',
  replay: 'Test inconclusive',
  cancelled: 'Cancelled',
  invalid: 'Invalid request',
  unobserved: 'No observation',
}
const requests: Record<string, string> = {
  input: 'Missing input',
  api: 'Missing API',
  context: 'More context needed',
  scope: 'Outside scope',
  budget: 'Turn limit',
}
const short = (n: number, total: number) =>
  total ? ((n * 100) / total).toFixed(1).replace(/\.0$/, '') + '%' : '—'
const duration = (n: number | null) => (n === null ? '—' : ms(n))
const code = (n: number) => n.toLocaleString()
function votes(pair?: string[]) {
  if (!pair?.length) return 'Not assessed'
  if (pair[0] === 'absent') return 'No prediction'
  return pair.map((s) => s[0].toUpperCase() + s.slice(1)).join(' / ')
}
function reason(v: Card) {
  return v.reason === 'abstained' && v.need
    ? (requests[v.need] ?? 'No proposal')
    : (reasons[v.reason] ?? 'Unresolved')
}

function CaseView({ item, close }: { item: Item; close: () => void }) {
  const { arms, labels } = display(item.arms)
  const base = 'https://github.com/' + item.repo
  return (
    <Dialog
      title={item.repo + ' #' + item.number}
      kicker={'Case ' + item.case + ' · ' + item.created}
      onClose={close}
      className="trial-case wide"
    >
      <div className="dialog-body">
        <div className="trial-links">
          <External href={item.url}>Issue</External>
          <External href={base + '/tree/' + item.revision}>Source {item.revision.slice(0, 7)}</External>
          {item.pr && <External href={base + '/pull/' + item.pr}>PR #{item.pr}</External>}
          {item.assertion && (
            <External
              href={base + '/blob/' + item.merge + '/' + item.assertion[0] + '#L' + item.assertion[1]}
            >
              Upstream assertion
            </External>
          )}
        </div>
        <p>
          Each tool had one first proposal. Pairs of votes come from two blinded AI reviewers. An uncertain
          vote counts as a miss.
        </p>
        {arms.map((a) => {
          const c = item.arms[a]
          return (
            <article className="trial-detail" key={a}>
              <div className="trial-flex">
                <h3>{labels[a]}</h3>
                <span className={cls('trial-flag', c.reason === 'success' && 'trial-pass')}>{reason(c)}</span>
              </div>
              {c.api ? (
                <>
                  <code>{c.api}</code>
                  <dl>
                    <dt>Relevant input</dt>
                    <dd>{votes(c.direct)}</dd>
                    <dt>Expectation supported</dt>
                    <dd>{votes(c.endorsement)}</dd>
                    <dt>Observed in fresh workers</dt>
                    <dd>
                      {!c.stable
                        ? 'Inconclusive'
                        : !item.pr
                          ? 'Stable'
                          : c.changed
                            ? 'Changed'
                            : 'Same output'}
                    </dd>
                    <dt>Reported symptom visible</dt>
                    <dd>{votes(c.symptom)}</dd>
                    {Boolean(c.tests?.length) && (
                      <>
                        <dt>Generated test</dt>
                        <dd>{c.tests?.join(' → ')}</dd>
                      </>
                    )}
                    {Boolean(c.upstream?.length) && (
                      <>
                        <dt>Upstream input / expectation</dt>
                        <dd>{c.upstream?.join(' / ')}</dd>
                      </>
                    )}
                    <dt>Planning time</dt>
                    <dd>{duration(c.elapsed_ms)}</dd>
                  </dl>
                  {c.characterized && (
                    <p>
                      A second test used the later output as its expectation. It describes a change and earns
                      no prediction credit.
                    </p>
                  )}
                </>
              ) : (
                <small>
                  {c.reason === 'withheld' ? 'No report text was supplied.' : 'No operation was run.'}{' '}
                  {c.elapsed_ms !== null && duration(c.elapsed_ms)}
                </small>
              )}
            </article>
          )
        })}
      </div>
    </Dialog>
  )
}

const measured = [
  ['proposed', 'Proposed'],
  ['stable', 'Stable'],
  ['visible', 'Symptom'],
  ['primary', 'Fail → pass'],
] as const

function Overview({ panel }: { panel: Panel }) {
  const { arms, labels } = display(panel.arms)
  return (
    <div className="trial-grid">
      <table aria-label="Proposals, observed behavior and predicted tests">
        <thead>
          <tr>
            <th scope="col">Approach</th>
            {measured.map(([key, title]) => (
              <th key={key} scope="col">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {arms.map((arm) => (
            <tr key={arm}>
              <th scope="row">
                {labels[arm]}
                <small>{methods[arm]}</small>
              </th>
              {measured.map(([key]) => {
                const n = panel.arms[arm][key]
                return (
                  <td key={key}>
                    {n}
                    <span className="sr-only"> of {panel.n}</span>
                    <span className="trial-meter" aria-hidden="true">
                      <i style={{ width: (100 * n) / panel.n + '%' }} />
                    </span>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Comparisons({ panel, linked, strictTest }: { panel: Panel; linked: boolean; strictTest: boolean }) {
  const { arms, labels } = display(panel.arms)
  const [metric, pick] = useState<
    | 'overview'
    | 'primary'
    | 'visible'
    | 'proposed'
    | 'stable'
    | 'red_green'
    | 'relevant_change'
    | 'primary_exact'
    | 'primary_visible'
    | 'characterized'
  >(strictTest ? 'overview' : 'primary')
  const strict =
    'An expectation supported by both reviewers was proposed before the run. The exported test failed before the merge and passed afterward.'
  const difference =
    'Both reviewers accepted the check and any proposed expectation. The operation repeated and produced different outcomes across the merge.'
  const definitions = {
    overview:
      'Counts out of ' +
      panel.n +
      ' reports. Seeing a symptom is useful. Predicting the right test also requires an expected result before running the code.',
    primary: strictTest
      ? strict
      : linked
        ? difference
        : 'Two fresh workers agreed and both reviewers endorsed the input and any prediction. A useful check may show that the symptom is absent.',
    proposed:
      'The planner submitted one valid operation. A proposal might still miss the complaint or fail to run.',
    stable:
      'The same output or exception repeated in both workers for every snapshot. If an expectation was proposed, a separate test replay had to agree.',
    visible:
      'Both reviewers saw the reported failure in the observed output on the first snapshot and endorsed the check. This does not establish a fix.',
    red_green: strict,
    relevant_change: difference,
    primary_exact:
      'A pre-stated test met the primary criterion and a separate reviewer confirmed that the upstream test used the same input and expectation.',
    primary_visible:
      'A pre-stated test met the primary criterion and both symptom reviewers saw the reported failure on the earlier source.',
    characterized:
      'A separate check took the later output as its expectation. This describes a change after the fact and earns no prediction credit.',
  }
  return (
    <section className="panel trial-comparison">
      <div className="trial-flex">
        <h3>
          <ChartNoAxesColumn />
          First proposals
        </h3>
        <select
          aria-label="Comparison metric"
          value={metric}
          onChange={(e) => pick(e.target.value as typeof metric)}
        >
          {strictTest && <option value="overview">Results at a glance</option>}
          <option value="primary">
            {strictTest ? 'Predicted fail → pass' : linked ? 'Relevant change' : 'Relevant check'}
          </option>
          <option value="proposed">Proposed a check</option>
          <option value="stable">Stable execution</option>
          <option value="visible">Symptom visible</option>
          {linked && !strictTest && <option value="red_green">Predicted fail → pass</option>}
          {strictTest && (
            <>
              <option value="relevant_change">Relevant change</option>
              <option value="primary_visible">Test + symptom</option>
              <option value="primary_exact">Test + upstream match</option>
            </>
          )}
          {linked && <option value="characterized">After-the-fact tests</option>}
        </select>
      </div>
      <p>{definitions[metric]}</p>
      {metric === 'overview' ? (
        <Overview panel={panel} />
      ) : (
        <div className="trial-bars">
          {arms.map((a) => {
            const n = panel.arms[a][metric]
            return (
              <div className="trial-bar" key={a}>
                <div>
                  <strong>{labels[a]}</strong>
                  <small>{methods[a]}</small>
                </div>
                <div className="trial-track" aria-hidden="true">
                  <div style={{ width: (n * 100) / panel.n + '%' }} />
                </div>
                <b>
                  {n} <small>/ {panel.n}</small>
                </b>
                <span>{short(n, panel.n)}</span>
              </div>
            )
          })}
        </div>
      )}
      <small>
        All issues in this group count. Each model used the same local Qwen3 4B revision, up to four turns and
        read-only tools.
      </small>
    </section>
  )
}

function EditorFollowup({ results }: { results: EditorResults }) {
  const { field } = results
  const observed = field.totals.local
  const rows = results.replay.rows
  const offered = rows.filter((r) => r.suggested)
  const passed = offered.filter((r) => r.result === 'changed_to_expected' && r.matches_characterization)
  const { pairs, totals } = results.pairs
  const names: Record<EditorArm, string> = {
    original: 'First selector',
    rules: 'Revised rules',
    local: 'Rules + model',
  }
  return (
    <details className="panel trial-editor">
      <summary>Why does the editor leave some answers blank?</summary>
      <div>
        <p>
          <b>Replay after scoring.</b> An experimental editor suggested an expected result on {offered.length}{' '}
          of these {rows.length} reports. We tried every suggestion. {passed.length} tests failed before the
          fix and passed afterward. All {passed.length} matched results we already knew. The original score
          stays the same.
        </p>
        <p>
          <b>Separate blind test.</b> An AI author wrote {pairs} pairs of fictional reports. Each supplied the
          call. To get a pair right, the editor had to find one exact answer and leave the other blank.
        </p>
        <div
          className="trial-table"
          tabIndex={0}
          role="region"
          aria-label="Result suggestions on paired examples"
        >
          <table>
            <thead>
              <tr>
                <th>Editor</th>
                <th>Pairs right</th>
                <th>Exact / offered</th>
                <th>Should have left blank</th>
              </tr>
            </thead>
            <tbody>
              {(Object.keys(names) as EditorArm[]).map((key) => {
                const v = totals[key]
                return (
                  <tr key={key}>
                    <th>{names[key]}</th>
                    <td>
                      {v.complete_pairs} / {pairs}
                    </td>
                    <td>
                      {v.exact} / {v.offered}
                    </td>
                    <td>
                      {v.overreach} / {pairs}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <p>
          The model tied the revised rules on complete pairs. We then checked it on {field.n} other GitHub
          reports with the call supplied. Two AI reviewers agreed on {field.resolved} reports, including{' '}
          {field.positive} with an exact answer.
        </p>
        <p className="trial-field">
          <b>
            Only {observed.exact} of {observed.offered} suggestions matched.
          </b>{' '}
          The selector chose {observed.wrong_value} wrong values and offered {observed.overreach} answers
          where the reviewers wanted a blank. We removed the button that accepted guesses. The optional search
          now quotes the report and leaves missing answers for you to enter.
        </p>
      </div>
    </details>
  )
}

function Methods({
  editor,
  panel,
  study,
  linked,
  round,
}: {
  panel: Panel
  study: Study
  linked: boolean
  round?: Round
  editor?: EditorResults
}) {
  const { arms, labels } = display(panel.arms)
  const source = round ?? study
  const locations = panel.locations
  return (
    <div className="trial-methods">
      {editor && <EditorFollowup results={editor} />}
      <details className="panel">
        <summary>Paired results and execution</summary>
        <div>
          <p>
            Count a win when only Still Broken? met the primary criterion for an issue. Both tools succeeding
            or both missing counts as a tie.
          </p>
          <div className="trial-table" tabIndex={0} role="region" aria-label="Paired results">
            <table>
              <thead>
                <tr>
                  <th>Compared with</th>
                  <th>Wins</th>
                  <th>Ties</th>
                  <th>Losses</th>
                  <th>Both passed</th>
                  <th>Both missed</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(panel.paired).map(([key, p]) => (
                  <tr key={key}>
                    <th>{labels[key as Arm]}</th>
                    <td>{p.win}</td>
                    <td>{p.tie}</td>
                    <td>{p.loss}</td>
                    <td>{p.both}</td>
                    <td>{p.neither}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="trial-table" tabIndex={0} role="region" aria-label="Checks and proposals">
            <table>
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Proposed</th>
                  <th>Stable</th>
                  <th>Met criteria / proposed</th>
                  <th>Verified tests</th>
                  {linked && (
                    <>
                      <th>{round ? 'Relevant change' : 'Fail → pass'}</th>
                      <th>Post hoc</th>
                      <th>Upstream match</th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {arms.map((a) => {
                  const r = panel.arms[a]
                  return (
                    <tr key={a}>
                      <th>{labels[a]}</th>
                      <td>{r.proposed}</td>
                      <td>{r.stable}</td>
                      <td>
                        {r.primary} / {r.proposed}
                      </td>
                      <td>{r.verified}</td>
                      {linked && (
                        <>
                          <td>{round ? r.relevant_change : r.red_green}</td>
                          <td>{r.characterized}</td>
                          <td>{r.upstream_exact}</td>
                        </>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p>
            A verified test can pass or fail. Its result agreed with the repeated observations.{' '}
            {linked &&
              'Post hoc tests use the measured later output and earn no prediction credit. An upstream match requires an explicit match to both the input and prediction.'}
          </p>
        </div>
      </details>
      {locations && (
        <details className="panel">
          <summary>Did search find the changed code?</summary>
          <div>
            <p>
              For each method, count issues with a hit in the first result and in the first five. The exact
              line must be traceable on the pre-merge revision. Newly added lines usually have no match.
            </p>
            <div className="trial-table" tabIndex={0} role="region" aria-label="Source ranking by method">
              <table>
                <thead>
                  <tr>
                    <th>Hit in top 1 / 5</th>
                    <th>Keyword</th>
                    <th>Embedding</th>
                    <th>Hybrid</th>
                    <th>One possible file</th>
                  </tr>
                </thead>
                <tbody>
                  {(['runtime', 'tests', 'test_name', 'assertion'] as const).map((k, i) => {
                    const r = locations[k]
                    return (
                      <tr key={k}>
                        <th>{['Source file', 'Test file', 'Same named test', 'Assertion line'][i]}</th>
                        {['bm25', 'cosine', 'hybrid'].map((m) => (
                          <td key={m}>
                            {r[m + '1']} / {r[m + '5']}
                          </td>
                        ))}
                        <td>
                          {r.single_file} of {panel.n}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <p>
              One possible file makes some hits easy. File matches contribute nothing to the primary score.{' '}
              {locations.assertion.mapped} of {panel.n} cases had an assertion line that could be mapped to
              the earlier version.
            </p>
          </div>
        </details>
      )}
      <details className="panel">
        <summary>Latency, tokens and costs</summary>
        <div>
          <div className="trial-table" tabIndex={0} role="region" aria-label="Local model and worker cost">
            <table>
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Median</th>
                  <th>p95</th>
                  <th>Calls</th>
                  <th>Input tokens</th>
                  <th>Output tokens</th>
                  <th>Errors</th>
                </tr>
              </thead>
              <tbody>
                {arms.map((a) => {
                  const row = panel.arms[a],
                    u = row.usage
                  return (
                    <tr key={a}>
                      <th>{labels[a]}</th>
                      <td>{duration(row.planner_ms.median)}</td>
                      <td>{duration(row.planner_ms.p95)}</td>
                      <td>{u.calls}</td>
                      <td>{code(u.input_tokens)}</td>
                      <td>{code(u.output_tokens)}</td>
                      <td>{row.planner_errors}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p>
            Planning latency excludes execution and the initial model load. Framework startup is included.
            Model calls were made on one Mac. API fees totaled $0, excluding hardware, energy and review.
          </p>
        </div>
      </details>
      <details className="panel">
        <summary>Protocol and limitations</summary>
        <div>
          <p>
            First proposals were locked before any outputs were measured. Two independent AI reviewers
            assessed the proposed checks without tool identities or results. Relevance votes were locked
            before a second review of observed symptoms. Both votes had to be positive.
          </p>
          <p>
            The adapters use mini-SWE-agent {study.versions.mini} and Aider {study.versions.aider} in a
            constrained read-only task. The task measured proposal selection.{' '}
            {round
              ? 'Both framework adapters shared the revised tools and numbered examples. The previous planner kept its own tools. The rules control ran without a model.'
              : 'All model arms shared retrieval and call validation. Still Broken? also saw literal candidates and input bindings.'}
          </p>
          <p>
            Small groups, related issues in each repository and possible training exposure limit
            generalization. These counts measure first checks. The separate developer study is ready to run.
            No participant times have been collected.
          </p>
          <dl className="trial-hash">
            <dt>Protocol</dt>
            <dd>
              <code>{round?.plan ?? study.trial}</code>
            </dd>
            <dt>Local model revision</dt>
            <dd>
              <code>{source.execution.revision}</code>
            </dd>
            <dt>Row digest</dt>
            <dd>
              <code>{source.record_digest}</code>
            </dd>
          </dl>
          <button
            className="btn"
            onClick={() =>
              download(
                round ? 'repository-evaluation-' + round.group + '.json' : 'repository-evaluation.json',
                JSON.stringify(source, null, 2),
                'application/json',
              )
            }
          >
            <Download />
            Save summary and cases
          </button>
        </div>
      </details>
    </div>
  )
}

function Cases({ items, strictTest }: { items: Item[]; strictTest: boolean }) {
  const { arms } = display(items[0]?.arms ?? {})
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [active, select] = useState<Item>()
  const [page, setPage] = useState(0)
  const rows = items.filter((row) => {
    const trial = row.arms.workbench
    const success = trial.reason === 'success'
    return (
      (filter === 'all' ||
        (filter === 'success' && success) ||
        (filter === 'miss' && !success) ||
        (filter === 'visible' && trial.visible) ||
        (filter === 'change' && trial.relevant_change) ||
        (filter === 'post' && trial.characterized) ||
        (filter === 'disagree' && arms.some((arm) => (row.arms[arm].reason === 'success') !== success))) &&
      (row.case + ' ' + row.repo + ' #' + row.number + ' ' + (trial.api ?? ''))
        .toLowerCase()
        .includes(search.trim().toLowerCase())
    )
  })
  const start = page * 8
  return (
    <section className="panel trial-list">
      <div className="trial-flex">
        <h3>
          Inspect cases{' '}
          <small>
            {rows.length} of {items.length}
          </small>
        </h3>
        <select
          aria-label="Case status"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value)
            setPage(0)
          }}
        >
          <option value="all">All cases</option>
          <option value="success">Met criteria</option>
          <option value="miss">Missed criteria</option>
          <option value="visible">Symptom visible</option>
          {strictTest && (
            <>
              <option value="change">Relevant change</option>
              <option value="post">After-the-fact test</option>
            </>
          )}
          <option value="disagree">Different tool results</option>
        </select>
      </div>
      <label className="trial-search">
        <Search />
        <input
          type="search"
          aria-label="Search repository cases"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(0)
          }}
          placeholder="Search repository, issue or API"
        />
      </label>
      {rows.slice(start, start + 8).map((row) => {
        const trial = row.arms.workbench
        return (
          <button key={row.case} className="trial-row" onClick={() => select(row)}>
            <span>{row.case}</span>
            <span>
              <strong>
                {row.repo} #{row.number}
              </strong>
              {trial.api && <code>{trial.api}</code>}
            </span>
            <span className={cls('trial-flag', trial.reason === 'success' && 'trial-pass')}>
              {reason(trial)}
            </span>
            <ChevronRight />
          </button>
        )
      })}
      {!rows.length && <p className="trial-empty">No cases match these filters.</p>}
      {rows.length > 8 && (
        <div className="trial-pagination">
          <button
            className="btn"
            aria-label="Previous cases"
            disabled={!page}
            onClick={() => setPage(page - 1)}
          >
            <ArrowLeft />
          </button>
          <small>
            {start + 1}–{Math.min(start + 8, rows.length)} of {rows.length}
          </small>
          <button
            className="btn"
            aria-label="Next cases"
            disabled={start + 8 >= rows.length}
            onClick={() => setPage(page + 1)}
          >
            <ArrowRight />
          </button>
        </div>
      )}
      {active && <CaseView item={active} close={() => select(undefined)} />}
    </section>
  )
}

export function RepositoryTrial({ config }: { config: RepositoryConfig }) {
  const [data, setStudy] = useState<Archive>()
  const [which, setWhich] = useState<Cohort>('A')
  const [evidence, setEvidence] = useState(newestTrial)
  const earlier = (key: Cohort) => {
    setEvidence(undefined)
    setWhich(key)
  }
  const [error, setError] = useState('')
  useEffect(() => {
    const ctrl = new AbortController()
    connect(config.token)<Archive>('benchmark', {}, ctrl.signal)
      .then((s) => {
        if (!ctrl.signal.aborted) {
          if (s.followup?.G) setWhich('G')
          else if (s.followup?.F) setWhich('F')
          setStudy(s)
        }
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(errorMessage(e))
      })
    return () => ctrl.abort()
  }, [config.token])
  if (error) return <Notice error>{error}</Notice>
  if (!data) return <Loading>Reading local evidence</Loading>
  const { followup, editor, ...study } = data
  const round =
    which === 'D' || which === 'E' || which === 'F' || which === 'G' ? followup?.[which] : undefined
  const panel = round?.summary ?? study.groups[which as First]
  const pick = selection[which]
  const details = round?.cases ?? study.cases.filter((row) => row.case.startsWith(which))
  const local = panel.arms.workbench
  const linked = which !== 'A'
  const navigation = (
    <div className="trial-rounds">
      <div className="trial-selection">
        <span>Original planner · v1</span>
        <div className="trial-picker" aria-label="Original issue samples" role="group">
          {groups.map((k) => (
            <button key={k} aria-pressed={!evidence && k === which} onClick={() => earlier(k)}>
              {selection[k].name}
              <span>{study.groups[k].n}</span>
            </button>
          ))}
        </div>
      </div>
      {followup && (
        <div className="trial-selection">
          <span>Regression tests · {followup.G ? 'v2 to v4' : followup.F ? 'v2 and v3' : 'v2'}</span>
          <div className="trial-picker" aria-label="Revised planner samples" role="group">
            {later.map(
              (k) =>
                followup[k] && (
                  <button key={k} aria-pressed={!evidence && k === which} onClick={() => earlier(k)}>
                    {selection[k].name}
                    <span>{followup[k].summary.n}</span>
                  </button>
                ),
            )}
          </div>
        </div>
      )}
      <GroundingPicker selected={evidence} select={setEvidence} />
    </div>
  )
  if (evidence)
    return (
      <div className="trial-view">
        {navigation}
        <GroundingTrial key={evidence.path} trial={evidence} />
      </div>
    )
  return (
    <div className="trial-view">
      {navigation}
      <div className="trial-intro" aria-live="polite">
        <div>
          <h2>{pick.title}</h2>
          <p>{pick.text}</p>
        </div>
        <div className="trial-total">
          <strong>
            {local.primary} <span>/ {panel.n}</span>
          </strong>
          <span>{round ? 'Predicted fail → pass' : linked ? 'Relevant changes' : 'Relevant checks'}</span>
        </div>
      </div>
      <div className="trial-layout" key={which}>
        <div>
          <Comparisons panel={panel} linked={linked} strictTest={!!round} />
          <div className="trial-note">
            <GitBranch />
            <p>
              {display(panel.arms).labels.workbench} made <b>{local.proposed} proposals</b>. {local.stable}{' '}
              ran consistently. Both AI reviewers saw the reported symptom in{' '}
              <b>
                {local.visible} of {panel.n}
              </b>{' '}
              reports.{' '}
              {round ? (
                <>
                  The checks detected {local.relevant_change} relevant{' '}
                  {local.relevant_change === 1 ? 'change' : 'changes'}. The predicted test matched an upstream
                  assertion in {local.primary_exact} {local.primary_exact === 1 ? 'case' : 'cases'}.
                </>
              ) : (
                linked && (
                  <>
                    {local.red_green} met the stricter test of predicting the expected result and verifying a
                    failure followed by a pass.
                  </>
                )
              )}
            </p>
          </div>
          <Methods
            panel={panel}
            study={study}
            linked={linked}
            round={round}
            editor={which === 'G' ? editor : undefined}
          />
        </div>
        <Cases items={details} strictTest={!!round} />
      </div>
    </div>
  )
}
