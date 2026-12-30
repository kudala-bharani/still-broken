import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, CircleHelp, Download, FileText, ListChecks, Play, Sparkles } from 'lucide-react'
import { api, download, pythonHints, runId } from './api'
import { OptionInputs } from './Composer'
import { MatrixPanel } from './Matrix'
import { scopeFor } from './review'
import type { Decision, Evidence, Params, PilotAnswer, PilotPacket, PilotTask, Plan, Studio } from './types'
import { CodeBlock, Dialog, errorMessage, Loading, Notice } from './ui'
import './pilot.css'

type Session = Omit<PilotPacket, 'tasks'> & { session_id: string; answers: PilotAnswer[] }
type Measurement = Pick<Evidence, 'matrix' | 'test'> & Pick<Decision, 'warnings'>
const actions: Record<Decision['code'], string> = {
  verified: 'Suggest an eligible passing version',
  reproduced: 'The newest release tested still fails',
  partial: 'The newest release tested still has a partial failure',
  not_reproduced: 'The reported failure did not reproduce',
  limited: 'The checks passed but no upgrade is eligible',
  inconclusive: 'The release evidence is incomplete',
}

function Instructions() {
  return (
    <details className="pilot-guide">
      <summary>
        <CircleHelp />
        Decision guide
      </summary>
      <p>
        Choose a test that checks the reported behavior. Ask for details if the report is ambiguous. Choose
        outside scope if the library cannot measure the symptom.
      </p>
      <p>
        For a usable upgrade, first reproduce a failure. Pick the earliest eligible release after the last
        failure where all checks pass and stay passing. Ignore withdrawn releases and check the Python
        requirement.
      </p>
      <p>
        If the reported release is missing, choose incomplete evidence. A failure in setup or controls cannot
        establish a bug. A partial failure means only some symptom checks still fail.
      </p>
    </details>
  )
}

// Count wall time and hidden-tab time separately. Exclude the breaks between
// tasks. A visible idle tab still contributes to elapsed time.
function useTaskClock() {
  const [start] = useState(() => performance.now())
  const hiddenAt = useRef<number | null>(document.hidden ? start : null)
  const hidden = useRef(0)
  useEffect(() => {
    const change = () => {
      const now = performance.now()
      if (document.hidden) hiddenAt.current ??= now
      else if (hiddenAt.current !== null) {
        hidden.current += now - hiddenAt.current
        hiddenAt.current = null
      }
    }
    document.addEventListener('visibilitychange', change)
    return () => document.removeEventListener('visibilitychange', change)
  }, [])
  return () => {
    const now = performance.now()
    const elapsed_ms = Math.max(1, Math.round(now - start))
    const lost = hidden.current + (hiddenAt.current === null ? 0 : now - hiddenAt.current)
    return { elapsed_ms, hidden_ms: Math.min(elapsed_ms, Math.round(lost)) }
  }
}

