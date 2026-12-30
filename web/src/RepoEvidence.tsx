import {
  ArrowRight,
  BadgeCheck,
  Braces,
  Check,
  CircleAlert,
  CircleCheck,
  CircleX,
  Download,
  FileCode2,
  FileInput,
  FlaskConical,
  ListChecks,
  Pencil,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react'
import { download } from './api'
import { RepoDraft, RepoTestCommand } from './RepoDraft'
import { repoSummary } from './repoSummary'
import { scopeText, sourceText, type MeasuredSide, type Origin } from './repoOrigin'
import { textDifference } from './repoTextDifference'
import { cls, CodeBlock, CopyButton, ms, Notice } from './ui'
import {
  inputFrom,
  type Guidance,
  type Input,
  type RepositoryConfig,
  type Result,
  type Side,
  type Verdict,
} from './repoApi'

const descriptions: Record<Verdict, [string, string]> = {
  changed_to_expected: [
    'The test now passes',
    'The first snapshot missed the expected behavior. The second matched it. This checks one input.',
  ],
  changed_away: [
    'The new snapshot fails the test',
    'The original result matched the expectation. Review the difference before merging.',
  ],
  different: [
    'The behavior changed',
    'Check which output is correct for this report. A difference on its own cannot settle that.',
  ],
  matched: [
    'The expectation holds',
    'All measured snapshots matched the expected result for this input. The reported failure may require other conditions.',
  ],
  missed: [
    'The expectation is still unmet',
    'The check failed on every measured snapshot. Verify the input and the expected behavior.',
  ],
  observed: [
    'The result repeated',
    'The same operation produced a stable result in two separate workers. Add an expectation to test it.',
  ],
  unchanged: [
    'The same result on both versions',
    'The output repeated across both snapshots. Add an expectation to check whether it is correct.',
  ],
  inconclusive: [
    'The evidence is incomplete',
    'An unavailable, unstable or inconsistent run cannot establish this result. Inspect the attempts below.',
  ],
}

function Observation({
  config,
  record,
  side,
  name,
  busy,
  select,
}: {
  config: RepositoryConfig
  record: Result
  side: Side
  name: 'base' | 'target'
  busy: boolean
  select: (value: Input, side: MeasuredSide) => void
}) {
  const test = record.test?.replays[name]
  const tone = !side.stable ? 'warn' : side.matches === null ? 'neutral' : side.matches ? 'good' : 'bad'
  const Icon =
    tone === 'good' ? CircleCheck : tone === 'bad' ? CircleX : tone === 'warn' ? CircleAlert : ListChecks
  const label = name === 'base' ? config.base_label : config.target_label
  const version = name === 'base' ? config.base : config.target
  const result = side.outcome
  const badge = !side.stable
    ? 'Unresolved'
    : test?.result === 'pass'
      ? 'Test passed'
      : test?.result === 'fail'
        ? 'Test failed'
        : test
          ? 'Check replay'
          : 'Observed'
  return (
    <article className={cls('repo-observation', 'is-' + tone)}>
      <div className="repo-row">
        <span className="repo-rev">
          {label}
          <code title={version?.digest}>{version?.digest.slice(0, 7)}</code>
        </span>
        <strong>
          <Icon />
          {badge}
        </strong>
      </div>
      <pre tabIndex={0} aria-label={label + ' output'}>
        <code>{side.detail}</code>
      </pre>
      <div className="repo-row">
        <small>{side.stable ? '2 of 2 runs agree' : 'Check each run'}</small>
        {result && record.draft.kind === 'observe' && (
          <button
            className="link-btn"
            disabled={busy}
            onClick={() =>
              select(
                {
                  ...inputFrom(record.draft),
                  kind: result.status === 'ok' ? 'value' : 'exception',
                  literal: result.status === 'ok' ? side.detail : result.exception,
                },
                name,
              )
            }
          >
            Use as expectation <ArrowRight />
          </button>
        )}
      </div>
    </article>
  )
}

function TextDifference({ config, result }: { config: RepositoryConfig; result: Result }) {
  const difference = textDifference(config, result)
  if (!difference) return null
  return (
    <details className="repo-disclosure repo-text-difference">
      <summary>
        <span>Text difference</span>
        <span className="repo-help">First at index {difference.index}</span>
      </summary>
      <p>Count Unicode code points from 0. The symbol ␠ marks a space.</p>
      <dl>
        {difference.rows.map((row, i) => (
          <div key={i}>
            <dt>
              <bdi>{row.label}</bdi>
            </dt>
            <dd>
              <bdi>{row.name}</bdi>
              {row.code && <code>{row.code}</code>}
              {row.extra && <span>One extra character</span>}
            </dd>
            <dd className="repo-text-context">
              <code dir="ltr">
                {row.before}
                <mark>{row.mark}</mark>
                {row.after}
              </code>
            </dd>
          </div>
        ))}
      </dl>
    </details>
  )
}

function attemptText(value: unknown) {
  if (typeof value === 'string') return JSON.stringify(value)
  return JSON.stringify(value) ?? 'No result'
}

type FollowUp = {
  review: (call: string, reason: string) => void
  openSetup: () => void
  busy: boolean
}

const nextChecks: Record<Guidance['issues'][number]['kind'], [string, string]> = {
  import: [
    'Inspect the package setup',
    'Check the project root, generated files and required dependencies. The worker stopped before reaching the requested operation.',
  ],
  unsupported: [
    'Choose a smaller observation',
    'The worker could not record this return value. Each choice below changes the check and clears the previous expectation.',
  ],
  signature: [
    'Check the API on both sides',
    'A signature or definition may have changed. Compare the source and choose a call available on each revision.',
  ],
  unstable: [
    'Two attempts disagree',
    'Look for randomness, clock values or state. Narrow the check to a property that should stay the same.',
  ],
  replay: [
    'The exported test needs review',
    'The independent test run did not confirm the observation. Check the expected type, setup and exception.',
  ],
  runtime: [
    'Inspect the setup',
    'An error occurred during preparation or execution. Check the inputs and try an expression with fewer steps.',
  ],
  other: [
    'Inspect the worker attempts',
    'Check the selected runtime and the limits of this example before trying again.',
  ],
}

function GuidancePanel({
  guidance,
  config,
  review,
  openSetup,
  busy,
}: FollowUp & { guidance: Guidance; config: RepositoryConfig }) {
  const kinds = [...new Set(guidance.issues.map((row) => row.kind))]
  const hints = guidance.issues.flatMap((row) => row.imports.map((hint) => ({ ...hint, side: row.side })))
  const label = (side: 'base' | 'target') => (side === 'base' ? config.base_label : config.target_label)
  return (
    <section className="repo-guidance panel" aria-label="Next steps">
      {kinds.map((kind) => (
        <div key={kind}>
          <div className="repo-row">
            <h3>{nextChecks[kind][0]}</h3>
            <small>
              {guidance.issues
                .filter((row) => row.kind === kind)
                .map((row) => label(row.side))
                .join(' · ')}
            </small>
          </div>
          <p>
            {kind === 'unsupported' && !guidance.views.length
              ? 'The worker could not record this return value. Try selecting one public attribute or a smaller value.'
              : nextChecks[kind][1]}
          </p>
          {(kind === 'import' ||
            (!!guidance.setup?.length && !kinds.includes('import') && kind === kinds[0])) && (
            <>
              {guidance.setup?.map((text) => (
                <p key={text}>{text}</p>
              ))}
              {hints.length > 0 && (
                <details className="repo-disclosure" open>
                  <summary>Imports to inspect</summary>
                  <p>
                    These module names appear in source but are missing from the snapshot. They are clues. The
                    cause may be elsewhere.
                  </p>
                  {hints.map((row) => (
                    <div className="repo-hint" key={row.side + row.module}>
                      <code>{row.module}</code>
                      <span>
                        {label(row.side)} · {row.path}:{row.line}
                      </span>
                    </div>
                  ))}
                </details>
              )}
              <button className="link-btn" disabled={busy} onClick={openSetup}>
                Project setup <ArrowRight />
              </button>
            </>
          )}
        </div>
      ))}
      {guidance.views.length > 0 && (
        <div className="repo-view-grid">
          {guidance.views.map((view) => (
            <button
              type="button"
              key={view.label}
              disabled={busy}
              onClick={() => review(view.call, view.detail)}
            >
              <span>
                Review {view.label.toLowerCase()}
                <ArrowRight />
              </span>
              <small>{view.detail}</small>
            </button>
          ))}
        </div>
      )}
    </section>
  )
}

export function RepoEvidence({
  config,
  result,
  source,
  quote,
  needsReceipt,
  edit,
  again,
  select,
  busy,
  review,
  openSetup,
}: FollowUp & {
  config: RepositoryConfig
  result: Result
  source: Origin
  quote?: string
  needsReceipt: boolean
  edit: () => void
  again: () => void
  select: (value: Input, side: MeasuredSide) => void
}) {
  const [title, description] = descriptions[result.verdict]
  const summary = repoSummary(config, result, source)
  const scope = scopeText(source, result.draft)
  const test = result.test
  const artifact = test ?? result.draft.test
  function saveReceipt() {
    download(
      'still-broken-' + result.receipt.sha256.slice(0, 10) + '.json',
      result.receipt_text,
      'application/json',
    )
  }
  const sections = [
    { side: result.base, label: config.base_label, test: test?.replays.base },
    { side: result.target, label: config.target_label, test: test?.replays.target },
  ]
  return (
    <div className="repo-stack">
      {result.replayed !== undefined && (
        <Notice error={!result.replayed}>
          <span>
            {result.replayed
              ? 'Receipt matched the fresh run.'
              : 'The replay could not confirm the saved result.'}
            {result.replay_sha256 && (
              <>
                {' '}
                Reference <code title={result.replay_sha256}>{result.replay_sha256.slice(0, 10)}</code>.
              </>
            )}
            {needsReceipt && ' Open the original receipt to compare it again.'}
          </span>
        </Notice>
      )}
      <section className="panel repo-proof">
        <div className="repo-row">
          <span className="repo-status">
            <ShieldCheck />
            {result.probes} isolated runs · {ms(result.elapsed_ms)}
          </span>
          <button className="link-btn" onClick={edit} disabled={busy}>
            <Pencil />
            Edit check
          </button>
        </div>
        <h2>
          {config.support && Object.values(config.support).some((s) => s?.caveated)
            ? 'Exploratory result · '
            : ''}
          {title}
        </h2>
        <p>{description}</p>
        <div className="repo-call-static">
          <code>{result.draft.call}</code>
          <CopyButton iconOnly className="ghost" label="Copy call" text={result.draft.call} />
        </div>
        {result.draft.kind !== 'observe' && (
          <>
            <p className="repo-expect">
              Expected {result.draft.kind === 'exception' ? 'exception' : 'value'}{' '}
              <code>{result.draft.literal}</code>
            </p>
            <section className="repo-origin" aria-label="Expectation source">
              {typeof source === 'object' && source.line && quote ? (
                <details className="repo-disclosure">
                  <summary>{sourceText(source)}</summary>
                  <blockquote dir="auto" tabIndex={0}>
                    {quote}
                  </blockquote>
                </details>
              ) : (
                <p>{sourceText(source)}</p>
              )}
              {scope && <p>{scope}</p>}
            </section>
          </>
        )}
        <div className="repo-observations">
          <Observation
            config={config}
            record={result}
            side={result.base}
            name="base"
            busy={busy}
            select={select}
          />
          {result.target && (
            <Observation
              config={config}
              record={result}
              side={result.target}
              name="target"
              busy={busy}
              select={select}
            />
          )}
        </div>
        {result.verdict === 'different' && result.draft.kind !== 'observe' && (
          <p className="repo-help">Neither snapshot met the expectation.</p>
        )}
        <TextDifference key={result.receipt.sha256} config={config} result={result} />
        {result.changed_line && (
          <section className="repo-origin" aria-label="Narrow the check">
            <strong>Check just the first changed line</strong>
            <p className="repo-expect">
              Line {result.changed_line.number} of {config.target_label ?? 'the target'} returned{' '}
              <code dir="ltr">{result.changed_line.input.literal}</code>
            </p>
            <p>
              Confirm this exact text and line ending against the report. The test checks fixed character
              positions and ignores the rest of the output.
            </p>
            <button
              className="link-btn"
              disabled={busy}
              onClick={() => select(result.changed_line!.input, 'target')}
            >
              Review changed line <ArrowRight />
            </button>
          </section>
        )}
        <div className="repo-proof-actions">
          <button className="btn" onClick={again} disabled={busy}>
            {needsReceipt ? <FileInput /> : <RotateCcw />}
            {needsReceipt ? 'Open receipt' : 'Re-run check'}
          </button>
          <button className="btn" onClick={saveReceipt}>
            <Braces />
            Save receipt
          </button>
          <CopyButton label="Copy summary" text={summary} key={result.receipt.sha256} />
          <small className="repo-help">
            Summaries and receipts include inputs and outputs. Check for private data before sharing.
          </small>
        </div>
        <div className="repo-stack">
          <details className="repo-disclosure">
            <summary>Preview Markdown</summary>
            <pre className="plain-text">{summary}</pre>
          </details>
          <details className="repo-disclosure" open={result.verdict === 'inconclusive'}>
            <summary>Worker evidence</summary>
            {sections.map(
              ({ side, label, test }, k) =>
                side && (
                  <div key={k} className="repo-attempts">
                    <strong>{label}</strong>
                    {side.attempts.map((item, i) => (
                      <div key={i}>
                        <span>Run {i + 1}</span>
                        <code>
                          {item.status === 'ok'
                            ? side.stable
                              ? side.detail
                              : attemptText(item.value)
                            : (item.exception ?? item.detail ?? item.status)}
                        </code>
                        <small>{ms(item.duration_ms)}</small>
                      </div>
                    ))}
                    {test && (
                      <div>
                        <span>unittest</span>
                        <code>
                          {test.result} {test.attempt.detail ?? test.attempt.exception ?? ''}
                        </code>
                        <small>{ms(test.attempt.duration_ms)}</small>
                      </div>
                    )}
                  </div>
                ),
            )}
            <p className="repo-help">
              Receipts also include the call, expectation and snapshot hashes. A matching replay needs the
              same {result.target ? 'two snapshots' : 'snapshot'} and isolation backend.
            </p>
          </details>
        </div>
      </section>
      {result.guidance && (
        <GuidancePanel
          guidance={result.guidance}
          config={config}
          review={review}
          openSetup={openSetup}
          busy={busy}
        />
      )}
      {artifact && (
        <section className="repo-artifact panel">
          <div className="repo-panel-head">
            <h2>
              <FileCode2 />
              Regression test
            </h2>
            {test?.verified && (
              <button
                className="btn primary"
                onClick={() => download(test.filename, test.source, 'text/x-python')}
              >
                <Download />
                Download test
              </button>
            )}
          </div>
          {test?.verified ? (
            <>
              <p className="repo-status">
                <BadgeCheck />
                This exact test ran in a fresh worker for each snapshot.
              </p>
              <CodeBlock source={test.source} title={test.filename} />
              <RepoTestCommand test={test} />
            </>
          ) : (
            <>
              {test ? (
                <Notice error>The exported test didn’t verify. Check the worker evidence.</Notice>
              ) : (
                <Notice>The check was inconclusive. The worker did not run this test.</Notice>
              )}
              <RepoDraft test={artifact} />
            </>
          )}
        </section>
      )}
      {result.draft.kind === 'observe' && (
        <div className="repo-next panel">
          <FlaskConical />
          <div>
            <h3>Add a regression test</h3>
            <p>
              {result.verdict === 'inconclusive'
                ? 'If you know the expected behavior, choose Returns or Raises and enter the value or exception from the report.'
                : 'Verify the desired behavior with a maintainer. Choose an observed output above or enter the expected result yourself.'}
            </p>
          </div>
          <button className="btn" onClick={edit} disabled={busy}>
            <Check />
            Set expectation
          </button>
        </div>
      )}
    </div>
  )
}
