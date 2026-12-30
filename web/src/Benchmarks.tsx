import { useEffect, useState } from 'react'
import { ArrowRight, BarChart3, Check, ChevronRight, Download, FileQuestion, Search, X } from 'lucide-react'
import { api, download } from './api'
import { RepositoryTrial } from './RepositoryTrial'
import type { RepositoryConfig } from './repoApi'
import { ReleaseStudy } from './ReleaseStudy'
import { FieldStudy } from './FieldStudy'
import { CoverageStudy } from './CoverageStudy'
import { ClaimStudy } from './ClaimStudy'
import { WorkflowReview } from './WorkflowReview'
import { LocationStudy } from './LocationStudy'
import type {
  BenchCase,
  BenchMode,
  Benchmark,
  Cohort,
  ComposerSeed,
  FieldMode,
  Group,
  Outcome,
  ReplayStudy,
} from './types'
import { cls, Dialog, errorMessage, External, Loading, Notice, pretty } from './ui'

const models = {
  guard: 'Evidence check',
  local: 'Local classifier',
  rules: 'Keyword rules',
  device: 'Apple Foundation Models',
}
const cohorts = { eval: 'Evaluation', dev: 'Development', variants: 'Variants' }
const percent = (n: number | null) => (n === null ? '—' : (100 * n).toFixed(1).replace(/\.0$/, '') + '%')
const describe = (r: Outcome | BenchCase['expected']) => r.probe_id ?? pretty(r.status)
const scoreLabel = (a: Outcome) => (a.strict_correct ? 'Exact' : a.route_correct ? 'Route only' : 'Miss')

function Score({ a }: { a: Outcome }) {
  return (
    <span className={cls('tag', a.strict_correct ? 'pass' : a.route_correct ? 'partial' : 'fail')}>
      {a.strict_correct ? <Check /> : a.route_correct ? <FileQuestion /> : <X />}
      {scoreLabel(a)}
    </span>
  )
}

function Breakdown({
  group,
  mode,
  pick,
  preferred,
}: {
  group: Group
  mode: BenchMode
  pick: (m: BenchMode) => void
  preferred?: BenchMode
}) {
  const tabs = Object.keys(group.modes) as BenchMode[]
  const m = group.modes[mode]
  return (
    <section className="panel scoring">
      <div className="panel-head">
        <h2>
          <BarChart3 />
          Planner comparison
        </h2>
        <span className="muted">{group.total} cases</span>
      </div>
      <div className="score-grid">
        {tabs.map((k) => {
          const scores = group.modes[k]
          const selection = scores.plan_precision !== undefined
          const value = selection
            ? scores.plan_precision!
            : (scores.balanced_accuracy ?? scores.supported_correct / group.supported)
          return (
            <button key={k} aria-pressed={mode === k} onClick={() => pick(k)}>
              <h3>
                {models[k]} {preferred === k && <span className="default-tag">Default</span>}
              </h3>
              <strong>{percent(value)}</strong>
              <small>
                {selection
                  ? 'Plan precision'
                  : scores.balanced_accuracy === null
                    ? 'Correct selection'
                    : 'Balanced accuracy'}
              </small>
              <div className="meter" aria-hidden="true">
                <span style={{ width: value === null ? '0' : percent(value) }} />
              </div>
              <span>
                {selection
                  ? scores.exact_plans + '/' + scores.ready + ' proposals exact'
                  : scores.strict_correct + '/' + group.total + ' exact matches'}
              </span>
            </button>
          )
        })}
      </div>
      <div className="specific-scores">
        <div>
          <span>Supported test chosen</span>
          <b>
            {m.supported_correct} / {group.supported}
          </b>
        </div>
        {group.should_abstain > 0 && (
          <div>
            <span>Correctly held back</span>
            <b>
              {m.abstained_correctly} / {group.should_abstain}
            </b>
          </div>
        )}
        <div>
          <span>Correct inputs</span>
          <b>
            {m.params_correct} / {group.supported}
          </b>
        </div>
        <div>
          <span>Wrongly marked ready</span>
          <b>
            {m.false_ready}
            {group.should_abstain > 0 ? ' / ' + group.should_abstain : ''}
          </b>
        </div>
      </div>
      {m.exact_plans !== undefined && (
        <p className="paired-score">
          <b>
            {m.exact_plans} of {group.supported}
          </b>{' '}
          supported reports had the complete test, inputs and release correct. Across all reports,{' '}
          <b>
            {m.strict_correct} of {group.total}
          </b>{' '}
          matched the full decision, including when to ask for details.
        </p>
      )}
      {m.errors > 0 && (
        <p className="paired-score">
          {m.errors} invalid result{m.errors === 1 ? ' was' : 's were'} counted as a miss.
        </p>
      )}
      {group.pairs && (
        <p className="paired-score">
          <b>
            {group.pairs.modes[mode].route_correct} / {group.pairs.total}
          </b>{' '}
          matched pairs routed correctly. Each pair changes a detail that should switch the planner from
          selecting a test to holding back.
        </p>
      )}
    </section>
  )
}