function Task({
  studio,
  task,
  number,
  submit,
}: {
  studio: Studio
  task: PilotTask
  number: number
  submit: (a: PilotAnswer) => void
}) {
  const time = useTaskClock()
  const assisted = task.arm === 'assisted'
  const [proposal, setProposal] = useState<Plan>()
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [selected, setSelected] = useState('')
  const [params, setParams] = useState<Params>({})
  const [measurement, setMeasurement] = useState<Measurement>()
  const [runs, setRuns] = useState(0)
  const [reported, setReported] = useState('')
  const [target, setTarget] = useState('3.12')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [action, setAction] = useState<PilotAnswer['action'] | ''>('')
  const [candidate, setCandidate] = useState('')
  const [test, setTest] = useState(false)
  const probe = studio.catalog.find((item) => item.id === selected)
  const blocked = busy || (assisted && !proposal)
  const abstain = action === 'clarify' || action === 'unsupported' || action === 'skip'
  const valid = abstain || !!(action && measurement && (action !== 'verified' || candidate))
  useEffect(() => {
    if (!assisted) return
    let active = true
    api
      .plan({ title: '', body: task.body }, 'local')
      .then((plan) => {
        if (!active) return
        setProposal(plan)
        const hints = pythonHints({ title: '', body: task.body })
        if (hints.length === 1 && studio.targets.includes(hints[0])) setTarget(hints[0])
        setReported(plan.reported_version ?? '')
        if (plan.status === 'ready' && plan.probe_id) {
          setSelected(plan.probe_id)
          setParams(plan.params)
        }
      })
      .catch(() => {
        if (active) setFailed(true)
      })
    return () => {
      active = false
    }
  }, [assisted, task, retry])
  function revise(id: string, values: Params) {
    setSelected(id)
    setParams(values)
    setAction('')
    setCandidate('')
    setMeasurement(undefined)
    setError('')
  }
  async function check() {
    if (!probe || blocked) return
    setBusy(true)
    setMeasurement(undefined)
    setError('')
    setAction('')
    setCandidate('')
    try {
      const result = await api.check(probe.id, params, reported || null, target)
      setMeasurement(result)
      setRuns((n) => n + 1)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  function finish() {
    if (!valid || !action || blocked) return
    submit({
      id: task.id,
      arm: task.arm,
      action,
      choice: abstain ? action : selected,
      candidate: action === 'verified' ? candidate : null,
      runs,
      ...time(),
    })
  }
  return (
    <div className="pilot-grid">
      <div className="stack">
        <article className="panel pilot-card stack">
          <span className="eyebrow">
            <FileText />
            Synthetic report · {number}
          </span>
          <h1>What would you advise?</h1>
          <p className="plain-text">{task.body}</p>
          <Instructions />
        </article>
        {assisted && (
          <article className="proposal">
            <span className="eyebrow">
              <Sparkles />
              Local classifier
            </span>
            {proposal ? (
              <>
                <h2>
                  {proposal.status === 'ready'
                    ? studio.catalog.find((p) => p.id === proposal.probe_id)?.label
                    : proposal.status === 'clarify'
                      ? 'Ask for details'
                      : 'Outside scope'}
                </h2>
                <p>
                  {proposal.explanation} {proposal.question}
                </p>
                {proposal.evidence[0] && <blockquote>{proposal.evidence[0]}</blockquote>}
                <small>
                  Check this suggestion against the report. You can choose any test or decline to run one.
                </small>
              </>
            ) : failed ? (
              <>
                <p>Could not get the local proposal.</p>
                <button
                  className="btn"
                  onClick={() => {
                    setFailed(false)
                    setRetry((n) => n + 1)
                  }}
                >
                  Retry
                </button>
              </>
            ) : (
              <Loading>Reading the report</Loading>
            )}
          </article>
        )}
      </div>
      <div className="stack">
        <fieldset disabled={blocked} className="panel pilot-card stack">
          <label>
            Choose a test
            <select
              aria-label="Choose a test"
              value={selected}
              onChange={(e) => {
                const id = e.target.value
                const item = studio.catalog.find((p) => p.id === id)
                if (!item) setReported('')
                else if (probe?.package !== item.package)
                  setReported(item.package === proposal?.package ? (proposal?.reported_version ?? '') : '')
                revise(id, proposal?.probe_id === id ? proposal.params : (item?.defaults ?? {}))
              }}
            >
              <option value="">No test selected</option>
              {studio.catalog.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.package} · {p.label}
                </option>
              ))}
            </select>
          </label>
          {probe ? (
            <>
              <p className="muted">{scopeFor(probe)}</p>
              <OptionInputs
                probe={probe}
                plan={proposal}
                params={params}
                change={(v) => revise(selected, v)}
              />
              <div className="field-pair">
                <label>
                  Reported release
                  <input
                    type="text"
                    value={reported}
                    placeholder="Unknown"
                    maxLength={14}
                    onChange={(e) => {
                      setReported(e.target.value)
                      revise(selected, params)
                    }}
                  />
                </label>
                <label>
                  Python target
                  <select
                    aria-label="Python target"
                    value={target}
                    onChange={(e) => {
                      setTarget(e.target.value)
                      revise(selected, params)
                    }}
                  >
                    {studio.targets.map((v) => (
                      <option value={v} key={v}>
                        Python {v}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <small>
                The target filters release metadata. All checks run on this machine. Enter sample data only.
              </small>
              <div className="flex-between">
                <small>
                  {probe.releases.length} releases · Python {studio.python}
                </small>
                <button className="btn strong" disabled={blocked} onClick={check}>
                  {busy ? (
                    <Loading>Testing</Loading>
                  ) : (
                    <>
                      <Play />
                      {measurement ? 'Run again' : 'Run checks'}
                    </>
                  )}
                </button>
              </div>
            </>
          ) : (
            <p className="muted">
              Run any suitable check, or choose a response below if the library cannot answer this report.
            </p>
          )}
          {error && <Notice error>{error}</Notice>}
        </fieldset>
        {measurement && (
          <>
            <MatrixPanel
              matrix={measurement.matrix}
              decision={{ candidate: null, warnings: measurement.warnings }}
              showTest={() => setTest(true)}
            />
            {reported && !measurement.matrix.releases.some((r) => r.version === reported) && (
              <Notice>{reported} is outside the tested release set.</Notice>
            )}
            {measurement.warnings.some((w) => w.kind === 'python' || w.kind === 'error') && (
              <Notice>
                <span>
                  {measurement.warnings
                    .filter((w) => w.kind === 'python' || w.kind === 'error')
                    .map((w) => w.message)
                    .join(' ')}
                </span>
              </Notice>
            )}
          </>
        )}
        <fieldset disabled={blocked} className="panel pilot-card stack">
          <label>
            Your response
            <select
              aria-label="Your response"
              value={action}
              onChange={(e) => {
                setAction(e.target.value as PilotAnswer['action'])
                setCandidate('')
              }}
            >
              <option value="">Choose a response…</option>
              <option value="clarify">Ask for more detail</option>
              <option value="unsupported">Outside the test library</option>
              <optgroup label="After running a test">
                {Object.entries(actions).map(([k, v]) => (
                  <option key={k} disabled={!measurement} value={k}>
                    {v}
                  </option>
                ))}
              </optgroup>
              <option value="skip">Skip this report</option>
            </select>
          </label>
          {action === 'verified' && (
            <label>
              Which release?
              <select
                aria-label="Which release?"
                value={candidate}
                onChange={(e) => setCandidate(e.target.value)}
              >
                <option value="">Select a version…</option>
                {measurement?.matrix.releases.map((r) => (
                  <option value={r.version} key={r.version}>
                    {r.version}
                    {r.yanked ? ' · Yanked' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="flex-between">
            <small>Answers are final.</small>
            <button className="btn primary" disabled={!valid || blocked} onClick={finish}>
              Record answer
              <ArrowRight />
            </button>
          </div>
        </fieldset>
      </div>
      {test && measurement && (
        <Dialog title="Reproduction test" className="wide" onClose={() => setTest(false)}>
          <div className="dialog-body">
            <CodeBlock source={measurement.test} />
          </div>
        </Dialog>
      )}
    </div>
  )
}

export default function Pilot({ studio }: { studio: Studio }) {
  const preset = new URLSearchParams(location.search).get('pilot') ?? ''
  const [schedule, setSchedule] = useState(/^[ABCD]$/.test(preset) ? preset : 'A')
  const [packet, setPacket] = useState<PilotPacket>()
  const [session, setSession] = useState<Session>()
  const [practice, setPractice] = useState(false)
  const [busy, setBusy] = useState(false)
  const [paused, setPaused] = useState(false)
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const step = session?.answers.length ?? 0
  const task = packet?.tasks[step]
  useEffect(() => {
    document.title = 'Reviewer pilot · Still Broken?'
    window.scrollTo(0, 0)
    document.querySelector<HTMLElement>('.pilot-main')?.focus({ preventScroll: true })
  }, [step, paused, packet])
  async function start(testing: boolean) {
    setBusy(true)
    setError('')
    try {
      const batch = await api.pilot(schedule)
      setPacket(batch)
      setPractice(testing)
      setSession({
        schema: 1,
        study_id: batch.study_id,
        schedule: batch.schedule,
        session_id: runId(),
        answers: [],
      })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }
  function reset() {
    setPacket(undefined)
    setSession(undefined)
    setPractice(false)
    setPaused(false)
    setConfirm(false)
  }
  return (
    <div className="pilot-page">
      <header className="pilot-head">
        <div>
          <img src="/favicon.svg" alt="" />
          Still Broken?
          <span className="vline" /> <span>{practice ? 'Practice' : 'Reviewer pilot'}</span>
        </div>
        {session && (
          <button className="btn" onClick={() => setConfirm(true)}>
            End session
          </button>
        )}
      </header>
      <main className="pilot-main" tabIndex={-1}>
        {session && packet ? (
          <>
            <div className="pilot-progress">
              <div className="flex-between">
                <strong>
                  {!task ? 'All reports complete' : 'Report ' + (step + 1) + ' of ' + packet.tasks.length}
                </strong>
                <span>
                  {task && !paused
                    ? task.arm === 'manual'
                      ? 'Manual review'
                      : 'Assisted review'
                    : 'Schedule ' + schedule}
                </span>
              </div>
              <div aria-hidden="true">
                {packet.tasks.map((t, i) => (
                  <i className={i < step ? 'complete' : i === step && !paused ? 'current' : ''} key={t.id} />
                ))}
              </div>
            </div>
            {!task ? (
              <div className="panel pilot-card center-card stack">
                <span className="eyebrow">
                  <Check />
                  Complete
                </span>
                <h1>{practice ? 'Practice complete' : 'Your session is ready'}</h1>
                {practice ? (
                  <p>
                    Practice answers stay in this tab and cannot be exported. Familiarity with these reports
                    affects future reviews. Use new participants for the study.
                  </p>
                ) : (
                  <>
                    <p>
                      Your file contains a random session ID, task IDs, assigned conditions, choices,
                      versions, timings and run counts. It omits issue text and input values. Nothing has been
                      sent.
                    </p>
                    <button
                      className="btn primary"
                      onClick={() =>
                        download(
                          'review-' + session.session_id + '.json',
                          JSON.stringify(session, null, 2),
                          'application/json',
                        )
                      }
                    >
                      <Download />
                      Download session JSON
                    </button>
                  </>
                )}
                <button className="btn" onClick={() => setConfirm(true)}>
                  Clear answers
                </button>
              </div>
            ) : paused ? (
              <div className="panel pilot-card center-card stack">
                <span className="eyebrow">
                  <Check />
                  Answer recorded
                </span>
                <h1>Ready for the next report?</h1>
                <p>This break is untimed. The next timer starts when the report appears.</p>
                <button className="btn primary" onClick={() => setPaused(false)}>
                  Next report <ArrowRight />
                </button>
              </div>
            ) : (
              <Task
                key={task.id}
                task={task}
                studio={studio}
                number={step + 1}
                submit={(answer) => {
                  setSession({ ...session, answers: [...session.answers, answer] })
                  setPaused(true)
                }}
              />
            )}
          </>
        ) : (
          <div className="panel pilot-card center-card stack">
            <span className="eyebrow">
              <ListChecks />
              Reviewer pilot
            </span>
            <h1>Review eight bug reports</h1>
            <p>
              Choose a test and decide how to respond to each synthetic report. You can ask for more detail,
              mark it outside the library or skip it. No reply is posted.
            </p>
            <p>
              Four reports include an AI suggestion. For the other four, choose a test yourself. Both use the
              same release checks. The app hides its recommendation.
            </p>
            <Instructions />
            <label>
              Schedule
              <select
                aria-label="Schedule"
                value={schedule}
                onChange={(e) => setSchedule(e.target.value)}
                disabled={busy}
              >
                {['A', 'B', 'C', 'D'].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
              <small>Use the schedule assigned by your facilitator. For practice you can pick any.</small>
            </label>
            <p className="muted">
              Starting records your choices, time on each report, time in hidden tabs and the number of runs
              in memory. No names or typed inputs go into the session file. End or reload to discard. Only you
              can download the file. Practice disables export.
            </p>
            {error && <Notice error>{error}</Notice>}
            <div className="actions">
              <button className="btn primary" disabled={busy} onClick={() => start(false)}>
                Start review <ArrowRight />
              </button>
              <button className="btn" disabled={busy} onClick={() => start(true)}>
                Practice
              </button>
            </div>
          </div>
        )}
      </main>
      {confirm && (
        <Dialog title="Discard this session?" onClose={() => setConfirm(false)}>
          <div className="dialog-body">
            <p>
              All answers in this tab will be removed. Downloads you already saved will stay on your device.
            </p>
          </div>
          <footer className="dialog-actions">
            <button className="btn" onClick={() => setConfirm(false)}>
              Cancel
            </button>
            <button className="btn danger" onClick={reset}>
              Discard session
            </button>
          </footer>
        </Dialog>
      )}
    </div>
  )
}
