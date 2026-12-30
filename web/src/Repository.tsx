import { Activity as KeepState, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronRight,
  CircleStop,
  Cpu,
  FileInput,
  FileText,
  FolderOpen,
  GitBranch,
  GitCompareArrows,
  Github,
  Loader2,
  Plus,
  ShieldCheck,
} from 'lucide-react'
import { cls, errorMessage, External, ms, Notice } from './ui'
import type { Report } from './types'
import {
  connect,
  emptyInput,
  inputFrom,
  modelName,
  pending,
  runnerName,
  sameInput,
  type Analysis,
  type Input,
  type Plan,
  type Prepared,
  type RepositoryConfig,
  type Result,
  type Task,
} from './repoApi'
import {
  expectationOrigin,
  selectedPlan,
  type Choice,
  type EditorReport,
  type MeasuredSide,
} from './repoOrigin'
import { RepoSource } from './RepoSource'
import { RepoReview, Trace } from './RepoReview'
import { RepoEvidence } from './RepoEvidence'
import { ActivityDialog, CasesDialog, ImportDialog, ProjectDialog } from './RepoDialogs'
import './repository.css'

type Phase = 'report' | 'review' | 'evidence'
type Panel = 'project' | 'activity' | 'import' | 'cases' | null
const stages: Phase[] = ['report', 'review', 'evidence']
const blank = { title: '', body: '' }
// An editable teaching example in the case picker. The planner receives
// only the same title and body a person could paste into the editor.
const pairedExample: Report = {
  title: 'Zero is missing in Turkish',
  body: [
    'Expected output',
    '0 -> sıfır',
    '',
    'Actual output',
    "0 -> ''",
    '',
    'Steps to reproduce',
    '```python',
    'from num2words import num2words',
    "num2words(0, lang='tr')",
    '```',
  ].join('\n'),
}
const receiptId = (text: string) => (text ? (JSON.parse(text).sha256 as string) : undefined)

// Activity retains the comparison digest. An observed mismatch is never a replacement baseline.
function referenceFor(result: Result, current: string, archived?: string) {
  const target = result.replay_sha256
  if (target && receiptId(current) === target) return current
  if (target && archived && receiptId(archived) === target) return archived
  if (result.replayed === false && target !== result.receipt.sha256) return ''
  return result.receipt_text
}

type Props = {
  config: RepositoryConfig
  go: (s: string) => void
  page?: string
}
export default function Repository(props: Props) {
  const [active, switchTo] = useState<RepositoryConfig>()
  function change(next?: RepositoryConfig) {
    switchTo(next)
    window.scrollTo(0, 0)
    window.requestAnimationFrame(() =>
      document
        .querySelector<HTMLElement>('.repo:not([hidden]) .repo-head h1')
        ?.focus({ preventScroll: true }),
    )
  }
  return (
    <>
      <KeepState mode={active ? 'hidden' : 'visible'}>
        <Workbench {...props} change={change} />
      </KeepState>
      {active && <Workbench config={active} go={props.go} change={change} />}
    </>
  )
}