export default function Benchmarks({
  compose,
  section,
  go,
  repository,
}: {
  repository?: RepositoryConfig
  compose: (s: ComposerSeed) => void
  section?: string
  go: (path: string) => void
}) {
  const topic =
    section === 'repository' && repository
      ? 'repository'
      : section === 'transfer'
        ? 'location'
        : section === 'recheck'
          ? 'claim'
          : section && ['claim', 'decisions', 'field', 'location', 'coverage'].includes(section)
            ? section
            : 'selection'
  const setTopic = (value: string) => go(value === 'selection' ? 'benchmarks' : 'benchmarks/' + value)
  return (
    <div className="benchmarks">
      <div className="section-heading">
        <div>
          <h1>Benchmarks</h1>
          <p>Where do the planners help, and when should a maintainer look elsewhere?</p>
        </div>
      </div>
      <nav className="tabs topic-tabs" aria-label="Benchmark topics">
        {repository && (
          <button
            aria-current={topic === 'repository' ? 'page' : undefined}
            onClick={() => setTopic('repository')}
          >
            Repository lab
          </button>
        )}
        <button
          aria-current={topic === 'selection' ? 'page' : undefined}
          onClick={() => setTopic('selection')}
        >
          Test selection
        </button>
        <button aria-current={topic === 'claim' ? 'page' : undefined} onClick={() => setTopic('claim')}>
          Claim check
        </button>
        <button
          aria-current={topic === 'decisions' ? 'page' : undefined}
          onClick={() => setTopic('decisions')}
        >
          Release advice
        </button>
        <button aria-current={topic === 'field' ? 'page' : undefined} onClick={() => setTopic('field')}>
          Field coverage
        </button>
        <button aria-current={topic === 'location' ? 'page' : undefined} onClick={() => setTopic('location')}>
          Test search
        </button>
        <button aria-current={topic === 'coverage' ? 'page' : undefined} onClick={() => setTopic('coverage')}>
          Example coverage
        </button>
      </nav>
      {topic === 'repository' && repository ? (
        <RepositoryTrial config={repository} />
      ) : topic === 'coverage' ? (
        <CoverageStudy compose={compose} />
      ) : topic === 'location' ? (
        <LocationStudy key={section} transfer={section === 'transfer'} switchStudy={setTopic} />
      ) : section === 'recheck' ? (
        <WorkflowReview compose={compose} expanded />
      ) : topic === 'claim' ? (
        <ClaimStudy compose={compose} />
      ) : topic === 'field' ? (
        <FieldStudy compose={compose} />
      ) : topic === 'decisions' ? (
        <ReleaseStudy compose={compose} />
      ) : (
        <PlannerStudy compose={compose} />
      )}
    </div>
  )
}

