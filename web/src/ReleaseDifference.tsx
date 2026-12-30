import { useState } from 'react'
import { ArrowRight, ChevronDown, GitCompareArrows } from 'lucide-react'
import type { Outcome } from './examplesApi'
import { suggestedPair, readoutDiff, shortDiff, copyDiff } from './readoutDiff'
import { CopyButton } from './ui'
import { download } from './api'

export function ReleaseDifference({ result, reported }: { result: Outcome; reported?: string | null }) {
  const [pair, setPair] = useState(() => suggestedPair(result.releases, reported))
  if (!pair) return null
  const [left, right] = pair
  const same = left.observation_id === right.observation_id
  const command =
    'python3 -EsBS -m stillbroken.lab check --reference ' +
    left.version +
    ' --version ' +
    right.version +
    ' < example-receipt.json'
  const lines = same ? [] : shortDiff(readoutDiff(left.exact_json!, right.exact_json!))
  const picker = (side: 0 | 1) => (
    <label>
      {side === 0 ? 'From release' : 'To release'}
      <select
        value={pair[side].version}
        onChange={(ev) => {
          const next = result.releases.find((r) => r.version === ev.target.value)
          if (!next?.result || !next.exact_json) return
          if (next === pair[1 - side]) setPair([right, left])
          else setPair(side === 0 ? [next, right] : [left, next])
        }}
      >
        {result.releases.map((r) => (
          <option key={r.version} value={r.version} disabled={!r.result || !r.exact_json}>
            {r.version}
            {r.version === reported ? ' · reported' : ''}
            {r.yanked ? ' · yanked' : ''}
            {!r.result ? ' · unmeasured' : ''}
          </option>
        ))}
      </select>
    </label>
  )
  return (
    <details className="panel lab-detail lab-difference">
      <summary>
        <span>
          <GitCompareArrows aria-hidden />
          Compare two releases
        </span>
        <span>
          <code>
            {left.version} → {right.version}
          </code>
          <ChevronDown aria-hidden />
        </span>
      </summary>
      <div className="lab-pair">
        {picker(0)}
        <ArrowRight aria-hidden />
        {picker(1)}
        <CopyButton
          key={left.version + '-' + right.version}
          text={copyDiff(left, right, result.digest)}
          label="Copy comparison"
        />
      </div>
      <p aria-live="polite">
        {same
          ? 'Both releases returned exactly the same observation.'
          : 'Lines marked − come from ' + left.version + '. Lines marked + come from ' + right.version + '.'}
      </p>
      {!same && (
        <pre tabIndex={0} aria-label="Observation differences">
          <code>
            {lines.map((line, i) => (
              <span key={i} className={line.kind}>
                {line.kind === 'remove'
                  ? '− '
                  : line.kind === 'add'
                    ? '+ '
                    : line.kind === 'gap'
                      ? '… '
                      : '  '}
                {line.text}
                {'\n'}
              </span>
            ))}
          </code>
        </pre>
      )}
      <details className="lab-ci">
        <summary>
          Use this comparison as a regression check <ChevronDown aria-hidden />
        </summary>
        <p>
          Choose the release whose behavior you expect under <b>From release</b>. Save the receipt in the
          project folder. This command rechecks <b>{left.version}</b> before comparing <b>{right.version}</b>{' '}
          with it.
        </p>
        <pre tabIndex={0} aria-label="Regression command">
          <code>{command}</code>
        </pre>
        <div className="lab-ci-actions">
          <button
            type="button"
            className="btn"
            onClick={() => download('example-receipt.json', result.receipt, 'application/json')}
          >
            Download test receipt
          </button>
          <CopyButton key={command} text={command} label="Copy command" />
        </div>
        <p>
          Exit codes are 0 for an exact match, 1 for a difference and 2 for an invalid or inconclusive check.
          The receipt includes the example inputs and observed outputs.
        </p>
      </details>
    </details>
  )
}
