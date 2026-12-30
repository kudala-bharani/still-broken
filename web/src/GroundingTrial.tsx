import { useEffect, useRef, useState } from 'react'
import { ChartNoAxesColumn, ChevronRight, Download, Search } from 'lucide-react'
import { download } from './api'
import { runScript, type Artifact } from './repoApi'
import hashes from '../../benchmarks/grounding/drafts/checksums.json'
import upstream from '../../benchmarks/grounding/upstream.json'
import diagnosticData from '../../benchmarks/grounding/diagnostics.json'
import originalReader from '../../benchmarks/grounding/setup/original-reader.json'
import reportFit from '../../benchmarks/grounding/setup/report-fit-N.json'
import { cls, CopyButton, Dialog, External, Loading, ms, Notice } from './ui'
import './grounding.css'

type Arm =
  | 'repo-v4'
  | 'repo-v5'
  | 'repo-v6'
  | 'repo-v7'
  | 'repo-v8'
  | 'repo-v9'
  | 'repo-v9-review.1'
  | 'repo-v10'
  | 'without-model'
type Issue = {
  case: string
  repo: string
  number: number
  url: string
  base: string
  merge: string
  pr: number
  assertions: [string, number][]
  partial: boolean[]
}
type Decision = {
  case: string
  arm: Arm
  status: string
  proposal: string | null
  scope: keyof typeof scopes
  votes: [string, string][]
  stable: boolean[]
  replay: (string | null)[]
  verified: boolean
  artifact: string | null
  receipt: string | null
  turns: number
  ms: number
}
type Score = {
  proposed: number
  with_expectation: number
  both_accept_test: number
  success: number
  success_ids: string[]
  successful_projects: number
  direct_or_exception: number
  median_ms: number
  turns: number
}
type Roster = 'new' | 'returning'
type Summary = {
  membership?: Record<string, Roster>
  strata?: Record<Roster, Summary | null>
  projects: number
  reports: number
  arms: Record<Arm, Score>
  paired: Record<Arm, { wins: number; losses: number; ties: number; sign_p: number }>
}
const groups = {
  G: {
    label: 'Development',
    planner: 'repo-v5',
    title: 'How did v5 do on its development reports?',
    context:
      'These are the same reports as “Exact outputs”. They helped shape v5, so this is a development score.',
  },
  H: {
    label: 'First holdout',
    planner: 'repo-v5',
    title: 'Could v5 predict tests for unseen reports?',
    context: 'We froze v5 before opening this sample. These reports later informed v6.',
  },
  I: {
    label: 'Second holdout',
    planner: 'repo-v6',
    title: 'Did v6 improve on new reports?',
    context:
      'We froze v6 before opening this second independent sample. Each planner saw only the report and pre-fix source.',
  },
  J: {
    label: 'Replication',
    planner: 'repo-v6',
    title: 'Did the v6 results hold up on another sample?',
    context:
      'We tested the same frozen planners on an independent set of issues. Each group has its own score.',
  },
} as const

