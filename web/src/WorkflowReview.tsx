import { useState } from 'react'
import { ArrowRight, ArrowUpRight, ChevronDown, ChevronRight, ScanSearch } from 'lucide-react'
import pairs from '../../benchmarks/workflow-pairs.json'
import expected from '../../benchmarks/workflow-expected.json'
import audit from '../../benchmarks/workflow-results.json'
import revision from '../../benchmarks/review-card.json'
import observation from '../../benchmarks/measurement-observations.json'
import type { ComposerSeed } from './types'
import { download } from './api'
import { Dialog, cls } from './ui'
import { diffReports } from './diffReports'

const kinds: Record<string, string> = { input: 'Inputs', release: 'Release', observable: 'Test scope' }
const { before, after, paired } = revision.pairs
const original = new Map(audit.rows.map((r) => [r.id, r.editor]))
const current = new Map(revision.rows.map((r) => [r.id, r]))
const affected = [
  ...new Set(
    audit.rows.filter((r) => r.kind && r.editor.candidate && !r.editor.exact).map((r) => r.id.split('-')[0]),
  ),
]
const diagnoses: Record<string, [string, string]> = {
  'p01-ambiguous': ['Two workers share an error log', 'Ask which worker failed'],
  'p16-clear': ['The working release obscured the failing one', 'Test the failing release'],
  'p16-ambiguous': ['Two runs have no labels', 'Ask which run lost stderr'],
  'p18-ambiguous': ['Trimming hides the missing newline', 'Ask about line endings'],
  'p21-ambiguous': ['The test never counts conversion calls', 'Ask about the call count'],
  'p25-ambiguous': ['Saved output has no release label', 'Ask which version ran'],
}
const examples = [
  ['2904', 'Click 8.2.0 removed an API. The comparison release 8.1.8 still provided it.'],
  ['1999', 'The older version described the previous behavior. The reporter ran 8.0.1.'],
  ['3435', 'A release announcement supplies a version number without a failing run.'],
]
const verdict = (status: string, candidate: string | null | undefined, reported?: string | null) => {
  if (status === 'review') return 'Measurements only'
  if (status === 'clarify') return 'Ask for details'
  if (status === 'unsupported') return 'No matching test'
  if (status === 'target') return 'Choose a Python version'
  if (!candidate) return 'No upgrade suggested'
  return (reported ?? 'Release unknown') + ' → ' + candidate
}

function RawObservations({ id }: { id: string }) {
  if (id !== 'p18' && id !== 'p21') return null
  const output = id === 'p18'
  return (
    <details className="observations">
      <summary>
        <ChevronDown />
        See the three release checks
      </summary>
      <table>
        <caption>{output ? 'Captured stderr after exit 3' : 'Source during conversion of --profile'}</caption>
        <thead>
          <tr>
            <th scope="col">Click</th>
            <th scope="col">{output ? 'Raw output' : 'Source'}</th>
            <th scope="col">{output ? 'After strip()' : 'Calls'}</th>
          </tr>
        </thead>
        <tbody>
          {output
            ? Object.entries(observation.releases.p18).map(([version, row]) => (
                <tr key={version}>
                  <th scope="row">{version}</th>
                  <td>
                    <code>{JSON.stringify(row.raw_output)}</code>
                  </td>
                  <td>
                    <code>{row.recipe_output}</code>
                  </td>
                </tr>
              ))
            : Object.entries(observation.releases.p21).map(([version, row]) => (
                <tr key={version}>
                  <th scope="row">{version}</th>
                  <td>
                    <code>{row.recipe_convert}</code>
                  </td>
                  <td>{row.conversion_count}</td>
                </tr>
              ))}
        </tbody>
      </table>
      <p>
        {output
          ? 'The failing release lost the entire line. Both other versions kept the final newline.'
          : 'The source was missing in one release. All three converted the value once.'}{' '}
        Each measurement repeated {observation.repeats} times.
      </p>
    </details>
  )
}

