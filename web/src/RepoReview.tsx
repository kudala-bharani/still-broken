import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  Check,
  CircleHelp,
  FileCode2,
  FileInput,
  ListChecks,
  Pencil,
  Play,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  WandSparkles,
} from 'lucide-react'
import { cls, Dialog, errorMessage, Loading, ms, Notice } from './ui'
import { RepoDraft } from './RepoDraft'
import { RepoReadiness } from './RepoReadiness'
import { reportLines } from './repoOrigin'
import {
  inputFrom,
  modelName,
  runnerName,
  sameInput,
  type Analysis,
  type Draft,
  type ExpectationSuggestion,
  type Input,
  type Plan,
  type Prepared,
  type RepositoryConfig,
  type Send,
} from './repoApi'

export function Trace({ analysis }: { analysis: Analysis }) {
  const stats = analysis.usage
  return (
    <details className="repo-trace panel">
      <summary>
        <ListChecks />
        <strong>How the check was planned</strong>
        <span>{ms(analysis.elapsed_ms)}</span>
      </summary>
      <ol>
        {analysis.events.map((event, i) => (
          <li key={i} className={cls(event.stage === 'rejected' && 'is-warn')}>
            <span>{event.stage === 'rejected' ? '!' : i + 1}</span>
            <p>{event.detail}</p>
            {event.elapsed_ms !== undefined && <small>{ms(event.elapsed_ms)}</small>}
          </li>
        ))}
      </ol>
      <p className="repo-note">
        {stats.calls > 0
          ? `${modelName(analysis.model)} · ${stats.calls} model calls · ${stats.input_tokens.toLocaleString()} input / ${stats.output_tokens.toLocaleString()} output tokens`
          : 'Literal parser · no model calls'}{' '}
        · $0 API fees
      </p>
    </details>
  )
}

function ExpectedResultEvidence({ suggestion }: { suggestion: ExpectationSuggestion }) {
  if (suggestion.state !== 'evidence' || !suggestion.citation) {
    return (
      <p className="repo-help repo-suggestion-hint">
        {suggestion.state === 'unclear'
          ? 'Couldn’t find a clear statement of the expected result.'
          : 'The search for expected results was unavailable.'}
      </p>
    )
  }
  const { line, end, quote, before, after } = suggestion.citation
  return (
    <section className="repo-suggestion" aria-label="Possible evidence">
      <div className="repo-row">
        <strong>Possible evidence</strong>
        <small className="repo-help">
          {line === end ? 'Report line ' + line : 'Report lines ' + line + '–' + end}
        </small>
      </div>
      <p className="repo-help">
        Check that this is the right example. If it is, enter the exact result below.
      </p>
      <blockquote dir="auto" tabIndex={0}>
        {quote}
      </blockquote>
      {(before || after) && (
        <details className="repo-disclosure">
          <summary>Surrounding lines</summary>
          <dl>
            {before && (
              <>
                <dt>Before</dt>
                <dd dir="auto" tabIndex={0}>
                  {before}
                </dd>
              </>
            )}
            {after && (
              <>
                <dt>After</dt>
                <dd dir="auto" tabIndex={0}>
                  {after}
                </dd>
              </>
            )}
          </dl>
        </details>
      )}
    </section>
  )
}

function ResultSource({ plan, report }: { plan: Plan; report: Analysis['report'] }) {
  const ref = plan.result_source
  if (!ref || !plan.expected) return null
  const lines = reportLines(report)
  if (lines.slice(ref.line - 1, ref.end).join('\n') !== plan.basis) return null
  const location = ref.line === ref.end ? 'line ' + ref.line : 'lines ' + ref.line + '–' + ref.end
  const title =
    ref.observation === 'lines'
      ? 'Displayed lines'
      : ref.observation === 'text'
        ? 'Displayed text'
        : ref.observation === 'non_none'
          ? 'Parse requirement'
          : plan.expected.status === 'exception'
            ? 'Expected exception'
            : 'Expected value'
  const first = Math.max(1, ref.line - 3)
  const context = lines.slice(first - 1, ref.end + 2)
  return (
    <section className="repo-result-source" aria-label="Expected result source">
      <span>
        <FileInput />
        {title} from {location}
      </span>
      <blockquote dir="auto" tabIndex={0}>
        {plan.basis}
      </blockquote>
      {plan.mapping && <p className="repo-note">{plan.mapping}</p>}
      {context.length > ref.end - ref.line + 1 && (
        <details className="repo-disclosure">
          <summary>Read in context</summary>
          <div className="repo-source-lines" tabIndex={0} role="region" aria-label="Report excerpt">
            {ref.label < first && (
              <div>
                <small>{ref.label}</small>
                <code dir="auto">{lines[ref.label - 1]}</code>
              </div>
            )}
            {context.map((line, i) => (
              <div
                key={first + i}
                className={cls(first + i >= ref.line && first + i <= ref.end && 'is-result')}
              >
                <small>{first + i}</small>
                <code dir="auto">{line}</code>
              </div>
            ))}
          </div>
        </details>
      )}
    </section>
  )
}