function development(id: 'G' | 'H' | 'I' | 'J', generation: 'semantic' | 'paired') {
  const planner = generation === 'semantic' ? 'repo-v7' : 'repo-v8'
  return {
    id,
    path: generation + '/' + id,
    label: 'Development',
    phase: 'Development',
    title: 'How many known cases did ' + planner.slice(5) + ' recover?',
    planner,
    context:
      'These reports informed earlier changes. We reused sealed decisions and judgments for identical proposals. Two AI reviewers assessed new proposals before execution.',
  } as const
}
const claimGroups = ['G', 'H', 'I', 'J', 'K', 'L'] as const
const groupsInOrder = [...claimGroups, 'M', 'N', 'O'] as const
const revised = (['K', 'L', 'M', 'N', 'O'] as const).map(
  (id) =>
    ({
      id,
      path: id === 'O' ? id : 'revised/' + id,
      label: { K: 'Issue first', L: 'Pure Python', M: 'Stopped early', N: 'Broader mix', O: 'New projects' }[
        id
      ],
      planner: 'repo-v10',
      phase: id === 'O' ? 'Unseen' : id === 'N' ? 'Secondary' : 'Development',
      title: {
        K: 'Can the reader follow a second call or a corrected example?',
        L: 'Can the reader test a field inside a returned object?',
        M: 'What changed on the one report from the interrupted search?',
        N: 'Does the revised reader help on a broader mix of issues?',
        O: 'Does the revision work on projects it has never seen?',
      }[id],
      context: {
        K: 'The previous editor verified none of these 24 cases. We used those misses to improve the reader. Compare the same calls, errors and output across versions.',
        L: 'The previous editor verified none of these eight reports. We used them to develop checks for fields, displayed text and named exceptions. Each import failure still counts.',
        M: 'The initial search stopped when commit information became unavailable. Replaying its one selected issue cannot estimate performance in other projects.',
        N: 'The original study required a linked fix and a test, even when the issue had no example or expected result. We locked v10 during collection, before receiving the selected cases. The earlier run remains available.',
        O: 'We locked v10 before screening any issues here. These projects were absent from earlier rosters. Each report supplies an operation, its input and a requested result. This is a selected sample of Python libraries.',
      }[id],
    }) as const,
)
const claimExperiments = claimGroups.map((id) => {
  const fresh = id === 'K' || id === 'L'
  return {
    id,
    path: 'claims/' + id,
    label: id === 'K' ? 'Issue first' : id === 'L' ? 'Pure Python' : 'Development',
    planner: 'repo-v9',
    phase: fresh ? 'Unseen' : 'Development',
    title:
      id === 'G'
        ? 'What changed after the original 16 misses?'
        : 'Did a second reading find more supported answers?',
    context:
      id === 'G'
        ? 'The first reader found 15 calls but verified no tests. In this development run, two AI reviewers accepted all 16 drafts. Eleven passed the original checks. Open any of the other five cases to compare the first test with the assisted replay.'
        : fresh
          ? 'We froze the additional reading step before opening these issues. It can propose a result from the report. Both AI reviewers must agree before a test can count. Each comparison uses the same issues.'
          : 'These reports informed development. We compared matching calls and outcomes against v8. Two AI reviewers assessed each new proposal before we ran the tests.',
  } as const
})
const experiments = [
  { id: 'G', path: 'G', ...groups.G, phase: 'Initial rerun' },
  {
    id: 'G',
    path: 'dev/G',
    ...groups.G,
    planner: 'repo-v6',
    phase: 'Development',
    title: 'Did v6 retain the earlier gains?',
    context: 'We reused the original v4 and v5 decisions and reviewed new drafts on these known examples.',
  },
  development('G', 'semantic'),
  development('G', 'paired'),
  { id: 'H', path: 'H', ...groups.H, phase: 'Unseen' },
  {
    id: 'H',
    path: 'dev/H',
    ...groups.H,
    planner: 'repo-v6',
    phase: 'Development',
    title: 'What improved after studying the failures?',
    context:
      'These reports informed v6. We kept the initial predictions for comparison and tested the revised planner on the same snapshots.',
  },
  development('H', 'semantic'),
  development('H', 'paired'),
  { id: 'I', path: 'I', ...groups.I, phase: 'Unseen' },
  {
    id: 'I',
    path: 'semantic/I',
    ...groups.I,
    planner: 'repo-v7',
    phase: 'Development',
    title: 'Could v7 recover missing expectations?',
    context:
      'These reports helped shape v7. New proposals were reviewed blind and scored against the same source pairs.',
  },
  development('I', 'paired'),
  { id: 'J', path: 'J', ...groups.J, phase: 'Replication' },
  {
    id: 'J',
    path: 'semantic/J',
    ...groups.J,
    planner: 'repo-v7',
    phase: 'Unseen',
    title: 'Can v7 recover answers on unseen reports?',
    context:
      'We froze this additional planner before seeing any reports in J. The two experiments share v6 predictions and blind judgments on identical drafts.',
  },
  development('J', 'paired'),
  {
    id: 'K',
    path: 'K',
    label: 'Issue first',
    planner: 'repo-v7',
    phase: 'Unseen',
    title: 'Does v7 transfer to issues sampled before looking for a fix?',
    context:
      'This sample started from closed issues. A separate curator checked each linked fix and its upstream test. The planner saw only the original report and pre-fix source.',
  },
  {
    id: 'K',
    path: 'paired/K',
    label: 'Issue first',
    planner: 'repo-v8',
    phase: 'Unseen',
    title: 'Does matching each example to its own answer help?',
    context:
      'We froze v8 before opening any reports in K. The two experiments share the same v7 decisions. Reviewers judged each distinct proposal before either experiment ran the code.',
  },
  {
    id: 'L',
    path: 'L',
    label: 'Pure Python',
    planner: 'repo-v8',
    phase: 'Unseen',
    title: 'What changes when you screen for packages that need fewer dependencies?',
    context:
      'We screened recent package metadata before sampling new issues. An earlier checkout can still need extra setup. Every such failure counts in the total.',
  },
  ...claimExperiments,
  {
    id: 'K',
    path: 'app/K',
    label: 'Issue first',
    planner: 'repo-v9-review.1',
    phase: 'Unseen',
    title: 'Could the previous editor verify a test on these issues?',
    context:
      'We started with closed issues and checked linked fixes. Each selected report contained an example and a requested change. The app saw the report and pre-fix code. Its result checks were frozen before this sample was opened.',
  },
  {
    id: 'L',
    path: 'app/L',
    label: 'Pure Python',
    planner: 'repo-v9-review.1',
    phase: 'Unseen',
    title: 'Did the previous editor do better on packages with fewer dependencies?',
    context:
      'We selected projects using package metadata, then looked for new reports with examples and expected results. Historical versions can still require dependencies. Every setup failure stays in the denominator.',
  },
  {
    id: 'M',
    path: 'M',
    label: 'First search',
    planner: 'repo-v9-review.1',
    phase: 'Unseen',
    title: 'Why is there only one report?',
    context:
      'The broad search stopped after a request for commit details failed. One of 16 visited projects supplied a qualifying report. We kept it here and excluded all 16 projects from the next search.',
  },
  {
    id: 'N',
    path: 'N',
    label: 'Broader mix',
    planner: 'repo-v9-review.1',
    phase: 'Unseen',
    title: 'What happens when a report can be just prose?',
    context:
      'Each project contributes one solved issue with a regression test in the fix. We required no example or expected result in the report. The app saw only the report and pre-fix code. Count this sample separately from the earlier, more selective studies.',
  },
  ...revised,
] as const

