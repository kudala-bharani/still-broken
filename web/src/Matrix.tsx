import { useState } from 'react'
import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronRight,
  CircleHelp,
  FileCode2,
  Grid2X2,
  ShieldCheck,
} from 'lucide-react'
import type { Check as TestCheck, Decision, Matrix, Release } from './types'
import { cls, CodeBlock, CopyButton, Dialog, External, ms, niceDate, Notice, pretty, Status } from './ui'

type MatrixContext = Pick<Decision, 'candidate' | 'warnings'>
type Focus = { version: string; check?: string }

function Inspector({
  matrix,
  decision,
  focus,
  choose,
  close,
}: {
  matrix: Matrix
  decision: MatrixContext
  focus: Focus
  choose: (f: Focus) => void
  close: () => void
}) {
  const row = matrix.releases.find((r) => r.version === focus.version)!
  const check = row.checks.find((c) => c.id === focus.check)
  const note = decision.warnings.find((w) => w.version === row.version && w.kind !== 'error')
  const peers = matrix.releases.map((r) => ({ row: r, check: r.checks.find((c) => c.id === focus.check) }))
  const contrasts = check
    ? peers.filter((p) => p.row.status !== 'error' && p.check && p.check.status !== check.status)
    : []
  const comparison =
    contrasts.find((p) => p.row.version === decision.candidate) ??
    contrasts.find((p) => !p.row.yanked) ??
    contrasts[0]
  return (
    <Dialog
      title={check?.label ?? `${matrix.package} ${row.version}`}
      kicker={check?.kind === 'control' ? 'Control check' : check ? 'Symptom check' : 'Release details'}
      onClose={close}
      className="drawer inspector"
    >
      <div className="dialog-body stack">
        <div className="version-picker" aria-label="Inspected release">
          {matrix.releases.map((r) => (
            <button
              type="button"
              key={r.version}
              className={cls(r.version === focus.version && 'selected')}
              aria-pressed={r.version === focus.version}
              onClick={() => choose({ ...focus, version: r.version })}
            >
              {r.version}
            </button>
          ))}
        </div>
        <div className="flex-between release-summary">
          <strong>
            {matrix.package} {row.version}
          </strong>
          <Status value={check?.status ?? row.status} />
        </div>
        {row.error && <Notice error>{row.error}</Notice>}
        {note && <Notice>{note.message}</Notice>}
        {check ? (
          <>
            <div className="observation">
              <div>
                <span className="micro">Expected</span>
                <code>{check.expected || "''"}</code>
              </div>
              <div className={check.status}>
                <span className="micro">Observed</span>
                <code>{check.observed || "''"}</code>
              </div>
            </div>
            {comparison && (
              <button
                className="compare"
                onClick={() => choose({ ...focus, version: comparison.row.version })}
              >
                <span>Compare with {comparison.row.version}</span>
                <Status value={comparison.check!.status} />
                <ArrowRight />
              </button>
            )}
            <div>
              <h3>Reproduction</h3>
              <p className="muted">
                Run with {matrix.package} {row.version} installed. This is the operation the worker called.
              </p>
              <CodeBlock source={check.code} />
            </div>
          </>
        ) : (
          <div className="check-list">
            {row.checks.map((c) => (
              <button key={c.id} onClick={() => choose({ ...focus, check: c.id })}>
                <span>{c.label}</span>
                <Status value={c.status} />
                <ChevronRight />
              </button>
            ))}
          </div>
        )}
        <div>
          <h3>Release record</h3>
          <dl className="pairs">
            <dt>Published</dt>
            <dd>{niceDate(row.published_at)}</dd>
            <dt>Requires Python</dt>
            <dd>{row.requires_python || 'Not specified'}</dd>
            <dt>Test environment</dt>
            <dd>Python {matrix.python}</dd>
            <dt>Release runtime</dt>
            <dd>{ms(row.duration_ms)}</dd>
            <dt>Source</dt>
            <dd>
              <External href={row.url}>View on PyPI</External>
            </dd>
            <dt>Wheel SHA-256</dt>
            <dd className="digest">
              <code>{row.sha256}</code>
              <CopyButton text={row.sha256} iconOnly label="Copy wheel hash" />
            </dd>
          </dl>
        </div>
      </div>
    </Dialog>
  )
}

function VersionHeader({
  row,
  candidate,
  onClick,
}: {
  row: Release
  candidate: string | null
  onClick: () => void
}) {
  return (
    <button className="version-head" onClick={onClick} title={'Release details for ' + row.version}>
      <strong>{row.version}</strong>
      {row.version === candidate ? (
        <span className="recommended">First eligible</span>
      ) : row.yanked ? (
        <span className="withdrawn">Yanked</span>
      ) : (
        <span>
          {pretty(
            row.status === 'fail'
              ? 'failing'
              : row.status === 'partial'
                ? 'partial'
                : row.status === 'error'
                  ? 'error'
                  : 'passing',
          )}
        </span>
      )}
    </button>
  )
}

