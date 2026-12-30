import { useEffect, useState } from 'react'
import { ArrowRight, ChevronRight, Download, Layers2 } from 'lucide-react'
import { api, download } from './api'
import type { Advice, AdviceStudy, Arm, BenchCase, ComposerSeed } from './types'
import { cls, Dialog, errorMessage, External, Loading, Notice, pretty, Status } from './ui'

const arms: Record<Arm, string> = {
  report: 'Model · report only',
  evidence: 'Model · with results',
  policy: 'Rules · with results',
}
const keys = Object.keys(arms) as Arm[]
const action = (choice: Advice) => (choice.candidate ? 'Try ' + choice.candidate : pretty(choice.code))

export function ReleaseStudy({ compose }: { compose: (s: ComposerSeed) => void }) {
  const [study, setStudy] = useState<AdviceStudy>()
  const [cases, setCases] = useState<BenchCase[]>([])
  const [error, setError] = useState('')
  const [focus, setFocus] = useState<BenchCase>()
  const [show, setShow] = useState('all')
  useEffect(() => {
    Promise.all([api.decisions(), api.validation()])
      .then(([data, labels]) => {
        if (data.dataset_sha256 !== labels.dataset_sha256)
          throw new Error('The decision study and reports do not match.')
        setCases(labels.cases.filter((c) => data.cases[c.id]))
        setStudy(data)
      })
      .catch((e) => setError(errorMessage(e)))
  }, [])
  if (error) return <Notice error>{error}</Notice>
  if (!study) return <Loading>Checking the recorded predictions</Loading>
  const rows = cases.filter((c) => {
    const row = study.cases[c.id]
    return (
      show === 'all' ||
      (show === 'upgrades' && row.reference.candidate) ||
      (show === 'changes' && action(row.results.report) !== action(row.results.evidence))
    )
  })
  const focused = focus ? study.cases[focus.id] : undefined
  const { report, evidence, policy } = study.modes
  return (
    <div className="results-stack">
      <div className="study-intro">
        <p>
          Each method received the same {study.total} approved test plans. The task was to choose an action
          and, when warranted, the first eligible release. The two model runs used Apple Foundation Models.
        </p>
        <button
          className="btn"
          onClick={() => download('release-study.json', JSON.stringify(study, null, 2), 'application/json')}
        >
          <Download />
          Study data
        </button>
      </div>
      <article className="panel scoring">
        <div className="panel-head">
          <h2>
            <Layers2 />
            Exact release decisions
          </h2>
          <span className="muted">{study.release_rows} release runs</span>
        </div>
        <div className="arm-list">
          {keys.map((k) => {
            const m = study.modes[k]
            return (
              <div key={k}>
                <span>{arms[k]}</span>
                <div className="meter" aria-hidden="true">
                  <span style={{ width: (100 * m.exact) / study.total + '%' }} />
                </div>
                <b>
                  {m.exact} / {study.total}
                </b>
              </div>
            )
          })}
        </div>
        <div className="specific-scores">
          <div>
            <span>Upgrades in reference</span>
            <b>
              {study.reference_upgrades} / {study.total}
            </b>
          </div>
          <div>
            <span>Model upgrades without results</span>
            <b>{report.upgrades}</b>
          </div>
          <div>
            <span>Model upgrades with results</span>
            <b>{evidence.upgrades}</b>
          </div>
          <div>
            <span>Wrong upgrades from rules</span>
            <b>
              {policy.incorrect_upgrades} / {policy.upgrades}
            </b>
          </div>
        </div>
        <p className="paired-score">
          The model chose “inconclusive” {report.distribution.inconclusive} times without observations and{' '}
          {evidence.distribution.inconclusive} times with them. Adding results changed {study.changed}{' '}
          decisions. Neither model run recommended an upgrade, so its precision on upgrades cannot be
          calculated.
        </p>
      </article>
      <details className="methodology panel">
        <summary>
          What did each method see?
          <ChevronRight />
        </summary>
        <div className="prose">
          <p>
            Both model inputs included the report, reviewed test, parameters, releases, compatibility
            information and allowed actions. The second also included the measured checks. Each prediction
            used a fresh session and the same instructions.
          </p>
          <p>
            The rules received verified release observations. They checked for a prior failure, passing
            controls, later regressions and eligibility. The runner recorded {study.symptoms} symptom checks
            and {study.controls} controls.
          </p>
          <p>
            These {study.total} reports span ten known operations.{' '}
            {cases.filter((c) => c.origin === 'github').length} are summaries of public issues. The rest are
            synthetic. Plans were supplied from the labels, so this experiment isolates the release decision
            and leaves out planner mistakes.
          </p>
          <p>
            One model, one structured prompt and a small test set. “Inconclusive” means a required release or
            observation is missing. A separate “uncertain” option allowed abstention. The result cannot be
            generalized to other models or measured as time saved.
          </p>
          <p>
            {study.device_meta.engine} · {study.device_meta.system} · Python {study.device_meta.python} ·{' '}
            {study.device_meta.completed_utc.slice(0, 10)}
          </p>
        </div>
      </details>
      <article className="panel case-list">
        <div className="panel-head">
          <h2>Decision by report</h2>
          <select
            aria-label="Filter release decisions"
            value={show}
            onChange={(e) => setShow(e.target.value)}
          >
            <option value="all">All decisions</option>
            <option value="upgrades">Upgrade warranted</option>
            <option value="changes">Model changed its answer</option>
          </select>
        </div>
        <div className="bench-header advice-grid">
          <span>Report</span>
          <span>Report only</span>
          <span>With results</span>
          <span>Rules</span>
        </div>
        {rows.map((r) => {
          const item = study.cases[r.id]
          return (
            <button key={r.id} className="bench-row advice-grid" onClick={() => setFocus(r)}>
              <span>
                <strong>{r.title}</strong>
                <small>
                  {r.package} · Reference · {action(item.reference)}
                </small>
              </span>
              {keys.map((k) => (
                <span key={k} className={cls('choice', item.results[k].correct ? 'pass' : 'neutral')}>
                  <small>{arms[k]}</small>
                  {action(item.results[k])}
                </span>
              ))}
              <ChevronRight />
            </button>
          )
        })}
      </article>
      {focus && focused && (
        <Dialog
          title={focus.title}
          onClose={() => setFocus(undefined)}
          className="drawer"
          kicker="Approved plan"
        >
          <div className="dialog-body stack">
            <div>
              <h3>Report</h3>
              <blockquote>{focus.text}</blockquote>
              {focus.url && <External href={focus.url}>Original issue</External>}
            </div>
            <div>
              <h3>Reference decision</h3>
              <p>{action(focused.reference)}</p>
              <code>
                {focused.probe_id} · {JSON.stringify(focus.expected.params)}
              </code>
            </div>
            <div>
              <h3>Observed releases</h3>
              <div className="arm-results">
                {Object.entries(focused.observations).map(([v, r]) => (
                  <div className="flex-between" key={v}>
                    <code>{v}</code>
                    <Status value={r.status} />
                  </div>
                ))}
              </div>
            </div>
            <div>
              <h3>Decisions</h3>
              <div className="arm-results">
                {keys.map((k) => (
                  <div key={k} className="flex-between">
                    <span>{arms[k]}</span>
                    <b className={focused.results[k].correct ? 'pass' : 'neutral'}>
                      {action(focused.results[k])}
                    </b>
                  </div>
                ))}
              </div>
            </div>
            <p className="muted">
              Review or edit the labeled inputs before rerunning this case with your local Python
              installation.
            </p>
          </div>
          <div className="dialog-actions">
            <button
              className="btn primary"
              onClick={() => {
                compose({
                  report: { title: '', body: focus.text, package: focus.package, origin: 'benchmark' },
                  selection: {
                    probe_id: focused.probe_id,
                    params: focus.expected.params,
                    versions: Object.keys(focused.observations),
                    reported: focus.expected.reported_version,
                    target_python: study.device_meta.python.split('.').slice(0, 2).join('.'),
                  },
                })
                setFocus(undefined)
              }}
            >
              Review this test
              <ArrowRight />
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}