// Include only complete groups and only the three public projections.
const summaries = import.meta.glob<Summary>(
  '../../benchmarks/grounding/{G,H,I,J,K,L,dev/G,dev/H,semantic/G,semantic/H,semantic/I,semantic/J,paired/G,paired/H,paired/I,paired/J,paired/K,claims/G,claims/H,claims/I,claims/J,claims/K,claims/L,app/K,app/L,M,N,revised/K,revised/L,revised/M,revised/N,O}/summary.json',
  {
    eager: true,
    import: 'default',
  },
)
const caseFiles = import.meta.glob<Issue[]>(
  '../../benchmarks/grounding/{G,H,I,J,K,L,dev/G,dev/H,semantic/G,semantic/H,semantic/I,semantic/J,paired/G,paired/H,paired/I,paired/J,paired/K,claims/G,claims/H,claims/I,claims/J,claims/K,claims/L,app/K,app/L,M,N,revised/K,revised/L,revised/M,revised/N,O}/cases.json',
  {
    import: 'default',
  },
)
const decisions = import.meta.glob<Decision[]>(
  '../../benchmarks/grounding/{G,H,I,J,K,L,dev/G,dev/H,semantic/G,semantic/H,semantic/I,semantic/J,paired/G,paired/H,paired/I,paired/J,paired/K,claims/G,claims/H,claims/I,claims/J,claims/K,claims/L,app/K,app/L,M,N,revised/K,revised/L,revised/M,revised/N,O}/records.json',
  {
    import: 'default',
  },
)
const trials = experiments.flatMap((experiment) => {
  const root = '../../benchmarks/grounding/' + experiment.path + '/'
  const summary = summaries[root + 'summary.json']
  const issues = caseFiles[root + 'cases.json']
  const rows = decisions[root + 'records.json']
  if (!summary || !issues || !rows) return []
  const { planner } = experiment
  const others = Object.keys(summary.paired) as Arm[]
  const arms = [planner, ...others]
  const passed = (issue: Issue, arm: Arm) => summary.arms[arm].success_ids.includes(issue.case)
  const shortName = (arm: Arm) => (arm === 'repo-v9-review.1' ? 'Reviewed v9' : arm.slice(5))
  const name = (arm: Arm) => (arm === 'without-model' ? shortName(planner) + ' (no model)' : shortName(arm))
  const group = { ...experiment, summary, arms, others, passed, name }
  const load = async () => {
    const [cases, records] = await Promise.all([issues(), rows()])
    const entries = new Map(records.map((row) => [row.case + row.arm, row]))
    const get = (issue: Issue, arm: Arm) => entries.get(issue.case + arm)!
    return { ...group, cases, records, get }
  }
  return [{ ...group, load }]
})
type Group = (typeof trials)[number]
type Trial = Awaited<ReturnType<Group['load']>>
const defaults = groupsInOrder.flatMap((id) => {
  const featured = {
    G: 'claims/G',
    H: 'H',
    I: 'I',
    J: 'semantic/J',
    K: 'revised/K',
    L: 'revised/L',
    M: 'M',
    N: 'N',
    O: 'O',
  }[id]
  const first = trials.find((item) => item.path === featured) ?? trials.find((item) => item.path === id)
  return first ? [first] : []
})
export const newestTrial = defaults.at(-1)

export function GroundingPicker({ selected, select }: { selected?: Group; select: (trial: Group) => void }) {
  if (!defaults.length) return null
  const related = trials.filter((t) => t.id === selected?.id)
  return (
    <>
      <div className="ground-picker" role="group" aria-label="Regression tests from report evidence">
        {defaults.map((initial) => {
          const t = selected?.id === initial.id ? selected : initial
          return (
            <button key={t.id} onClick={() => select(t)} aria-pressed={selected === t}>
              <span className="ground-letter">{t.id}</span>
              <span>{t.phase === 'Development' ? 'Development' : t.label}</span>
              <span>
                {t.name(t.planner)} · {t.summary.arms[t.planner].success} / {t.summary.reports}
              </span>
            </button>
          )
        })}
      </div>
      {selected && related.length > 1 && (
        <div className="ground-options" role="group" aria-label="Experiment on these reports">
          <span>Same reports</span>
          {related.map((t) => (
            <button key={t.path} aria-pressed={t === selected} onClick={() => select(t)}>
              {t.name(t.planner)} · {t.phase}
            </button>
          ))}
        </div>
      )}
    </>
  )
}

const scopes = {
  value: 'Typed value',
  exception: 'Exception',
  list: 'Complete list',
  terminal: 'Method result',
  display: 'Display only',
  'non-null': 'Non-None only',
  property: 'Single property',
  open: 'No expectation',
}
const filters = {
  all: 'All cases',
  success: 'Met criteria',
  full: 'Full assertion',
  narrow: 'Narrower check',
  disagree: 'Different outcomes',
  absent: 'No proposal',
  open: 'No expectation',
  operation: 'Call not endorsed',
  review: 'Answer not endorsed',
  run: 'Inconclusive run',
  direction: 'No fail → pass',
  limit: 'Over budget',
  source: 'Source unavailable',
  error: 'Planning failed',
}
function pairLabels(t: Trial, comparison: Arm) {
  return {
    gained: 'Only ' + t.name(t.planner),
    lost: 'Only ' + t.name(comparison),
    shared: 'Both verified',
    neither: 'Neither verified',
  }
}
type PairFilter = keyof ReturnType<typeof pairLabels>
type Filter = keyof typeof filters | PairFilter
type Stop = Exclude<keyof typeof filters, 'all' | 'success' | 'disagree'>

function pairedResult(t: Trial, issue: Issue, comparison: Arm): PairFilter {
  const main = t.passed(issue, t.planner)
  const other = t.passed(issue, comparison)
  if (main) return other ? 'shared' : 'gained'
  return other ? 'lost' : 'neither'
}

function useCaseFilters() {
  const [filter, select] = useState<Filter>('all')
  const [query, search] = useState('')
  const [roster, showRoster] = useState<Roster | undefined>()
  const control = useRef<HTMLSelectElement>(null)
  function pickPair(key: PairFilter) {
    search('')
    showRoster(undefined)
    select(filter === key && !query && !roster ? 'all' : key)
    const element = control.current
    if (
      element &&
      (element.getBoundingClientRect().bottom > window.innerHeight || element.getBoundingClientRect().top < 0)
    ) {
      element.scrollIntoView({ block: 'center' })
      element.focus({ preventScroll: true })
    }
  }
  return { filter, select, query, search, roster, showRoster, control, pickPair }
}