export function MatrixPanel({
  matrix: m,
  decision: d,
  showTest,
}: {
  matrix: Matrix
  decision: MatrixContext
  showTest: () => void
}) {
  const [controls, setControls] = useState(false)
  const [focus, setFocus] = useState<Focus | null>(null)
  const [help, setHelp] = useState(false)
  const all = Array.from(new Map(m.releases.flatMap((r) => r.checks).map((c) => [c.id, c])).values())
  const main = all.filter((c) => c.kind === 'symptom')
  const control = all.filter((c) => c.kind === 'control')
  const passed = m.releases.every(
    (r) =>
      r.status !== 'error' && r.checks.filter((c) => c.kind === 'control').every((c) => c.status === 'pass'),
  )
  const visible = controls ? [...main, ...control] : main
  const renderCell = (row: Release, c: TestCheck) => {
    const obs = row.checks.find((x) => x.id === c.id)
    const status = obs?.status ?? 'error'
    return (
      <td key={row.version + '/' + c.id}>
        <button
          type="button"
          className={cls('result-cell', status)}
          onClick={() => setFocus({ version: row.version, check: c.id })}
          title={obs ? obs.observed : (row.error ?? 'Release details')}
          aria-label={`${c.label}, ${row.version}, ${status}. Inspect result`}
        >
          <Status value={status} />
        </button>
      </td>
    )
  }
  const renderCheck = (c: TestCheck) => (
    <tr key={c.id} className={cls(c.kind === 'control' && 'control-row')}>
      <th scope="row" title={c.label}>
        <span>
          {c.kind === 'control' && <ShieldCheck />}
          {c.label}
        </span>
      </th>
      {m.releases.map((row) => renderCell(row, c))}
    </tr>
  )
  const releaseButton = (row: Release) => (
    <VersionHeader row={row} candidate={d.candidate} onClick={() => setFocus({ version: row.version })} />
  )
  return (
    <article className={cls('panel matrix-panel', m.releases.length > 7 && 'many-releases')}>
      <div className="panel-head">
        <h2>
          <Grid2X2 />
          Release matrix
        </h2>
        <button className="link-btn" onClick={showTest}>
          <FileCode2 />
          View test
        </button>
      </div>
      {all.length > 0 ? (
        <div className="matrix-scroll" tabIndex={0} role="region" aria-label="Test results by release">
          <table className="matrix-table" style={{ minWidth: 124 + 83 * m.releases.length }}>
            <thead>
              <tr>
                <th scope="col" className="table-title">
                  Check
                </th>
                {m.releases.map((row) => (
                  <th scope="col" key={row.version}>
                    {releaseButton(row)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>{visible.map(renderCheck)}</tbody>
          </table>
          <div className="compact-matrix">
            <table>
              <thead>
                <tr>
                  <th scope="col">Release</th>
                  {visible.map((c, i) => (
                    <th scope="col" key={c.id}>
                      <span className="sr-only">{c.label}</span>
                      <b aria-hidden="true">{i + 1}</b>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {m.releases.map((r) => (
                  <tr key={r.version}>
                    <th scope="row">{releaseButton(r)}</th>
                    {visible.map((c) => renderCell(r, c))}
                  </tr>
                ))}
              </tbody>
            </table>
            <ol>
              {visible.map((c, i) => (
                <li key={c.id}>
                  <b aria-hidden="true">{i + 1}</b>
                  {c.label}
                  {c.kind === 'control' && <ShieldCheck aria-label="Control" />}
                </li>
              ))}
            </ol>
          </div>
        </div>
      ) : (
        <div className="matrix-errors">
          {m.releases.map((r) => (
            <button key={r.version} onClick={() => setFocus({ version: r.version })}>
              <code>{r.version}</code>
              <span>{r.error}</span>
              <ChevronRight />
            </button>
          ))}
        </div>
      )}
      <div className="matrix-footer">
        {control.length > 0 && (
          <button className="control-toggle" onClick={() => setControls(!controls)} aria-expanded={controls}>
            <ChevronDown className={cls(controls && 'flip')} />
            {controls ? 'Hide' : 'Show'} {control.length} control{control.length === 1 ? '' : 's'}
            {passed && (
              <span className="all-pass">
                <Check />
                All passed
              </span>
            )}
          </button>
        )}
        <button className="meta-button" onClick={() => setHelp(true)}>
          {m.repeats} repeats per check <CircleHelp />
        </button>
      </div>
      {focus && (
        <Inspector matrix={m} decision={d} focus={focus} choose={setFocus} close={() => setFocus(null)} />
      )}
      {help && (
        <Dialog title="Reading the matrix" onClose={() => setHelp(false)}>
          <div className="dialog-body stack prose">
            <p>
              The same reviewed Python operations run against each release. Select a cell to compare its
              actual output with the expected output and see the exact code.
            </p>
            <p>
              <strong>Controls</strong> check a nearby case that should work. A failing control, an unexpected
              exception or inconsistent observations across {m.repeats} attempts makes the release
              inconclusive.
            </p>
            <p>
              <strong>First eligible</strong> marks the earliest tested pass after the last failure that meets
              the selected Python constraints. Yanked releases can help explain history but never qualify for
              a recommendation.
            </p>
          </div>
        </Dialog>
      )}
    </article>
  )
}
