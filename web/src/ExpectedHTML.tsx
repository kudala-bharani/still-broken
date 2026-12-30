import { useState } from 'react'
import { ChevronDown, FileCode2 } from 'lucide-react'
import { compareHTML, htmlText } from './htmlCheck'
import { CopyButton } from './ui'
import { download } from './api'
import { markdownTest } from './markdownTest'
import type { Outcome } from './examplesApi'

const categories = {
  same: 'Exact HTML',
  different: 'Different HTML',
  exceptions: 'Raised an exception',
  missing: 'Unmeasured',
}
const keys = Object.keys(categories) as (keyof typeof categories)[]

export function ExpectedHTML({ result }: { result: Outcome }) {
  const [draft, setDraft] = useState('')
  const [source, setSource] = useState('')
  const [applied, setApplied] = useState(false)
  if (result.package !== 'markdown' || !['render', 'convert'].includes(String(result.spec.operation)))
    return null
  const oversized = draft.length > 64_000
  const groups = applied && !oversized ? compareHTML(result, draft) : null
  const test = groups ? markdownTest(result, draft, source) : null
  const options = result.releases.filter((r) => htmlText(r) !== undefined)
  const summary = groups
    ? [
        'Expected HTML comparison · ' + (source ? 'output from ' + source : 'manual input'),
        'Receipt SHA-256 ' + result.digest,
        ...keys.map((key) => categories[key] + ' · ' + (groups[key].join(', ') || 'None')),
      ].join('\n')
    : ''
  return (
    <details className="panel lab-detail html-check">
      <summary>
        <span>
          <FileCode2 aria-hidden />
          Check expected HTML
        </span>
        <ChevronDown aria-hidden />
      </summary>
      <p>
        Paste a test’s expected HTML or use a measured output. Only the final HTML is compared. Spaces and
        line breaks count. Pasted line endings use LF.
      </p>
      <div className="html-options">
        {options.length > 0 && (
          <label>
            Use output from
            <select
              value={source}
              onChange={(e) => {
                const version = e.target.value
                const row = options.find((r) => r.version === version)
                setSource(version)
                setDraft(row ? (htmlText(row) ?? '') : '')
                setApplied(false)
              }}
            >
              <option value="">Manual input</option>
              {options.map((r) => (
                <option value={r.version} key={r.version}>
                  {r.version}
                  {r.yanked ? ' · yanked' : ''}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          className="btn"
          onClick={() => {
            setApplied(false)
            setDraft('')
            setSource('')
          }}
        >
          Clear expectation
        </button>
      </div>
      <label>
        Expected HTML
        <textarea
          rows={3}
          value={draft}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          placeholder="Paste plain text or leave blank to test for an empty string"
          onChange={(e) => {
            setSource('')
            setDraft(e.target.value)
            setApplied(false)
          }}
        />
      </label>
      <div className="html-submit">
        <button className="btn primary" disabled={oversized} onClick={() => setApplied(true)}>
          {draft === '' ? 'Check empty output' : 'Check HTML'}
        </button>
        <small>
          {oversized
            ? 'Use at most 64,000 characters. No comparison was made.'
            : 'Runs in this tab. Your expectation stays out of the receipt and report.'}
        </small>
      </div>
      <div role="status" aria-atomic="true">
        {groups && (
          <div className="html-groups">
            <div className="flex-between">
              <strong>
                {groups.same.length} exact {groups.same.length === 1 ? 'match' : 'matches'} across{' '}
                {result.releases.length} releases
              </strong>
              <CopyButton text={summary} label="Copy summary" />
            </div>
            <dl>
              {keys.map(
                (key) =>
                  groups[key].length > 0 && (
                    <div key={key}>
                      <dt>{categories[key]}</dt>
                      <dd>{groups[key].join(', ')}</dd>
                    </div>
                  ),
              )}
            </dl>
          </div>
        )}
      </div>
      {test && groups && (
        <details className="lab-ci markdown-unit">
          <summary>
            Use this check in your project <ChevronDown aria-hidden />
          </summary>
          <p>
            This standalone test compares the final HTML with your expectation. It uses your installed
            Python-Markdown and skips metadata. Review the input, settings and expected output before sharing.
          </p>
          {!groups.same.length && (
            <p>
              <strong>No measured release returned this HTML.</strong> Keep this test if it describes the
              behavior you want.
            </p>
          )}
          <pre tabIndex={0} aria-label="Python test preview">
            <code>{test.code}</code>
          </pre>
          <div className="lab-ci-actions">
            <button className="btn primary" onClick={() => download(test.name, test.code, 'text/x-python')}>
              <FileCode2 aria-hidden /> Download Python test
            </button>
            <CopyButton text={test.code} label="Copy test" />
          </div>
          <p>Run in your project’s Python environment</p>
          <pre tabIndex={0} aria-label="Run Python test">
            <code>python3 {test.name}</code>
          </pre>
        </details>
      )}
    </details>
  )
}