const stopLabels: Record<Stop, string> = {
  absent: 'No call',
  open: 'No answer',
  operation: 'Call disputed',
  review: 'Answer disputed',
  run: 'Inconclusive',
  direction: 'No fail → pass',
  limit: 'Time or call limit',
  source: 'Missing source',
  error: 'Planner error',
  full: 'Full result',
  narrow: 'Narrow check',
}
const splits = { new: 'New projects', returning: 'Returning projects' } as const
const explanations: Record<string, string> = {
  import: 'import failed',
  probe: 'call could not finish',
  unsupported: 'unsupported return value',
  unavailable: 'call unavailable',
  disagreement: 'runs disagreed',
  other: 'inconclusive',
}
const reasons: Record<string, (string | null)[]> = diagnosticData.reasons

function repeatedRuns(row: Decision) {
  const labels = row.receipt && reasons[row.receipt]
  return row.stable
    .map((stable, i) => {
      if (stable) return 'stable'
      const code = labels && labels[i]
      return (code && explanations[code]) || 'inconclusive'
    })
    .join(' → ')
}

function outcome(t: Trial, issue: Issue, arm: Arm): Stop {
  const row = t.get(issue, arm)
  if (t.passed(issue, arm)) return ['display', 'property', 'non-null'].includes(row.scope) ? 'narrow' : 'full'
  if (row.status === 'late' || row.status === 'step_limit') return 'limit'
  if (row.status === 'source_error') return 'source'
  if (row.status !== 'ok') return 'error'
  if (!row.proposal) return 'absent'
  if (row.votes.some(([operation]) => operation !== 'yes')) return 'operation'
  if (row.scope === 'open') return 'open'
  if (row.votes.some(([, answer]) => answer !== 'yes')) return 'review'
  return row.verified ? 'direction' : 'run'
}

function Outcome({ trial: t, issue, arm }: { trial: Trial; issue: Issue; arm: Arm }) {
  const success = t.passed(issue, arm)
  return (
    <span className={cls('trial-flag', success && 'trial-pass')}>
      {success ? 'Passed · ' + scopes[t.get(issue, arm).scope] : filters[outcome(t, issue, arm)]}
    </span>
  )
}

type VerifiedDraft = {
  case: string
  repo: string
  number: number
  base: string
  merge: string
  phase: 'development' | 'secondary' | 'unseen'
  call: string
  before: string
  expected: string
  scope: Decision['scope']
  test: Artifact
  receipt: string
}
const savedDrafts = import.meta.glob<string>('../../benchmarks/grounding/drafts/*/verified.json', {
  query: '?raw',
  import: 'default',
})

async function sha256(text: string) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

async function getDraft(issue: Issue, row: Decision) {
  const load = savedDrafts['../../benchmarks/grounding/drafts/' + issue.case[0] + '/verified.json']
  if (!load) throw new Error('Missing saved draft.')
  const raw = await load()
  if ((await sha256(raw)) !== hashes[issue.case[0] as keyof typeof hashes])
    throw new Error('File has changed.')
  const record = (JSON.parse(raw) as VerifiedDraft[]).find((item) => item.case === issue.case)
  if (
    !record ||
    record.repo.toLowerCase() !== issue.repo ||
    record.number !== issue.number ||
    record.base !== issue.base ||
    record.merge !== issue.merge ||
    record.scope !== row.scope ||
    row.artifact !== record.test.sha256 ||
    JSON.parse(record.receipt).sha256 !== row.receipt
  )
    throw new Error('Wrong revision or check.')
  const sha = await sha256(record.test.source)
  if (sha !== row.artifact || record.test.filename !== 'test_regression_' + sha.slice(0, 12) + '.py')
    throw new Error('Test has changed.')
  return record
}

function UpstreamReference({ issue }: { issue: Issue }) {
  const ref = upstream[issue.case as keyof typeof upstream]
  if (!ref) return null
  const file = ref.path.split('/').map(encodeURIComponent).join('/')
  const name = (
    {
      same: 'Same example',
      narrower: 'Narrower assertion',
      related: 'Related example',
      unclear: 'Unclear match',
    } as Record<string, string>
  )[ref.relation]
  return (
    <div className="ground-compare">
      <strong>{name}</strong>
      <p>{ref.summary}</p>
      <External
        href={'https://github.com/' + issue.repo + '/blob/' + issue.merge + '/' + file + '#L' + ref.line}
      >
        Compare with the project’s test
      </External>
    </div>
  )
}

function ReplayCommand({ id }: { id: string }) {
  const [fetch, enableFetch] = useState(false)
  const command = runScript + 'replay_prediction.py ' + id + (fetch ? ' --fetch' : '') + ' --open'
  return (
    <details className="ground-command">
      <summary>Review these revisions locally</summary>
      <p>
        From the project folder, open the saved check for review. Running it requires your approval. The
        original receipts used macOS.
      </p>
      <label>
        <input type="checkbox" checked={fetch} onChange={(e) => enableFetch(e.target.checked)} />
        Include a GitHub download if the pinned sources are missing
      </label>
      <div>
        <code>{command}</code>
        <CopyButton key={command} text={command} label="Copy command" />
      </div>
    </details>
  )
}