function FieldResults({ close }: { close: () => void }) {
  const { all_editor: field, anchors, fresh } = revision.field
  return (
    <Dialog
      title="What happened on GitHub?"
      kicker="Original titles and bodies"
      className="drawer"
      onClose={close}
    >
      <div className="dialog-body stack workflow-field">
        <section>
          <h3>Full workflow · {field.n} new reports</h3>
          <p>
            Two AI reviewers independently checked each symptom and its required inputs. They agreed on all{' '}
            {field.decision_agreement} reports. None matched one of the ten curated upgrade tests.
          </p>
          <p>
            Suggested tests fell from{' '}
            <b>
              {field.before.all_proposals} to {field.after.all_proposals}
            </b>
            . The original editor suggested one upgrade. The current editor withheld all upgrade advice.
            Without a qualifying case or an offer, we can’t estimate recall or precision.
          </p>
          <a href="#/benchmarks/coverage" onClick={close} className="link-btn">
            See how example replay changes coverage <ArrowRight />
          </a>
          <p className="muted">
            The last {fresh.n} reports were set aside for a final test. That version proposed{' '}
            {revision.first_pass.all_proposals} tests and offered {revision.first_pass.all_upgrades} upgrades.
            I then refined the follow-up questions. All {field.n} reports now serve as regression tests.
          </p>
        </section>
        <section>
          <h3>Why the upgrade was wrong</h3>
          <p>
            <a href={revision.example.url} target="_blank" rel="noreferrer">
              Fiona #414
              <ArrowUpRight />
            </a>{' '}
            expected 134 records. A missing dataset caused the command to abort. The old test checked whether
            Click captured an error line and suggested Click {revision.example.before}.
          </p>
          <p>
            The first fix paused because it saw a line break. The current editor asks whether the command
            produced the expected records before it exited. A working output stream can still carry the wrong
            data.
          </p>
        </section>
        <section>
          <h3>Which release failed?</h3>
          <p>
            This narrower test can use reports outside the ten checks. Each row gives the results when that
            group was first tested. Only exact reviewer agreement counts.
          </p>
          <table>
            <caption>Release choices, original → first attempt</caption>
            <thead>
              <tr>
                <th scope="col">Group</th>
                <th scope="col">Agreed</th>
                <th scope="col">Correct</th>
                <th scope="col">Wrong</th>
              </tr>
            </thead>
            <tbody>
              {revision.rounds.map((r, i) => (
                <tr key={i}>
                  <th scope="row">{i === 4 ? 'Latest' : 'Run ' + (i + 1)}</th>
                  <td>
                    {r.agreed}/{r.n}
                  </td>
                  <td>
                    {r.previous.correct} → {r.tested.correct}
                  </td>
                  <td>
                    {r.previous.wrong} → {r.tested.wrong}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            The latest row reuses {revision.rounds.at(-1)!.n} of the full workflow reports. Across both tests
            there are {revision.unique_new} distinct new issues. These are AI judgments, without maintainer
            review.
          </p>
        </section>
        <section>
          <h3>Inspect the source reports</h3>
          {examples.map(([num, description]) => (
            <p key={num}>
              <a href={'https://github.com/pallets/click/issues/' + num} target="_blank" rel="noreferrer">
                Click #{num}
                <ArrowUpRight />
              </a>{' '}
              {description}
            </p>
          ))}
        </section>
        <details className="observations">
          <summary>
            <ChevronDown />
            How often did new synthetic pairs break the fixes?
          </summary>
          <p>
            Each round tested a different revision on fresh pairs. These are the first results, before the
            next round of fixes.
          </p>
          <table>
            <caption>Mismatched upgrades / all upgrades</caption>
            <thead>
              <tr>
                <th scope="col">Pairs</th>
                <th scope="col">Original</th>
                <th scope="col">First try</th>
                <th scope="col">Now</th>
              </tr>
            </thead>
            <tbody>
              {revision.rounds.map(
                ({ pairs: p }, i) =>
                  p && (
                    <tr key={i}>
                      <th scope="row">{p.n}</th>
                      {[p.previous, p.tested, p.now].map((r, j) => (
                        <td key={j}>
                          {r.mismatched}/{r.upgrades}
                        </td>
                      ))}
                    </tr>
                  ),
              )}
            </tbody>
          </table>
          <p>
            “Now” measures the same reports after the fixes. These results cannot predict performance on
            unseen reports.
          </p>
        </details>
        <section>
          <h3>Previously seen reports · {anchors.n} controls</h3>
          <p>
            Reviewers agreed on {anchors.decision_agreement} of the {anchors.n} older examples. Among those,{' '}
            {anchors.before.mismatched} of {anchors.before.upgrades} upgrade suggestions used a mismatched
            plan. Now all {anchors.after.upgrades} match. The editor still misses{' '}
            {anchors.after.supported - anchors.after.exact_allowed} supported plans. These cases helped
            develop the app.
          </p>
        </section>
      </div>
      <div className="dialog-actions">
        <button
          className="btn"
          onClick={() =>
            download(
              'issue-comparison.json',
              JSON.stringify(
                {
                  field: revision.field,
                  rounds: revision.rounds,
                  unique_new: revision.unique_new,
                  first_pass: revision.first_pass,
                  example: revision.example,
                  source: revision.source_sha256,
                  update: revision.update_sha256,
                },
                null,
                2,
              ),
              'application/json',
            )
          }
        >
          Download results
        </button>
        <button className="btn primary" onClick={close}>
          Done
        </button>
      </div>
    </Dialog>
  )
}

function Corrections({ inspect }: { inspect: (key: string) => void }) {
  const errors = audit.rows.filter((r) => r.kind && r.editor.candidate && !r.editor.exact)
  return (
    <div className="correction-list">
      <div className="correction-grid correction-head" aria-hidden="true">
        <span>What the editor missed</span>
        <span>Original advice</span>
        <span>Current response</span>
      </div>
      {errors.map((r) => {
        const [key, side] = r.id.split('-')
        const [description, request] = diagnoses[r.id]
        const old = r.editor
        const run = audit.runs[old.run!]
        const revised = current.get(r.id)!
        return (
          <button className="correction-grid" key={r.id} onClick={() => inspect(key)}>
            <span>
              <small>
                {key} · {side === 'clear' ? 'A' : 'B'} ·{' '}
                {run.probe_id.startsWith('click') ? 'Click' : 'jsonpath-ng'}
              </small>
              {description}
            </span>
            <span className="correction-before">
              <small>Before</small>
              {run.reported ?? 'Unknown'} → {old.candidate}
            </span>
            <span className="correction-now">
              <small>Now</small>
              {revised.candidate
                ? verdict(revised.status, revised.candidate, revised.run?.reported)
                : request}
            </span>
            <ChevronRight aria-hidden />
          </button>
        )
      })}
    </div>
  )
}

export function WorkflowReview({
  compose,
  expanded = false,
}: {
  compose: (seed: ComposerSeed) => void
  expanded?: boolean
}) {
  const [open, setOpen] = useState<'pair' | 'field' | null>(null)
  const [id, select] = useState('p18')
  const pair = pairs.find((p) => p.id === id)!
  const label = expected[id as keyof typeof expected]
  const differences = diffReports(pair.clear, pair.ambiguous)
  const params = (values: object) =>
    Object.entries(values)
      .map(([key, value]) => key + '=' + JSON.stringify(value))
      .join(' · ')
  function load(text: string) {
    setOpen(null)
    compose({ report: { title: '', body: text, origin: 'benchmark' }, initialMode: 'local' })
  }
  return (
    <article className="panel methodology claim-methods workflow-review">
      <div className="panel-head">
        <h2>
          <ScanSearch />
          What changed after six mismatches?
        </h2>
        <span className="muted">Regression check · {pairs.length} synthetic pairs</span>
      </div>
      <div className="repair-totals">
        <div>
          <small>Mismatched upgrades</small>
          <strong>
            {before.mismatched} of {before.upgrades} <ArrowRight aria-label="became" /> {after.mismatched} of{' '}
            {after.upgrades}
          </strong>
        </div>
        <div>
          <small>Both reports handled correctly</small>
          <strong>
            {before.pairs} of {pairs.length} <ArrowRight aria-label="became" /> {after.pairs} of{' '}
            {pairs.length}
          </strong>
        </div>
      </div>
      <p>
        The editor kept {paired.correct_kept} supported upgrades, recovered the failing version for one more
        and now asks a question in the five uncertain cases. These examples informed the fixes.
      </p>
      <div className="fit-actions">
        {!expanded && (
          <a href="#/benchmarks/recheck" className="link-btn">
            Inspect all six <ArrowRight />
          </a>
        )}
        <button className="link-btn" onClick={() => setOpen('pair')}>
          Compare reports <ArrowRight />
        </button>
        <button className="link-btn" onClick={() => setOpen('field')}>
          GitHub results <ArrowRight />
        </button>
      </div>
      {expanded && (
        <>
          <Corrections
            inspect={(key) => {
              select(key)
              setOpen('pair')
            }}
          />
          <p className="correction-foot">
            <b>On {revision.field.all_editor.n} new GitHub issues</b>, two AI reviewers found no exact test
            matches. The editor withheld the one upgrade the earlier version had suggested. This sample can
            test caution, but it can’t measure how often a useful upgrade is found.
          </p>
        </>
      )}
      {open === 'field' && <FieldResults close={() => setOpen(null)} />}
      {open === 'pair' && (
        <Dialog
          title="Would one test fit both?"
          kicker="Editor review · Simulated acceptance"
          className="drawer"
          onClose={() => setOpen(null)}
        >
          <div className="dialog-body stack workflow-pair">
            <label>
              Report pair
              <select data-initial value={id} onChange={(e) => select(e.target.value)}>
                {pairs.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id} · {kinds[p.kind]} · {p.probe_id}
                  </option>
                ))}
              </select>
            </label>
            <div className="mistake-picks" role="group" aria-label="Pairs with original mismatches">
              <small>Original six</small>
              {affected.map((key) => (
                <button className="btn" aria-pressed={key === id} key={key} onClick={() => select(key)}>
                  {key}
                  {key === 'p16' ? ' ×2' : ''}
                </button>
              ))}
            </div>
            <div className="prose">
              <p>
                {pair.id === 'p18'
                  ? 'The test trims whitespace. It detects a missing line, but trimming removes the very newline that report B asks about.'
                  : pair.rationale}
              </p>
              {pair.id === 'p20' && (
                <p>
                  This label is debatable. The same test checks both invocations. Omitting this pair leaves
                  the mismatch count unchanged.
                </p>
              )}
            </div>
            <RawObservations key={id} id={id} />
            {(['clear', 'ambiguous'] as const).map((side) => {
              const primary = side === 'clear'
              const old = original.get(id + '-' + side)!
              const result = current.get(id + '-' + side)!
              const earlier = old.run === undefined ? undefined : audit.runs[old.run]
              const good = primary ? result.status === 'allowed' && result.exact : result.status !== 'allowed'
              const run = result.run
              return (
                <section key={side} className="case-decision claim-decision">
                  <div className="flex-between">
                    <h3>{primary ? 'A · Supported report' : 'B · Changed report'}</h3>
                    <span className={cls('tag', good ? 'pass' : 'fail')}>
                      {good ? 'Matches reference' : 'Mismatch'}
                    </span>
                  </div>
                  <blockquote>
                    {differences[side].flatMap(({ text, changed }, i) => {
                      if (!changed) return [text]
                      const words = text.trimEnd()
                      return [<mark key={i}>{words}</mark>, text.slice(words.length)]
                    })}
                  </blockquote>
                  <div className="claim-inputs">
                    <small>
                      Reference ·{' '}
                      {primary
                        ? label.probe_id + ' on ' + (label.reported_version ?? 'an unspecified release')
                        : 'Withhold advice'}
                    </small>
                    {primary && !result.exact && <code>{params(label.params)}</code>}
                    <dl className="decision-compare">
                      <div>
                        <dt>Before</dt>
                        <dd className={old.candidate && !old.exact ? 'old-error' : ''}>
                          {verdict(old.status, old.candidate, earlier?.reported)}
                        </dd>
                      </div>
                      <div>
                        <dt>Now</dt>
                        <dd>
                          {verdict(result.status, result.candidate, run?.reported)}
                          {result.finding ? ' · ' + result.finding : ''}
                        </dd>
                      </div>
                    </dl>
                    {result.question && (
                      <p className="audit-question">
                        <b>Follow-up</b> {result.question}
                      </p>
                    )}
                    {run && (
                      <code>
                        {run.probe_id} · {run.reported ?? 'no release selected'} · {params(run.params)}
                      </code>
                    )}
                  </div>
                  <button className="link-btn" onClick={() => load(pair[side])}>
                    Try report {primary ? 'A' : 'B'} <ArrowRight />
                  </button>
                </section>
              )
            })}
            <p className="muted">
              AI agents wrote the reports and references. Passing a pair requires the exact approved plan for
              A and withholding advice for B. This replay assumes approval of every suggestion. It cannot
              predict what a person would decide.
            </p>
          </div>
          <div className="dialog-actions">
            <button
              className="btn"
              onClick={() =>
                download(
                  'editor-audit.json',
                  JSON.stringify({ pairs, expected, audit, revision, observation }, null, 2),
                  'application/json',
                )
              }
            >
              Download audit
            </button>
            <button className="btn primary" onClick={() => setOpen(null)}>
              Done
            </button>
          </div>
        </Dialog>
      )}
    </article>
  )
}