function Workbench({ config, go, page, change }: Props & { change: (next?: RepositoryConfig) => void }) {
  const send = useMemo(() => connect(config.token, config.scope), [config.token, config.scope])
  const archived = page === 'new' ? undefined : config.replay
  const preset = config.example && page !== 'new' ? (config.model ? 1 : 0) : -1
  const issue = page === 'new' ? undefined : config.starting_issue
  const initialReport = issue ? { title: issue.title, body: issue.body, issueUrl: issue.url } : undefined
  const [report, setReport] = useState<EditorReport>(initialReport ?? config.examples[preset] ?? blank)
  const unedited = !!issue && report.title === issue.title && report.body === issue.body
  const [sample, setSample] = useState(preset)
  const [useModel, setUseModel] = useState(Boolean(config.model))
  const [findEvidence, setFindEvidence] = useState(false)
  const evidenceHint = useId()
  const [phase, setPhase] = useState<Phase>(archived ? 'review' : 'report')
  const [dialog, setDialog] = useState<Panel>(page === 'activity' ? 'activity' : null)
  const [task, setTask] = useState<Task>()
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [analysis, setAnalysis] = useState<Analysis>()
  const [where, pin] = useState<Prepared['at']>()
  const [input, setInput] = useState<Input>(archived ? inputFrom(archived.draft) : emptyInput)
  const [refresh, setRefresh] = useState(0)
  const [receipt, setReceipt] = useState(archived?.receipt ?? '')
  const [unmatched, setUnmatched] = useState<File>()
  const [choice, setChoice] = useState<Choice>(archived ? 'saved' : 'manual')
  const [origin, setOrigin] = useState('')
  const [lastResult, setResult] = useState<Result>()
  const [recovery, setRecovery] = useState(false)
  const busy = sending || Boolean(task)
  const file = useRef<HTMLInputElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const action = useRef(false)
  // An Activity entry can outlive the file it was compared with. Keep its identity
  // through edits and undo, but never show evidence for a different draft.
  const result = lastResult && sameInput(input, lastResult.draft) ? lastResult : undefined
  const missingReceipt =
    lastResult?.replay_sha256 && !referenceFor(lastResult, receipt, archived?.receipt)
      ? { sha256: lastResult.replay_sha256, draft: lastResult.draft, open: () => file.current?.click() }
      : undefined
  const taskId = task?.id
  const current = stages.indexOf(phase)
  const query = phase === 'report' ? report.title + '\n' + report.body : !analysis ? input.call : ''
  const focus = phase === 'evidence' ? result?.draft.at : phase === 'review' ? where : undefined

  const move = useCallback((to: Phase) => {
    pin(undefined)
    setPhase(to)
    setUnmatched(undefined)
    setError('')
    setMessage('')
    setRefresh((val) => val + 1)
    window.scrollTo(0, 0)
    window.requestAnimationFrame(() => heading.current?.focus({ preventScroll: true }))
  }, [])

  function reset(next: EditorReport = blank) {
    setDialog(null)
    changeReport(next)
    move('report')
  }
  const done = useCallback(
    (job: Task, restored = false) => {
      setDialog(null)
      setTask(undefined)
      setRecovery(false)
      setError('')
      setMessage('')
      if (job.state === 'failed') {
        setError(job.error ?? 'The task failed. Try again.')
        setRefresh((v) => v + 1)
        return
      }
      if (job.state === 'cancelled') {
        setMessage('Stopped. You can change the inputs and try again.')
        setRefresh((v) => v + 1)
        return
      }
      if (job.state !== 'done' || !job.result) return
      if (job.kind === 'investigate') {
        const record = job.result as Analysis
        setReport((current) =>
          !restored &&
          current.issueUrl &&
          current.title === record.report.title &&
          current.body === record.report.body
            ? current
            : record.report,
        )
        setAnalysis(record)
        setChoice(record.plan ?? 'manual')
        setInput(record.draft ? inputFrom(record.draft) : emptyInput)
        setResult(undefined)
        setReceipt('')
        setOrigin('')
        if (restored) setSample(-1)
        move('review')
      } else {
        const evidence = job.result as Result
        if (restored) {
          setAnalysis(undefined)
          setChoice('unknown')
          setReport(blank)
          setSample(-1)
          setReceipt((current) =>
            evidence.replayed === undefined ? '' : referenceFor(evidence, current, archived?.receipt),
          )
          setOrigin('')
        }
        setResult(evidence)
        setInput(inputFrom(evidence.draft))
        move('evidence')
      }
    },
    [move, archived?.receipt],
  )

  useEffect(() => {
    if (!taskId) return
    const ctrl = new AbortController()
    let timer: number | undefined
    async function poll() {
      try {
        const next = await send<Task>('job', { id: taskId }, ctrl.signal)
        if (ctrl.signal.aborted) return
        if (pending(next)) {
          setTask(next)
          timer = window.setTimeout(poll, 350)
        } else done(next)
      } catch (err) {
        if (!ctrl.signal.aborted) {
          setTask(undefined)
          setRecovery(true)
          setError(errorMessage(err))
          setRefresh((v) => v + 1)
        }
      }
    }
    timer = window.setTimeout(poll, 100)
    return () => {
      ctrl.abort()
      clearTimeout(timer)
    }
  }, [taskId, send, done])

  const submit = async (op: 'investigate' | 'check' | 'prepare' | 'reuse', data: Record<string, unknown>) => {
    if (action.current || taskId) return
    action.current = true
    setSending(true)
    setUnmatched(undefined)
    setError('')
    setMessage('')
    setRecovery(false)
    try {
      if (op === 'reuse') {
        // A failed replay never becomes an approved run. Only a separate,
        // deliberate action on the report screen can start a new draft.
        if (phase !== 'report' || !unmatched || data.receipt !== unmatched)
          throw new Error('Choose a receipt to start a new draft.')
        const saved = await send<Input>('reuse', { receipt: await unmatched.text() })
        changeReport(blank)
        setInput(inputFrom(saved))
        setChoice('reused')
        setOrigin(
          'New draft from a receipt. Previous results and approvals do not apply. Review the call and any expected result against this checkout.',
        )
        move('review')
      } else if (op === 'prepare') {
        const source = data.receipt as string | File
        const text = typeof source === 'string' ? source : await source.text()
        const prepared = await send<Prepared>(op, { receipt: text })
        const reference = phase !== 'report' && source instanceof File && lastResult?.replay_sha256
        if (reference && prepared.replay !== reference) {
          throw new Error(
            'Choose the original receipt ' +
              reference.slice(0, 10) +
              ' or start a new report to use a different one.',
          )
        }
        setReport(blank)
        setSample(-1)
        setOrigin('')
        setReceipt(text)
        setChoice(typeof source === 'string' && text === archived?.receipt ? 'saved' : 'unknown')
        setInput(inputFrom(prepared))
        setResult(undefined)
        setAnalysis(undefined)
        move('review')
      } else {
        const job = await send<Task>(op, data)
        setTask(job)
      }
    } catch (err) {
      if (op === 'prepare' && phase === 'report' && data.receipt instanceof File) setUnmatched(data.receipt)
      setError(errorMessage(err))
      setRefresh((v) => v + 1)
    } finally {
      setSending(false)
      action.current = false
    }
  }

  const analyze = () =>
    submit('investigate', {
      report: { title: report.title, body: report.body },
      use_model: useModel,
      ...(config.model && useModel && findEvidence ? { suggest: true } : {}),
    })
  async function rerun() {
    if (!result || action.current || busy) return
    const reference = referenceFor(result, receipt, archived?.receipt)
    if (!reference) {
      file.current?.click()
      return
    }
    setSending(true)
    action.current = true
    try {
      const prepared = await send<Prepared>('prepare', { receipt: reference })
      const job = await send<Task>('check', { ticket: prepared.ticket, approved: true })
      setReceipt(reference)
      setTask(job)
      setError('')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setSending(false)
      action.current = false
    }
  }
  async function stop() {
    if (!taskId) return
    try {
      await send<Task>('cancel', { id: taskId })
    } catch (err) {
      setError(errorMessage(err))
    }
  }
  function openReceipt(selected?: File) {
    if (file.current) file.current.value = ''
    if (!selected || busy) return
    setUnmatched(undefined)
    if (selected.size > 256 * 1024) {
      setError('Choose a workbench receipt up to 256 KB.')
      return
    }
    void submit('prepare', { receipt: selected })
  }
  function modify(next: Input, plan?: Plan) {
    if (analysis?.suggestion && (plan || next.call !== input.call || receipt)) {
      // Restoring the previous text must not revive a citation for a discarded call.
      setAnalysis({ ...analysis, suggestion: undefined })
    }
    setReceipt('')
    pin(undefined)
    setInput(next)
    setChoice(plan ?? 'manual')
    setOrigin('')
    setError('')
    if (!missingReceipt) setResult(undefined)
  }
  function adopt(next: Input, side: MeasuredSide) {
    modify(next)
    setChoice(side)
    setOrigin(
      result?.changed_line?.input === next
        ? 'This slice copies the target line, including its ending, at a fixed position. Confirm it against the report before running.'
        : 'You chose a measured output. Confirm that it is the intended behavior before running the test.',
    )
    move('review')
  }
  function changeReport(next: EditorReport, idx = -1) {
    setUnmatched(undefined)
    setRecovery(false)
    pin(undefined)
    setReport(next)
    setChoice('manual')
    setSample(idx)
    setResult(undefined)
    setAnalysis(undefined)
    setError('')
    setMessage('')
    setReceipt('')
    setOrigin('')
    setInput(emptyInput)
  }
  const savedId = archived && receiptId(archived.receipt)
  const activeId =
    phase === 'evidence' ? result?.receipt.sha256 : phase === 'review' ? receiptId(receipt) : undefined
  const savedCall =
    !!savedId && savedId === activeId && (phase === 'review' || result?.replay_sha256 === savedId)
  const repeatedCall = !savedCall && !!savedId && savedId === activeId
  const exercise = archived?.exercise
  const paired = archived?.id === 'G02' ? pairedExample : undefined
  const paraphrase = [paired, exercise].some(
    (sample) => sample && sample.body === report.body && sample.title === report.title,
  )
  const selected = analysis?.report
  const ready = report.title.trim().length + report.body.trim().length >= 4
  const sourceTitle = analysis ? analysis.report.title || 'Pasted report' : report.title
  return (
    <div className="repo">
      <section className="repo-head">
        <div>
          <h1 ref={heading} tabIndex={-1}>
            {phase === 'report'
              ? 'Reproduce an issue'
              : phase === 'review'
                ? 'Review before running'
                : 'Check the evidence'}
          </h1>
          <div className="repo-path">
            <strong>
              <GitBranch />
              {config.name}
            </strong>
            {config.example && <span className="repo-demo">Sample</span>}
            <span>
              {config.base_label}
              {config.target && (
                <>
                  <ArrowRight />
                  {config.target_label}
                </>
              )}
            </span>
            <span className="repo-backend">
              <ShieldCheck />
              {config.runner.available ? runnerName(config.runner.backend) : 'Execution unavailable'}
            </span>
          </div>
        </div>
        <div className="repo-toolbar">
          {config.scope && (
            <button className="btn" disabled={busy} onClick={() => change()}>
              <ArrowLeft />
              Back to sample
            </button>
          )}
          {!config.scope && config.example && !!config.cases?.length && phase === 'report' && (
            <button className="btn" disabled={busy} onClick={() => setDialog('cases')}>
              <Github />
              GitHub cases
            </button>
          )}
          <button className="btn" onClick={() => setDialog('activity')}>
            <Activity />
            Activity {task && <span className="repo-ping" />}
          </button>
          <button className="btn" onClick={() => setDialog('project')}>
            <FolderOpen />
            Open project
          </button>
          {phase !== 'report' && (
            <button className="btn" disabled={busy} onClick={() => reset()}>
              <Plus />
              New report
            </button>
          )}
        </div>
      </section>

      <nav className="repo-flow" aria-label="Investigation steps">
        {stages.map((step, i) => (
          <button
            key={step}
            onClick={() => move(step)}
            disabled={busy || (i > current && (step === 'review' ? !analysis && !input.call : !result))}
            aria-current={step === phase ? 'step' : undefined}
            className={cls(i < current && 'complete')}
          >
            <span>{i < current ? <Check /> : i + 1}</span>
            {['Report', 'Review', 'Evidence'][i]}
          </button>
        ))}
      </nav>
      {!config.runner.available && (
        <Notice>
          Source search and planning are available. Isolated execution needs the macOS sandbox or a configured
          local container image.
        </Notice>
      )}
      {config.base.truncated || config.target?.truncated ? (
        <Notice>Source limits were reached. Some files or definitions are missing from this index.</Notice>
      ) : null}
      {config.support?.base.wheels?.length ? (
        <Notice>
          <span>
            <strong>Exploratory run</strong> · Using {config.support.base.wheels.length} local dependency{' '}
            {config.support.base.wheels.length === 1 ? 'wheel' : 'wheels'}
            {config.support.base.wheels[0]?.modules_only ? ' (modules only)' : ''}. Choose Open project to
            inspect the files and hashes.
          </span>
        </Notice>
      ) : null}
      {config.support &&
        Object.entries(config.support).map(([key, side]) =>
          side && side.diagnostics.length ? (
            <Notice key={key}>
              <span>
                <strong>
                  {key === 'base' ? config.base_label : config.target_label} ·{' '}
                  {side.caveated ? 'Exploratory run' : 'Source check'}
                </strong>{' '}
                {side.diagnostics.join(' ')}
              </span>
            </Notice>
          ) : null,
        )}
      {message && <Notice>{message}</Notice>}
      {error && (
        <Notice error>
          <span>
            {error}{' '}
            {phase === 'report' && unmatched && (
              <>
                If you changed the checkout or setup, copy only the call and requested result into a new
                review.{' '}
                <button
                  className="link-btn"
                  disabled={busy}
                  onClick={() => void submit('reuse', { receipt: unmatched })}
                >
                  Reuse as new draft
                </button>{' '}
              </>
            )}
            {recovery && (
              <button className="link-btn" onClick={() => setDialog('activity')}>
                Check activity
              </button>
            )}
          </span>
        </Notice>
      )}
      {task && (
        <div className="repo-progress">
          <Loader2 className="spin" />
          <div>
            <strong role="status">{task.label}</strong>
            <small>Local worker · {ms(task.run_ms + task.queued_ms)} · Reopen from Activity</small>
          </div>
          <button className="btn" disabled={task.state === 'stopping'} onClick={stop}>
            <CircleStop />
            Stop
          </button>
        </div>
      )}

      <div className={cls('repo-grid', phase === 'evidence' && 'has-result')}>
        <div className="repo-stack">
          <input
            hidden
            type="file"
            aria-label="Receipt file"
            accept=".json,application/json"
            ref={file}
            onChange={(e) => openReceipt(e.target.files?.[0])}
          />
          {issue && (
            <section className="panel repo-archive repo-live-case">
              <div className="repo-row">
                <h2>GitHub report {issue.id}</h2>
                <External href={issue.url}>Original issue</External>
              </div>
              {phase === 'report' ? (
                unedited ? (
                  <p>
                    The original issue is ready. Analyze it to start a new test with the pre-fix source. No
                    saved answer is loaded.
                  </p>
                ) : (
                  <>
                    <p>You’re working on a different report with the same source files.</p>
                    <button className="link-btn" disabled={busy} onClick={() => reset(initialReport)}>
                      Restore original report
                    </button>
                  </>
                )
              ) : (
                <p>
                  {phase === 'evidence' &&
                    result?.draft.test &&
                    issue.reference &&
                    (result.draft.test.sha256 === issue.reference
                      ? /^[G-J]/.test(issue.id)
                        ? 'This test matches the earlier v9 file byte for byte. '
                        : 'This test matches the study file byte for byte. '
                      : 'This test differs from the study file. ')}
                  This investigation uses a known example and leaves the benchmark score unchanged.
                </p>
              )}
            </section>
          )}
          {archived && (
            <section className="panel repo-archive">
              <div className="repo-row">
                <h2>GitHub case {archived.id}</h2>
                <External href={archived.url}>Original report</External>
              </div>
              {savedCall ? (
                <>
                  <p>{archived.summary}</p>
                  <small>
                    {archived.source === 'assisted'
                      ? 'Assisted reproduction. Excluded from the benchmark score.'
                      : archived.source === 'proposal'
                        ? 'First proposal from the local evaluation.'
                        : 'The expected output came from the later revision. This is a characterization test.'}{' '}
                    Receipt matching requires the same macOS backend.
                  </small>
                  {paired && (
                    <div className="repo-try-pair">
                      <p>
                        {archived.source === 'proposal'
                          ? 'The earlier study recorded the result after execution.'
                          : 'In a later development run, v8 derived the same test from the report.'}{' '}
                        Both runs have the same receipt. The example below gives the input and its translation
                        before either version runs.
                      </p>
                      <button type="button" className="btn" disabled={busy} onClick={() => reset(paired)}>
                        <FileText /> Try a paired example
                      </button>
                    </div>
                  )}
                  {exercise && (
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => reset(exercise)}
                      disabled={busy}
                    >
                      <FileText /> Try a simplified report
                    </button>
                  )}
                </>
              ) : (
                <p>
                  {paraphrase && 'This editable example paraphrases the issue. '}
                  {repeatedCall
                    ? 'This new check produced the same receipt as the saved case. It does not change the evaluation.'
                    : phase === 'report'
                      ? 'A new report uses this case’s source. The original result stays saved.'
                      : phase === 'evidence'
                        ? 'This result has a different receipt. It is separate from the saved evaluation.'
                        : 'This check uses the same source as the GitHub case. It is separate from the saved evaluation.'}
                </p>
              )}
              {!savedCall && (
                <button
                  className="link-btn"
                  disabled={busy}
                  onClick={() => void submit('prepare', { receipt: archived.receipt })}
                >
                  <FileInput />
                  Review saved call
                </button>
              )}
            </section>
          )}
          {phase === 'report' && (
            <section className="repo-report panel">
              <header className="repo-panel-head">
                <h2>
                  <FileText />
                  Issue report
                </h2>
                <button className="link-btn" onClick={() => setDialog('import')} disabled={busy}>
                  <Github />
                  Import issue
                </button>
              </header>
              {config.example && (
                <label className="repo-samples">
                  <span>Try an example</span>
                  <select
                    aria-label="Choose a sample report"
                    disabled={busy}
                    value={sample}
                    onChange={(e) => {
                      const i = Number(e.target.value)
                      // Updating the form in place must leave keyboard focus on the select.
                      changeReport(config.examples[i] ?? blank, i)
                    }}
                  >
                    <option value="-1">Custom report</option>
                    {config.examples.map((row, i) => (
                      <option key={i} value={i}>
                        {row.name}
                      </option>
                    ))}
                  </select>
                  <ChevronDown />
                </label>
              )}
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  if (ready && !busy) void analyze()
                }}
              >
                <div className="repo-form">
                  <label className="repo-field">
                    Title
                    <input
                      value={report.title}
                      disabled={busy}
                      maxLength={512}
                      placeholder="Summarize what went wrong"
                      onChange={(e) => changeReport({ body: report.body, title: e.target.value })}
                    />
                  </label>
                  <label className="repo-field">
                    Description
                    <textarea
                      rows={7}
                      maxLength={32000}
                      value={report.body}
                      disabled={busy}
                      placeholder="Paste the issue, a Python example, the observed result and what you expected."
                      onChange={(e) => changeReport({ title: report.title, body: e.target.value })}
                    />
                  </label>
                  {config.model && useModel && (
                    <div className="repo-suggest-option">
                      <label>
                        <input
                          type="checkbox"
                          checked={findEvidence}
                          disabled={busy}
                          aria-describedby={evidenceHint}
                          onChange={(e) => setFindEvidence(e.target.checked)}
                        />
                        Find expected-result evidence
                      </label>
                      <small id={evidenceHint} className="repo-help">
                        This optional local pass can highlight the wrong line. It never fills in an answer.
                      </small>
                    </div>
                  )}
                </div>
                <footer className="repo-submit">
                  <label className="repo-agent">
                    <Cpu />
                    <select
                      aria-label="Repository planner"
                      value={useModel ? 'model' : 'literal'}
                      onChange={(e) => setUseModel(e.target.value === 'model')}
                      disabled={busy}
                    >
                      {config.model && <option value="model">{modelName(config.model)}</option>}
                      <option value="literal">Literal examples</option>
                    </select>
                    <ChevronDown />
                  </label>
                  <button type="submit" className="btn primary" disabled={!ready || busy}>
                    Analyze report <ArrowRight />
                  </button>
                </footer>
              </form>
              <p className="repo-note">
                Analysis stays on this device. You’ll see the proposed call before any project code runs.{' '}
                {!config.model && (
                  <button className="link-btn" onClick={() => setDialog('project')}>
                    Local model setup
                  </button>
                )}
              </p>
            </section>
          )}
          {phase === 'review' && (
            <RepoReview
              config={config}
              send={send}
              analysis={analysis}
              selection={selectedPlan(choice, analysis, input)}
              data={input}
              setData={modify}
              chooseCount={(next) => {
                modify(next)
                setChoice('count')
                setOrigin(
                  'You chose the count from report line ' +
                    analysis?.count_hint?.goal_line +
                    '. Check that the number refers to the outer loop.',
                )
              }}
              onFocus={pin}
              onRun={(p) => void submit('check', { ticket: p.ticket, approved: true })}
              openSetup={() => setDialog('project')}
              onBack={() => move('report')}
              busy={busy}
              receipt={receipt}
              missingReceipt={missingReceipt}
              origin={origin}
              refresh={refresh}
            />
          )}
          {phase === 'evidence' && result && (
            <RepoEvidence
              config={config}
              result={result}
              source={expectationOrigin(missingReceipt ? 'unknown' : choice, analysis, result.draft)}
              quote={selectedPlan(choice, analysis, result.draft)?.basis}
              busy={busy}
              needsReceipt={!!missingReceipt}
              edit={() => move('review')}
              again={() => void rerun()}
              select={adopt}
              openSetup={() => setDialog('project')}
              review={(call, reason) => {
                modify({ call, kind: 'observe', literal: '' })
                setOrigin(reason + ' This is a new observation. Check it against the original report.')
                move('review')
              }}
            />
          )}
          {phase === 'report' ? (
            <div className="repo-secondary">
              <button
                className="link-btn"
                disabled={busy}
                onClick={() => {
                  setAnalysis(undefined)
                  setChoice('manual')
                  setResult(undefined)
                  setInput(emptyInput)
                  setOrigin('')
                  setReceipt('')
                  move('review')
                }}
              >
                <GitCompareArrows />
                Enter a call
              </button>
              <button className="link-btn" disabled={busy} onClick={() => file.current?.click()}>
                <FileInput />
                Replay receipt
              </button>
            </div>
          ) : (
            <button className="link-btn repo-back" disabled={busy} onClick={() => move('report')}>
              <ArrowLeft />
              {sourceTitle ? 'Back to report' : 'Start with a report'}
            </button>
          )}
        </div>

        <div className="repo-stack">
          <RepoSource
            config={config}
            send={send}
            analysis={phase === 'report' ? undefined : analysis}
            query={query}
            focus={focus}
          />
          {phase !== 'report' && analysis && <Trace analysis={analysis} />}
          {phase !== 'report' && selected && (
            <details className="panel repo-original">
              <summary>Original report</summary>
              <div>
                <strong>{selected.title}</strong>
                {report.issueUrl && (
                  <p>
                    <External href={report.issueUrl}>View issue on GitHub</External>
                  </p>
                )}
                <p>{selected.body}</p>
              </div>
            </details>
          )}
        </div>
      </div>
      {phase === 'report' && (
        <div className="repo-context">
          <div>
            <GitBranch />
            {config.base.files} Python files · {config.base.symbols} definitions · {config.base.tests} tests
          </div>
          <button className="link-btn" onClick={() => go('benchmarks/repository')}>
            View repository evaluation
            <ChevronRight />
          </button>
        </div>
      )}
      {dialog === 'cases' && (
        <CasesDialog
          config={config}
          send={send}
          open={(session) => {
            setDialog(null)
            change(session)
          }}
          close={() => setDialog(null)}
        />
      )}
      {dialog === 'project' && <ProjectDialog config={config} close={() => setDialog(null)} />}
      {dialog === 'activity' && (
        <ActivityDialog
          send={send}
          busy={busy}
          close={() => setDialog(null)}
          reopen={(job) => done(job, true)}
          cleared={() => setRefresh((n) => n + 1)}
        />
      )}
      {dialog === 'import' && (
        <ImportDialog
          project={config.name}
          sample={config.example && !archived}
          close={() => setDialog(null)}
          load={(row) => reset(row)}
        />
      )}
    </div>
  )
}