function Draft({ issue, row }: { issue: Issue; row: Decision }) {
  const [draft, setDraft] = useState<VerifiedDraft>()
  const [error, fail] = useState(false)
  useEffect(() => {
    let live = true
    getDraft(issue, row).then(
      (value) => {
        if (live) setDraft(value)
      },
      () => {
        if (live) fail(true)
      },
    )
    return () => {
      live = false
    }
  }, [issue, row])
  if (error)
    return <Notice error>Could not verify this saved test. The original scores are still available.</Notice>
  if (!draft) return <Loading>Checking the saved test</Loading>
  return (
    <section className="ground-draft" aria-label="Verified regression test">
      <h3>Verified test · {scopes[row.scope]}</h3>
      <code dir="auto">{draft.call}</code>
      <dl>
        <div>
          <dt>Before · failed</dt>
          <dd dir="auto">{draft.before}</dd>
        </div>
        <div>
          <dt>Expected and observed after · passed</dt>
          <dd dir="auto">{draft.expected}</dd>
        </div>
      </dl>
      <UpstreamReference issue={issue} />
      <details>
        <summary>Read the generated unittest</summary>
        <pre tabIndex={0} role="region" aria-label="Saved Python test">
          {draft.test.source}
        </pre>
        <p>
          SHA-256 <code>{draft.test.sha256}</code>
        </p>
        <p>
          Inspect the file before running it. Use a trusted environment with the intended Python package. The
          receipt requires the same source snapshots.
        </p>
        <div>
          <button
            type="button"
            className="btn"
            onClick={() => download(draft.test.filename, draft.test.source, 'text/x-python')}
          >
            <Download /> Save Python test
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => download(draft.case + '-receipt.json', draft.receipt, 'application/json')}
          >
            <Download /> Save test receipt
          </button>
        </div>
      </details>
      <ReplayCommand id={issue.case} />
    </section>
  )
}

type Attempt = {
  call: string
  expected: string
  base: string
  before: string | null
  test: Artifact
  receipt: string
}
type FollowUp = {
  title: string
  detail: string
  issue: string
  merge: string
  first: Attempt
  assisted: Attempt
}

async function readAssisted(issue: Issue, row: Decision): Promise<FollowUp> {
  const raw = (await import('../../benchmarks/grounding/drafts/assisted.json?raw')).default
  if ((await sha256(raw)) !== '2bf0db3cc4dc063d0830fc3b75b81588a13d57d018b0297b35c22bf0d4e1d735')
    throw new Error('Changed follow-up evidence.')
  const record = (JSON.parse(raw) as Record<string, FollowUp>)[issue.case]
  if (
    !record ||
    record.issue !== issue.url ||
    record.first.base !== issue.base ||
    record.merge !== issue.merge ||
    record.first.test.sha256 !== row.artifact ||
    JSON.parse(record.first.receipt).sha256 !== row.receipt ||
    (record.assisted.base !== issue.base) !== (issue.case === 'G15')
  )
    throw new Error('Wrong case or comparison.')
  for (const attempt of [record.first, record.assisted]) {
    const sha = await sha256(attempt.test.source)
    if (
      sha !== attempt.test.sha256 ||
      attempt.test.filename !== 'test_regression_' + sha.slice(0, 12) + '.py'
    )
      throw new Error('Test file changed.')
  }
  return record
}

function ReplayFiles({ attempt, id, initial }: { attempt: Attempt; id: string; initial: boolean }) {
  const stage = initial ? 'first' : 'assisted'
  return (
    <details className="ground-file">
      <summary>{initial ? 'Inspect first attempt' : 'Inspect assisted replay'}</summary>
      <pre tabIndex={0} role="region" aria-label={initial ? 'Initial Python test' : 'Assisted Python test'}>
        {attempt.test.source}
      </pre>
      <p>
        SHA-256 <code>{attempt.test.sha256}</code>
      </p>
      <div>
        <button
          className="btn"
          onClick={() => download(attempt.test.filename, attempt.test.source, 'text/x-python')}
        >
          <Download /> Save {stage} test
        </button>
        <button
          className="btn"
          onClick={() => download(id + '-' + stage + '-receipt.json', attempt.receipt, 'application/json')}
        >
          <Download /> Save {stage} receipt
        </button>
      </div>
    </details>
  )
}

function AssistedReplay({ issue, row }: { issue: Issue; row: Decision }) {
  const [saved, setSaved] = useState<FollowUp>()
  const [error, fail] = useState(false)
  useEffect(() => {
    let live = true
    readAssisted(issue, row).then(
      (value) => {
        if (live) setSaved(value)
      },
      () => {
        if (live) fail(true)
      },
    )
    return () => {
      live = false
    }
  }, [issue, row])
  if (error)
    return <Notice error>Could not verify the saved comparison. The first score is unchanged.</Notice>
  if (!saved) return <Loading>Checking both test files</Loading>
  const { first, assisted } = saved
  const same = first.test.sha256 === assisted.test.sha256
  const earlier = first.base !== assisted.base
  const link = 'https://github.com/' + issue.repo + '/tree/'
  const command = runScript + 'replay_assisted.py ' + issue.case + ' --open'
  return (
    <section className="ground-draft ground-assisted" aria-label="Assisted comparison">
      <h3>{saved.title}</h3>
      <strong>{issue.case === 'K08' ? 'v10 without dependencies' : 'First attempt'} · Inconclusive</strong>
      <code dir="auto">{first.call}</code>
      <p>
        Expected <code dir="auto">{first.expected}</code>. Neither checkout produced a usable result.
      </p>
      <ReplayFiles attempt={first} id={issue.case} initial />
      <div className="ground-compare">
        <strong>Assisted replay · {same ? 'Same test' : 'Rewritten test'}</strong>
        <p>{saved.detail}</p>
        {earlier && (
          <p>
            <External href={link + assisted.base}>Earlier revision {assisted.base.slice(0, 8)}</External>
          </p>
        )}
      </div>
      {!same && <code dir="auto">{assisted.call}</code>}
      <dl>
        <div>
          <dt>{earlier ? 'Earlier revision' : 'Before'} · failed</dt>
          <dd dir="auto">{assisted.before}</dd>
        </div>
        <div>
          <dt>After · passed</dt>
          <dd dir="auto">{assisted.expected}</dd>
        </div>
      </dl>
      <p>This replay is excluded from the score. Inspect the test before running it.</p>
      <ReplayFiles attempt={assisted} id={issue.case} initial={false} />
      <details className="ground-command">
        <summary>Review this replay locally</summary>
        <p>
          Open the saved setup on the original Mac. The command uses the local source cache. Running the test
          requires your approval.
        </p>
        <div>
          <code>{command}</code>
          <CopyButton text={command} label="Copy command" />
        </div>
      </details>
    </section>
  )
}