function Implications({ audit, mode, open }: { audit: ReplayStudy; mode: FieldMode; open: () => void }) {
  const r = audit.modes[mode]
  return (
    <details className="methodology panel impact">
      <summary>
        What if every proposal ran? <ChevronRight />
      </summary>
      <div className="prose">
        <p>
          We replayed all {r.ready} proposals from {models[mode]} on the same validation reports.{' '}
          <b>
            {r.unsupported_upgrades + r.clarify_upgrades} of {r.upgrades} upgrade suggestions
          </b>{' '}
          came from reports that needed more detail or fell outside the test library.
        </p>
        <div className="specific-scores">
          <div>
            <span>Exact plan</span>
            <b>{r.exact_upgrades}</b>
          </div>
          <div>
            <span>Outside scope</span>
            <b>{r.unsupported_upgrades}</b>
          </div>
          <div>
            <span>Needed clarification</span>
            <b>{r.clarify_upgrades}</b>
          </div>
          <div>
            <span>Altered inputs</span>
            <b>{r.altered_upgrades}</b>
          </div>
        </div>
        <p>
          Every planner substituted <b>name</b> for a literal key containing a dot. The resulting test passed
          on 1.9.1 without checking the reported key. Two planners also suggested the expected version for an
          array with the wrong length.
        </p>
        <p>
          This follow-up analysis covered {audit.distinct_plans} distinct plans and {audit.release_rows}{' '}
          release runs across all three planners. It assumes automatic acceptance. No maintainer decisions
          were observed.
        </p>
        <div className="actions">
          <button className="btn" onClick={open}>
            Inspect the dotted key <ArrowRight />
          </button>
          <button
            className="btn"
            onClick={() =>
              download('proposal-replay.json', JSON.stringify(audit, null, 2), 'application/json')
            }
          >
            <Download />
            Replay data
          </button>
        </div>
      </div>
    </details>
  )
}

function ProposalOutcome({ audit, mode, id }: { audit: ReplayStudy; mode: FieldMode; id: string }) {
  const item = audit.cases[id]?.[mode]
  if (!item) return null
  const result = audit.plans[item.plan]
  return (
    <p className="replay-outcome">
      If accepted · <b>{result.candidate ? 'Try ' + result.candidate : pretty(result.code)}</b>
      {item.match === 'exact'
        ? ' · Approved inputs'
        : item.match === 'altered'
          ? ' · Different inputs'
          : ' · No approved test for this report'}
    </p>
  )
}