type Props = {
  config: RepositoryConfig
  send: Send
  analysis?: Analysis
  selection?: Plan
  data: Input
  setData: (v: Input, plan?: Plan) => void
  onRun: (p: Prepared) => void
  onFocus: (where?: Prepared['at']) => void
  onBack: () => void
  openSetup: () => void
  busy: boolean
  receipt: string
  missingReceipt?: { sha256: string; draft: Draft; open: () => void }
  origin: string
  chooseCount: (value: Input) => void
  refresh: number
}

export function RepoReview({
  config,
  send,
  analysis,
  selection,
  data,
  setData,
  onRun,
  onFocus,
  onBack,
  openSetup,
  busy,
  receipt,
  missingReceipt,
  origin,
  chooseCount,
  refresh,
}: Props) {
  const [prepared, setPrepared] = useState<{
    input: Input
    ticket: Prepared
    refresh: number
    receipt: string
  }>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [code, setCode] = useState(false)
  const suggestion =
    !receipt &&
    analysis?.draft?.kind === 'observe' &&
    data.call === analysis.draft.call &&
    data.call === analysis.suggestion?.call
      ? analysis.suggestion
      : undefined
  const hint =
    !receipt &&
    !missingReceipt &&
    data.kind === 'observe' &&
    (!data.call || data.call === analysis?.draft?.call)
      ? analysis?.count_hint
      : undefined
  const alternative = selection === analysis?.plan ? undefined : selection
  const plan = suggestion ? analysis?.plan : selection
  const ready = Boolean(data.call.trim()) && (data.kind === 'observe' || Boolean(data.literal.trim()))
  const ticket =
    prepared &&
    sameInput(data, prepared.input) &&
    refresh === prepared.refresh &&
    receipt === prepared.receipt
      ? prepared.ticket
      : undefined
  // Show the original draft without requesting a new, unbound execution ticket.
  // A cosmetic edit can still resolve to the same call and typed expectation.
  const original = missingReceipt && sameInput(data, missingReceipt.draft) ? missingReceipt.draft : undefined
  const preview = original ?? ticket
  const reopen = missingReceipt && preview && sameInput(preview, missingReceipt.draft)
  const resetDraft = missingReceipt?.draft ?? analysis?.draft
  useEffect(() => {
    onFocus(preview?.at)
  }, [preview, onFocus])
  useEffect(() => {
    setError('')
    if (!ready || original) {
      setLoading(false)
      setPrepared(undefined)
      return
    }
    const ctrl = new AbortController()
    setLoading(true)
    const timer = setTimeout(async () => {
      try {
        const ticket = await send<Prepared>(
          'prepare',
          receipt ? { receipt } : { ...inputFrom(data) },
          ctrl.signal,
        )
        if (!ctrl.signal.aborted) setPrepared({ ticket, input: data, refresh, receipt })
      } catch (err) {
        if (!ctrl.signal.aborted) {
          setError(errorMessage(err))
          setPrepared(undefined)
        }
      } finally {
        if (!ctrl.signal.aborted) setLoading(false)
      }
    }, 220)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [data, ready, receipt, refresh, send, original])

  const edit = (patch: Partial<Input>) => setData({ ...data, ...patch })
  const realChange =
    preview?.call !== data.call || (data.kind !== 'observe' && preview?.literal !== data.literal)
  return (
    <section className="repo-review panel">
      <header className="repo-panel-head">
        <h2>
          <SlidersHorizontal />
          {receipt || reopen
            ? 'Review receipt'
            : analysis?.plan || alternative
              ? 'Review the check'
              : 'Build a check'}
        </h2>
        {resetDraft && (!sameInput(data, resetDraft) || (analysis?.plan && selection !== analysis.plan)) && (
          <button
            disabled={busy}
            className="link-btn"
            title={missingReceipt ? 'Restore the original check' : 'Restore the original proposal'}
            onClick={() =>
              setData(inputFrom(resetDraft), missingReceipt ? undefined : (analysis?.plan ?? undefined))
            }
          >
            <RotateCcw />
            Reset
          </button>
        )}
      </header>
      {analysis?.question && !alternative && (
        <div className="repo-question">
          <CircleHelp />
          <div>
            <strong>More detail needed</strong>
            <p>{analysis.question}</p>
            <button className="link-btn" onClick={onBack} disabled={busy}>
              <ArrowLeft />
              Edit report
            </button>
          </div>
        </div>
      )}
      {plan && (
        <div className="repo-quote">
          <span>
            <WandSparkles />
            {alternative
              ? 'You chose the example from'
              : plan.origin === 'literal'
                ? 'Extracted from'
                : plan.origin === 'selected'
                  ? 'Selected from'
                  : 'Proposed from'}{' '}
            line {plan.line}
          </span>
          <blockquote tabIndex={0} dir="auto">
            {plan.evidence}
          </blockquote>
          {plan.result_source && analysis && plan.expected ? (
            <ResultSource plan={plan} report={analysis.report} />
          ) : (
            <>
              {plan.mapping && <p className="repo-note">{plan.mapping}</p>}
              {plan.basis && !plan.evidence.includes(plan.basis) && (
                <blockquote tabIndex={0} dir="auto">
                  {plan.basis}
                </blockquote>
              )}
            </>
          )}
        </div>
      )}
      {hint && (
        <div className="repo-quote">
          <span>Optional count check · line {hint.goal_line}</span>
          <blockquote dir="auto" tabIndex={0}>
            {hint.goal}
          </blockquote>
          <p className="repo-note">
            The example loops over the result on lines {hint.line}–{hint.end}. Check for {hint.literal} items
            in the outer loop only. The contents are left unchecked.
          </p>
          <details className="repo-disclosure">
            <summary>Read the loop</summary>
            <blockquote dir="auto" tabIndex={0}>
              {hint.evidence}
            </blockquote>
          </details>
          <button
            className="link-btn"
            disabled={busy}
            onClick={() => chooseCount({ call: hint.call, kind: 'value', literal: hint.literal })}
          >
            Review count
          </button>
        </div>
      )}
      {origin && <p className="repo-note">{origin}</p>}
      {missingReceipt && (
        <div className="repo-question">
          <FileInput />
          <div>
            <strong>The last replay didn’t match</strong>
            <p>
              Open the original receipt{' '}
              <code title={missingReceipt.sha256}>{missingReceipt.sha256.slice(0, 10)}</code> to compare
              again. Change the call or expected behavior to run a separate check.
            </p>
          </div>
        </div>
      )}
      {receipt && (
        <p className="repo-note">
          Snapshot hashes match. Check the imported call and expectation. A checksum cannot prove who wrote a
          receipt.
        </p>
      )}
      <div className="repo-form">
        <label className="repo-field">
          Python call
          <textarea
            disabled={busy}
            spellCheck={false}
            autoComplete="off"
            autoCapitalize="off"
            className="repo-mono"
            rows={Math.min(6, Math.max(2, Math.ceil(data.call.length / 53)))}
            value={data.call}
            maxLength={32000}
            onChange={(e) => edit({ call: e.target.value })}
            placeholder="package.function('input')"
          />
        </label>
        {analysis?.alternatives.length ? (
          <div className="repo-alternatives">
            <small>Other examples</small>
            {analysis.alternatives.map((alt, i) => (
              <button
                key={i}
                disabled={busy}
                aria-pressed={alt === alternative}
                onClick={() => setData(inputFrom(alt), alt)}
              >
                {alt === alternative ? <Check /> : <Pencil />}
                <code>{alt.call}</code>
              </button>
            ))}
          </div>
        ) : null}
        {suggestion && <ExpectedResultEvidence suggestion={suggestion} />}
        <div className="repo-fields">
          <label className="repo-field">
            Expected behavior
            <select
              disabled={busy}
              value={data.kind}
              onChange={(e) => edit({ kind: e.target.value as Input['kind'], literal: '' })}
            >
              <option value="observe">Observe only</option>
              <option value="value">Returns</option>
              <option value="exception">Raises</option>
            </select>
          </label>
          {data.kind !== 'observe' && (
            <label className="repo-field">
              {data.kind === 'value' ? 'Python value' : 'Exception class'}
              <input
                disabled={busy}
                className="repo-mono"
                spellCheck={false}
                autoCapitalize="off"
                autoComplete="off"
                maxLength={32000}
                placeholder={data.kind === 'value' ? "30 or 'text'" : 'ValueError'}
                value={data.literal}
                onChange={(e) => edit({ literal: e.target.value })}
              />
            </label>
          )}
        </div>
        {loading ? (
          <Loading>Checking signature</Loading>
        ) : error ? (
          <Notice error>{error}</Notice>
        ) : preview ? (
          <div className="repo-ready">
            <Check />
            <span>
              Found definition · {preview.at.path}:{preview.at.line}
            </span>
          </div>
        ) : (
          <p className="repo-help">
            Enter one public call with literal arguments. Use quotes for strings. No imports or assignments.
          </p>
        )}
        {preview && !preview.at.signature_known && (
          <p className="repo-help">
            The full signature is unavailable. Check these arguments against the source before running.
          </p>
        )}
        {ticket && !original && !ticket.replay && !busy && (
          <RepoReadiness config={config} prepared={ticket} send={send} openSetup={openSetup} />
        )}
        {preview && realChange && (
          <div className="repo-canonical">
            Will run <code>{preview.call}</code>
            {preview.kind !== 'observe' && (
              <>
                {' '}
                and expect {preview.kind === 'exception' ? 'an exception' : 'a value'} of{' '}
                <code>{preview.literal}</code>
              </>
            )}
          </div>
        )}
        {data.kind === 'observe' && (
          <p className="repo-help">
            {config.runner.available
              ? 'You’ll see the output. Add an expectation to generate a pass/fail test.'
              : 'Choose Returns or Raises and enter the expected result to generate a draft.'}
          </p>
        )}
        <details className="repo-disclosure">
          <summary>What can I run?</summary>
          <p>
            Use public Python functions or methods with literal arguments. You can nest small calls, read a
            public attribute, slice a result, or compare two outputs. Try <code>len(…)</code>,{' '}
            <code>list(reversed(…))</code> or <code>… in ('A', 'B')</code>. To compare a printed result, use{' '}
            <code>str(…).splitlines()</code> and a list of strings. Line endings and one final line break are
            ignored. Use <code>… is not None</code> to check only that a direct call returns a value. Each
            check runs one expression. Custom fixtures and async calls need a simpler example.
          </p>
          <p>
            Review these arguments and any expected value yourself. Running imports the selected source in an
            isolated process with no network. Report text and model output are parsed as data.
          </p>
        </details>
      </div>
      <footer className="repo-review-actions">
        <div className="repo-row">
          {preview?.test ? (
            <button disabled={busy} className="btn" onClick={() => setCode(true)}>
              <FileCode2 />
              Preview test
            </button>
          ) : (
            <span />
          )}
          {reopen ? (
            <button className="btn primary" disabled={busy} onClick={missingReceipt.open}>
              <FileInput />
              Open receipt
            </button>
          ) : (
            <button
              className="btn primary"
              disabled={!config.runner.available || busy || loading || !ticket || !ready}
              onClick={() => ticket && onRun(ticket)}
            >
              <Play />
              {receipt
                ? 'Re-run receipt'
                : missingReceipt
                  ? 'Run new check'
                  : config.target
                    ? 'Run on both'
                    : 'Run check'}
            </button>
          )}
        </div>
        {config.runner.available ? (
          <small>
            <ShieldCheck />
            {runnerName(config.runner.backend)} · {config.target ? 'Two runs per snapshot' : 'Two fresh runs'}
            {preview?.test &&
              (config.target ? ' · unittest if each pair agrees' : ' · unittest if both runs agree')}
          </small>
        ) : (
          <small>
            {preview?.test
              ? 'Open Preview test to save an unverified draft without running it.'
              : 'The isolated runner is unavailable. You can still prepare a draft.'}
          </small>
        )}
      </footer>
      {code && preview?.test && (
        <Dialog
          title="Proposed regression test"
          className="repo-dialog repo-expanded"
          onClose={() => setCode(false)}
        >
          <div className="dialog-body repo-stack">
            {config.runner.available ? (
              <p>
                {config.target
                  ? 'The call runs twice on each snapshot. If both runs agree within each snapshot, a fresh worker runs this test on each one. The snapshots can give different results.'
                  : 'The call runs twice. If both runs agree, a fresh worker runs this test.'}{' '}
                Runs agree when they return the same value or raise the same exception type.
              </p>
            ) : (
              <p>The isolated runner is unavailable. You can still save the draft for local review.</p>
            )}
            <RepoDraft test={preview.test} />
          </div>
        </Dialog>
      )}
    </section>
  )
}