const bothYes = (votes: string[]) => votes.length === 2 && votes.every((vote) => vote === 'yes')
function ReportFit({ id }: { id: string }) {
  const row = reportFit.rows.find((item) => item.case === id)
  if (!row) return null
  const label = (votes: string[]) => (votes[0] !== votes[1] ? 'reviewers differed' : votes[0])
  return (
    <p className="ground-original">
      <strong>Separate review of the issue</strong> · Enough input for an example — {label(row.input)}. Simple
      call — {label(row.bounded)}. Testable requirement — {label(row.answer)}. Two other AI reviewers saw only
      the issue. These judgments do not affect the score.
    </p>
  )
}

function Review({ trial: t, issue, close }: { trial: Trial; issue: Issue; close: () => void }) {
  const base = 'https://github.com/' + issue.repo
  const [path, line] = issue.assertions[0]
  const proposals = t.arms.map((arm) => t.get(issue, arm)).filter((row) => row.proposal)
  const hasExpectation = proposals.some((row) => row.scope !== 'open')
  const hasReplay = proposals.some((row) => row.replay.some(Boolean))
  const original = originalReader[issue.case as keyof typeof originalReader]
  return (
    <Dialog
      className="trial-case wide"
      title={issue.repo + ' #' + issue.number}
      kicker={'Case ' + issue.case + ' · ' + t.name(t.planner) + ' · ' + t.phase}
      onClose={close}
    >
      <div className="dialog-body">
        <div className="trial-links">
          <External href={issue.url}>Issue #{issue.number}</External>
          <External href={base + '/tree/' + issue.base}>Pre-fix source</External>
          <External href={base + '/pull/' + issue.pr}>PR #{issue.pr}</External>
          <External
            href={
              base +
              '/blob/' +
              issue.merge +
              '/' +
              path.split('/').map(encodeURIComponent).join('/') +
              '#L' +
              line
            }
          >
            Upstream assertion
          </External>
        </div>
        <p>
          {proposals.length
            ? 'Two AI reviewers assessed each distinct operation' +
              (hasExpectation ? ' and any proposed result' : '') +
              ' before execution.'
            : 'No planner submitted a check for review.'}
          {hasReplay && ' Replays show the test before and after the fix.'}
        </p>
        {issue.partial.some(Boolean) && <p>At least one source index was incomplete.</p>}
        {t.id === 'N' && <ReportFit id={issue.case} />}
        {original && (t.path === 'G' || t.path === 'claims/G') && (
          <p className="ground-original">
            <strong>Why v4 missed it</strong> · {original.explanation}
          </p>
        )}
        {(t.planner === 'repo-v8' ||
          t.planner === 'repo-v9' ||
          t.planner === 'repo-v9-review.1' ||
          t.planner === 'repo-v10') &&
          t.passed(issue, t.planner) && <Draft issue={issue} row={t.get(issue, t.planner)} />}
        {((t.path === 'claims/G' && !t.passed(issue, t.planner)) ||
          (t.path === 'revised/K' && issue.case === 'K08')) && (
          <AssistedReplay issue={issue} row={t.get(issue, t.planner)} />
        )}
        {t.arms.map((arm) => {
          const row = t.get(issue, arm)
          return (
            <article className="trial-detail" key={arm}>
              <div className="trial-flex">
                <h3>{t.name(arm)}</h3>
                <Outcome trial={t} issue={issue} arm={arm} />
              </div>
              <dl>
                {row.status !== 'ok' && (
                  <>
                    <dt>Planning status</dt>
                    <dd>{row.status.replaceAll('_', ' ')}</dd>
                  </>
                )}
                {row.proposal && (
                  <>
                    <dt>Assertion</dt>
                    <dd>{scopes[row.scope]}</dd>
                    <dt>Operation supported</dt>
                    <dd>{row.votes.map((v) => v[0]).join(' / ')}</dd>
                    <dt>Expectation supported</dt>
                    <dd>{row.scope === 'open' ? 'Not proposed' : row.votes.map((v) => v[1]).join(' / ')}</dd>
                    <dt>Repeated runs</dt>
                    <dd>{repeatedRuns(row)}</dd>
                    <dt>Test replay</dt>
                    <dd>{row.replay.some(Boolean) ? row.replay.join(' → ') : 'No replay'}</dd>
                  </>
                )}
                <dt>Planning</dt>
                <dd>
                  {ms(row.ms)} · {row.turns} model {row.turns === 1 ? 'call' : 'calls'}
                </dd>
              </dl>
            </article>
          )
        })}
      </div>
    </Dialog>
  )
}