function PlannerStudy({ compose }: { compose: (s: ComposerSeed) => void }) {
  const [study, setStudy] = useState<{ current: Benchmark; initial?: Benchmark }>()
  const [audit, setAudit] = useState<ReplayStudy>()
  const [dataset, setDataset] = useState('validation')
  const original = dataset === 'original'
  const validation = dataset === 'validation'
  const [initial, setInitial] = useState(false)
  const [error, setError] = useState('')
  const [cohort, setCohort] = useState<Cohort>('eval')
  const [mode, setMode] = useState<BenchMode>('local')
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [focus, setFocus] = useState<BenchCase>()
  useEffect(() => {
    api
      .consequences()
      .then(setAudit)
      .catch(() => setAudit(undefined))
  }, [])
  useEffect(() => {
    let active = true
    const currentRequest = validation ? api.validation() : api.benchmarks(original)
    const previousRequest = validation
      ? Promise.resolve(undefined)
      : api.benchmarks(original, true).catch(() => undefined)
    Promise.all([currentRequest, previousRequest])
      .then(([current, initial]) => {
        if (!active) return
        const match =
          initial &&
          initial.dataset_sha256 === current.dataset_sha256 &&
          initial.catalog_sha256 === current.catalog_sha256
        if (current.selection) setMode(current.selection.mode)
        setStudy({ current, initial: match ? initial : undefined })
      })
      .catch((e) => {
        if (active) setError(errorMessage(e))
      })
    return () => {
      active = false
    }
  }, [original, validation])
  if (error)
    return (
      <div className="stack">
        <Notice error>{error}</Notice>
        <button
          className="btn"
          onClick={() => {
            setDataset(validation ? 'holdout' : 'validation')
            setError('')
          }}
        >
          Try a different dataset
        </button>
      </div>
    )
  if (!study) return <Loading>Opening benchmark results</Loading>
  const data = initial && study.initial ? study.initial : study.current
  const group = data.splits[cohort]
  const earlier = study.initial?.splits[cohort].modes[mode]
  const prior = new Map(study.initial?.cases.map((r) => [r.id, r.results[mode]]))
  const cases = data.cases.filter((c) => c.split === cohort)
  const recovered = (c: BenchCase) =>
    c.results[mode].strict_correct && prior.get(c.id)?.strict_correct === false
  const lost = (c: BenchCase) => !c.results[mode].strict_correct && prior.get(c.id)?.strict_correct === true
  const rows = cases.filter(
    (c) =>
      [c.text, c.package, c.title, c.id, c.challenge, c.url]
        .join(' ')
        .toLowerCase()
        .includes(query.trim().toLowerCase()) &&
      (filter === 'all' ||
        (filter === 'miss' && !c.results[mode].strict_correct) ||
        (filter === 'ready' && c.expected.status === 'ready') ||
        (filter === 'outside' && c.expected.status !== 'ready') ||
        (filter === 'false' && c.expected.status !== 'ready' && c.results[mode].status === 'ready') ||
        (filter === 'recovered' && recovered(c)) ||
        (filter === 'lost' && lost(c))),
  )
  const companion = focus?.pair ? cases.find((c) => c.id === focus.pair) : undefined
  return (
    <div>
      <div className="bench-select">
        <label>
          Dataset
          <select
            aria-label="Dataset"
            value={dataset}
            onChange={(e) => {
              setStudy(undefined)
              setDataset(e.target.value)
              setCohort('eval')
              setMode('local')
              setFilter('all')
              setQuery('')
              setInitial(false)
            }}
          >
            <option value="validation">Final validation</option>
            <option value="holdout">v2 holdout</option>
            <option value="original">Original reports</option>
          </select>
        </label>
        {!validation && (
          <label>
            Planner version
            <select
              aria-label="Planner version"
              value={initial ? 'v1' : 'v2'}
              disabled={!study.initial}
              onChange={(e) => {
                setInitial(e.target.value === 'v1')
                setMode('local')
                setFilter('all')
              }}
            >
              <option value="v2">v2 · Current</option>
              {study.initial && <option value="v1">v1 · Initial</option>}
            </select>
          </label>
        )}
        <p className={validation ? 'full-intro' : ''}>
          {validation
            ? 'These reports were set aside before the evidence checks were finalized. The score counts a proposal as correct only when the test, inputs and reported version all match.'
            : original
              ? 'The initial evaluation exposed failure patterns that informed v2. Treat this set as regression coverage.'
              : 'These reports were held back during v2 development. The later Evidence check planner used them for development.'}
        </p>
        <button
          className="btn"
          onClick={() =>
            download(
              'still-broken-' + dataset + (validation ? '' : initial ? '-v1' : '-v2') + '.json',
              JSON.stringify(data, null, 2),
              'application/json',
            )
          }
        >
          <Download />
          Dataset & scores
        </button>
      </div>
      {!validation && (
        <nav className="tabs" aria-label="Case groups">
          {(Object.keys(cohorts) as Cohort[])
            .filter((k) => data.splits[k])
            .map((k) => (
              <button
                key={k}
                aria-current={cohort === k ? 'page' : undefined}
                onClick={() => {
                  setCohort(k)
                  setFilter('all')
                  setQuery('')
                }}
              >
                {cohorts[k]} <small>{data.splits[k].total}</small>
              </button>
            ))}
        </nav>
      )}
      <div className="results-stack">
        <Breakdown
          preferred={data.selection?.mode}
          mode={mode}
          pick={(m) => {
            setMode(m)
            setFilter('all')
          }}
          group={group}
        />
        {!initial && earlier && (
          <div className="score-change">
            <span>
              <strong>Exact decisions</strong> · {models[mode]}
            </span>
            <span>
              v1 {earlier.strict_correct}/{group.total} <ArrowRight /> v2 {group.modes[mode].strict_correct}/
              {group.total}
            </span>
            <div>
              {(['recovered', 'lost'] as const).map((k) => (
                <button
                  key={k}
                  aria-pressed={filter === k}
                  className={k === 'lost' ? 'fail' : 'pass'}
                  onClick={() => {
                    setQuery('')
                    setFilter(filter === k ? 'all' : k)
                  }}
                >
                  {cases.filter(k === 'lost' ? lost : recovered).length}{' '}
                  {k === 'lost' ? 'new misses' : 'recovered'}
                </button>
              ))}
            </div>
          </div>
        )}
        {data.selection?.review_only && (
          <div className="score-change">
            <span>
              <strong>Review required</strong>
            </span>
            <span>
              No planner stayed within the limit of {data.selection.maximum_false_ready} false proposals.
            </span>
            <button
              onClick={() => {
                setFilter(filter === 'false' ? 'all' : 'false')
                setQuery('')
              }}
              aria-pressed={filter === 'false'}
            >
              {filter === 'false' ? 'Show all cases' : 'See false proposals'}
              <ChevronRight />
            </button>
          </div>
        )}
        {validation && audit && mode !== 'device' && (
          <Implications
            audit={audit}
            mode={mode}
            open={() => setFocus(cases.find((c) => c.id === 'quoted-key'))}
          />
        )}
        {data.device_warning && <Notice>{data.device_warning}</Notice>}
        <details className="methodology panel">
          <summary>
            How to read these results <ChevronRight />
          </summary>
          <div className="prose">
            <p>{data.description}</p>
            {data.local_model && (
              <p>
                The classifier uses {data.local_model.examples} authored training examples. Model ID{' '}
                <code>{data.local_model.version}</code>.
              </p>
            )}
            <p>
              Current group includes {group.from_github} summaries of public reports and {group.synthetic}{' '}
              synthetic cases. Only report text and the catalog reach the planners. No package hint is
              supplied. Supported families are known in advance. The evaluation uses distinct wording and
              tests routing within this catalog.
            </p>
            {validation && (
              <p>
                <b>Plan precision</b> divides fully correct proposals by all ready proposals. A planner can
                score well by declining often, so check how many supported tests it recognizes. Select a
                planner to inspect its individual decisions.
              </p>
            )}
            {data.selection && (
              <p>
                <b>Default selection</b> requires at least {data.selection.minimum_supported} correctly
                selected operations and {data.selection.minimum_exact} exact plans, with at most{' '}
                {data.selection.maximum_false_ready} proposals outside scope. Evidence check must also match
                or beat the standalone planners on precision.{' '}
                {data.selection.review_only
                  ? 'No planner met all thresholds. The local classifier remains available for review.'
                  : 'These thresholds were chosen before scoring this set.'}
              </p>
            )}
            {!validation && (
              <p>
                <b>Balanced accuracy</b> gives equal weight to selecting the correct test on supported reports
                and avoiding execution on the rest. An exact match also requires the expected decision, inputs
                and release number. All-positive groups show selection accuracy instead.
              </p>
            )}
            <p>
              <b>Limits</b> · Small, curated sample with no production traffic. The models share parameter
              extraction and validation rules. Development cases informed the design. Variants test related
              wording and inputs, so their scores are separate.
            </p>
            {data.device_info && (
              <p>Recorded on {data.device_info}. Model behavior can change between systems.</p>
            )}
            <code>Dataset SHA-256 · {data.dataset_sha256}</code>
          </div>
        </details>
        <article className="panel case-list">
          <div className="panel-head">
            <h2>{models[mode]}</h2>
            <div className="actions">
              <label className="search-field">
                <Search />
                <input
                  aria-label="Search cases"
                  placeholder="Search cases"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <select value={filter} aria-label="Filter cases" onChange={(e) => setFilter(e.target.value)}>
                <option value="all">All cases</option>
                <option value="miss">Not exact</option>
                <option value="ready">Supported</option>
                <option value="outside">Should abstain</option>
                <option value="false">False proposals</option>
                {!initial && earlier && (
                  <>
                    <option value="recovered">Recovered in v2</option>
                    <option value="lost">New misses in v2</option>
                  </>
                )}
              </select>
            </div>
          </div>
          <div className="bench-header">
            <span>Report</span>
            <span>Planner choice</span>
            <span>Score</span>
          </div>
          {rows.map((r) => (
            <button key={r.id} className="bench-row" onClick={() => setFocus(r)}>
              <span>
                <strong>{r.title}</strong>
                <small>
                  {r.package} · {r.origin === 'github' ? 'Public report' : 'Synthetic'}
                </small>
              </span>
              <code>{describe(r.results[mode])}</code>
              <Score a={r.results[mode]} />
              <ChevronRight />
            </button>
          ))}
          {!rows.length && <p className="empty">No cases match these filters.</p>}
        </article>
      </div>
      {focus && (
        <Dialog
          key={focus.id}
          title={focus.title}
          kicker={focus.package + ' · ' + cohorts[cohort]}
          onClose={() => setFocus(undefined)}
          className="drawer"
        >
          <div className="dialog-body stack">
            <div>
              <h3>Planner input</h3>
              <blockquote>{focus.text}</blockquote>
              {focus.url && <External href={focus.url}>Original issue</External>}
            </div>
            <div>
              <h3>Expected decision</h3>
              <code>{describe(focus.expected)}</code>
              {focus.expected.probe_id && (
                <p className="small-code">
                  {JSON.stringify(focus.expected.params)} ·{' '}
                  {focus.expected.reported_version ?? 'No reported version'}
                </p>
              )}
              <p>{focus.reason}</p>
            </div>
            {companion && (
              <button className="compare" onClick={() => setFocus(companion)}>
                <span>Compare paired report</span>
                <Score a={companion.results[mode]} />
                <ArrowRight />
              </button>
            )}
            {(Object.keys(focus.results) as BenchMode[]).map((k) => {
              const out = focus.results[k]
              return (
                <div key={k} className="case-decision">
                  <div className="flex-between">
                    <h3>{models[k]}</h3>
                    <Score a={out} />
                  </div>
                  <code>{describe(out)}</code>
                  {out.probe_id && (
                    <p className="small-code">
                      {JSON.stringify(out.params)} · {out.reported_version ?? 'No reported version'}
                    </p>
                  )}
                  {!initial && prior.get(focus.id) && k === mode && (
                    <p>
                      v1 chose {describe(prior.get(focus.id)!)} · {scoreLabel(prior.get(focus.id)!)}
                    </p>
                  )}
                  {validation && audit && k !== 'device' && (
                    <ProposalOutcome audit={audit} mode={k} id={focus.id} />
                  )}
                  {out.errors.map((s, i) => (
                    <p key={i}>{s}</p>
                  ))}
                </div>
              )
            })}
          </div>
          <footer className="dialog-actions">
            <button
              className="btn primary"
              onClick={() => {
                compose({ report: { title: '', body: focus.text, origin: 'benchmark' } })
                setFocus(undefined)
              }}
            >
              Try this report
              <ArrowRight />
            </button>
          </footer>
        </Dialog>
      )}
    </div>
  )
}