function Cases({
  trial: t,
  comparison,
  controls,
}: {
  trial: Trial
  comparison: Arm
  controls: ReturnType<typeof useCaseFilters>
}) {
  const { filter, select, query, search, roster, showRoster, control } = controls
  const [selected, inspect] = useState<Issue>()
  const arm = t.planner
  const labels = { ...filters, disagree: 'Differs from ' + t.name(comparison), ...pairLabels(t, comparison) }
  const { membership, strata } = t.summary
  const cohort = roster ? t.cases.filter((issue) => membership?.[issue.case] === roster) : t.cases
  const matches = (issue: Issue, by: Filter) =>
    by === 'all' ||
    (by === 'success' && t.passed(issue, arm)) ||
    (by === 'disagree' && t.passed(issue, arm) !== t.passed(issue, comparison)) ||
    pairedResult(t, issue, comparison) === by ||
    outcome(t, issue, arm) === by
  const stops = (Object.keys(stopLabels) as Stop[])
    .map((key) => ({ key, n: cohort.filter((issue) => outcome(t, issue, arm) === key).length }))
    .filter(({ n }) => n > 0)
    .sort((a, b) => b.n - a.n)
  const rows = cohort.filter(
    (issue) =>
      matches(issue, filter) &&
      [issue.case, issue.repo, '#' + issue.number, '#' + issue.pr]
        .join(' ')
        .toLowerCase()
        .includes(query.toLowerCase().trim()),
  )
  return (
    <section className="panel trial-list ground-list" id="matching-cases">
      <div className="trial-flex">
        <h3>
          Inspect {t.name(arm)} cases{' '}
          <small aria-live="polite">
            {rows.length} of {cohort.length}
          </small>
        </h3>
        <select
          ref={control}
          aria-label="Case status"
          value={filter}
          onChange={(e) => select(e.target.value as Filter)}
        >
          {(Object.keys(labels) as Filter[]).map((key) => {
            const n = cohort.filter((issue) => matches(issue, key)).length
            return (
              <option value={key} key={key}>
                {labels[key]} ({n})
              </option>
            )
          })}
        </select>
      </div>
      {strata && (
        <div className="ground-segments" role="group" aria-label="Filter by project history">
          {(Object.keys(splits) as Roster[]).map((k) => {
            const group = strata[k]
            if (!group) return null
            return (
              <button
                key={k}
                aria-pressed={k === roster}
                onClick={() => {
                  showRoster(roster === k ? undefined : k)
                  search('')
                  select('all')
                }}
              >
                {splits[k]}{' '}
                <b>
                  {group.arms[arm].success} / {group.reports} passed
                </b>
              </button>
            )
          })}
        </div>
      )}
      <div className="ground-stops" role="group" aria-label="First unmet criterion or successful check">
        {stops.map(({ key, n }) => (
          <button
            type="button"
            key={key}
            data-stage={key}
            aria-pressed={filter === key}
            onClick={() => {
              search('')
              select(filter === key ? 'all' : key)
            }}
          >
            {stopLabels[key]} <b>{n}</b>
          </button>
        ))}
      </div>
      <label className="trial-search">
        <Search />
        <input
          type="search"
          aria-label="Search repository cases"
          placeholder="Search case, repo or number"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
      </label>
      <div
        className="ground-rows"
        key={filter + query + comparison + roster}
        tabIndex={0}
        role="region"
        aria-label="Matching reports"
      >
        {rows.map((issue) => (
          <button className="trial-row" key={issue.case} onClick={() => inspect(issue)}>
            <span>{issue.case}</span>
            <span>
              <strong>
                {issue.repo} #{issue.number}
              </strong>
            </span>
            <Outcome trial={t} issue={issue} arm={arm} />
            <ChevronRight />
          </button>
        ))}
        {!rows.length && <p className="trial-empty">No cases match these filters.</p>}
      </div>
      {selected && <Review trial={t} issue={selected} close={() => inspect(undefined)} />}
    </section>
  )
}

function Results({ trial: t }: { trial: Trial }) {
  const [mode, setMode] = useState('results')
  const results = mode === 'results'
  return (
    <section className="panel trial-comparison ground-comparison">
      <div className="trial-flex">
        <h3>
          <ChartNoAxesColumn />
          First predictions
        </h3>
        <select aria-label="Comparison metric" value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="results">Fail → pass</option>
          <option value="review">Proposals and review</option>
          <option value="cost">Planning time and calls</option>
        </select>
      </div>
      <p>
        {results
          ? 'Both AI reviewers had to accept the prediction. The exported test had to fail before the fix and pass afterward.'
          : mode === 'review'
            ? 'A proposal can leave the expected result open. Approval requires both reviewers to endorse the operation and the expectation.'
            : 'Median planning time per report and total model calls for this group. Each planner had up to four calls and 90 seconds per report.'}
      </p>
      <table aria-label="Results by planner">
        <thead>
          <tr>
            <th scope="col">Planner</th>
            {results && (
              <th scope="col" className="ground-marks">
                Case order
              </th>
            )}
            {(results
              ? ['Full', 'Narrow', 'Passed']
              : mode === 'review'
                ? ['Proposed', 'Expected', 'Approved']
                : ['Median', 'Calls']
            ).map((label) => (
              <th key={label} scope="col">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {t.arms.map((arm) => {
            const score = t.summary.arms[arm]
            const numbers = results
              ? [score.direct_or_exception, score.success - score.direct_or_exception, score.success]
              : mode === 'review'
                ? [score.proposed, score.with_expectation, score.both_accept_test]
                : [ms(score.median_ms), score.turns]
            return (
              <tr key={arm}>
                <th scope="row">{t.name(arm)}</th>
                {results && (
                  <td className="ground-marks">
                    <div aria-hidden="true">
                      {t.cases.map((issue) => (
                        <i
                          key={issue.case}
                          className={outcome(t, issue, arm)}
                          title={issue.case + ' · ' + filters[outcome(t, issue, arm)]}
                        />
                      ))}
                    </div>
                    <span className="sr-only">{score.success_ids.join(', ') || 'None passed'}</span>
                  </td>
                )}
                {numbers.map((value, i) => (
                  <td key={i}>{value}</td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
      {results && (
        <div className="ground-key">
          <small>
            <i className="full" />
            Full value or exception
          </small>
          <small>
            <i className="narrow" />
            Narrower check
          </small>
          <small>
            <i />
            No credit
          </small>
        </div>
      )}
    </section>
  )
}

export function GroundingTrial({ trial }: { trial: Group }) {
  const [comparison, compare] = useState(trial.others[0])
  const controls = useCaseFilters()
  const [t, show] = useState<Trial>()
  const [error, setError] = useState(false)
  useEffect(() => {
    let current = true
    trial.load().then(
      (value) => {
        if (current) show(value)
      },
      () => {
        if (current) setError(true)
      },
    )
    return () => {
      current = false
    }
  }, [trial])
  if (error) return <Notice error>Could not load the published cases for group {trial.id}.</Notice>
  if (!t) return <Loading>Reading group {trial.id} results</Loading>
  const { summary, cases, records, planner } = t
  const score = summary.arms[planner]
  const pair = summary.paired[comparison]
  const categories = pairLabels(t, comparison)
  return (
    <div className="ground-study">
      <div className="trial-intro" aria-live="polite">
        <div>
          <h2>{t.title}</h2>
          <p>
            Group {t.id} includes {summary.reports} {summary.reports === 1 ? 'report' : 'reports'} from{' '}
            {summary.projects} {summary.projects === 1 ? 'project' : 'projects'}. {t.context}
          </p>
          {t.id === 'N' && (
            <p>
              <strong>Why zero?</strong> In a separate review, two AI readers agreed that{' '}
              {reportFit.rows.filter((row) => bothYes(row.input) && bothYes(row.answer)).length} reports
              supplied inputs and a testable requirement. Only{' '}
              {reportFit.rows.filter((row) => bothYes(row.bounded) && bothYes(row.answer)).length} of those
              also fit a simple call. The planner left every answer open. Nine of its ten calls failed during
              import.
            </p>
          )}
        </div>
        <div className="trial-total">
          <strong>
            {score.success} <span>/ {summary.reports}</span>
          </strong>
          <span>{t.name(planner)} · Predicted fail → pass</span>
        </div>
      </div>
      <div className="trial-layout">
        <div>
          <Results trial={t} />
          <section className="ground-pair">
            <div className="trial-flex">
              <h3>Paired results</h3>
              <select
                aria-label="Paired comparison"
                value={comparison}
                onChange={(e) => {
                  if (Object.hasOwn(categories, controls.filter)) controls.select('all')
                  compare(e.target.value as Arm)
                }}
              >
                {t.others.map((a) => (
                  <option key={a} value={a}>
                    {t.name(planner)} vs {t.name(a)}
                  </option>
                ))}
              </select>
            </div>
            <div
              className="pair-outcomes"
              role="group"
              aria-label="Filter all reports by paired results"
              aria-live="polite"
            >
              {(Object.keys(categories) as PairFilter[]).map((key) => {
                const n = cases.filter((issue) => pairedResult(t, issue, comparison) === key).length
                return (
                  <button
                    key={key}
                    type="button"
                    data-outcome={key}
                    disabled={!n}
                    aria-controls="matching-cases"
                    aria-pressed={controls.filter === key && !controls.query && !controls.roster}
                    onClick={() => controls.pickPair(key)}
                  >
                    <strong>{n}</strong>
                    <span>{categories[key]}</span>
                  </button>
                )
              })}
            </div>
          </section>
          <div className="trial-methods">
            <details className="panel">
              <summary>How we scored these reports</summary>
              <div>
                <p>
                  Two independent AI reviewers judged the first prediction without seeing planner names or
                  results. Both observations on each revision had to agree with the test replay. Every report
                  counts, including setup failures. Each case appears under its first unmet criterion or the
                  type of check that passed. For example, a draft without an answer stays in that category
                  even if the package also failed to import. Open a case to see both sets of repeated
                  observations, first on the parent commit and then on the merge.
                </p>
                <p>
                  Full assertions check the typed result of a call, a complete list, a final method result or
                  an exception. Narrower checks cover one property, a non-None result or displayed lines
                  without line endings.
                </p>
                <p>
                  {t.name(planner)} passed on {score.successful_projects} of {summary.projects}{' '}
                  {summary.projects === 1 ? 'project' : 'projects'}. The two-sided exact sign test against{' '}
                  {t.name(comparison)} gives p = {Number(pair.sign_p.toPrecision(3))}. Projects can repeat.
                  These selected reports cannot establish general issue coverage.
                </p>
                <button
                  className="btn"
                  onClick={() =>
                    download(
                      'test-predictions-' + t.id + '-' + t.name(t.planner) + '.json',
                      JSON.stringify(
                        {
                          summary,
                          cases,
                          records,
                          ...(t.id === 'N' ? { reportFit } : {}),
                          reasons: Object.fromEntries(
                            records.flatMap((r) =>
                              r.receipt && reasons[r.receipt] ? [[r.receipt, reasons[r.receipt]]] : [],
                            ),
                          ),
                        },
                        null,
                        2,
                      ),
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
        </div>
        <Cases trial={t} comparison={comparison} controls={controls} />
      </div>
    </div>
  )
}
