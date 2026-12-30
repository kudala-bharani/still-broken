import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Braces,
  ChevronDown,
  FileText,
  FileUp,
  FlaskConical,
  Github,
  Layers,
  Play,
  RotateCw,
  ShieldCheck,
  X,
} from 'lucide-react'
import { api, download } from './api'
import type { Studio } from './types'
import { RelatedTests } from './RelatedTests'
import {
  exampleApi,
  exampleMarkdown,
  finding,
  groups,
  headline,
  type Draft,
  type ExampleReport as Report,
  type ReplayPackage,
  type Measurement,
  type Outcome,
  type Proposal,
  type ReplaySeed,
  type SavedExample,
} from './examplesApi'
import { cls, CopyButton, External, Loading, ms, Notice, errorMessage } from './ui'
import { ReleaseDifference } from './ReleaseDifference'
import { ExpectedHTML } from './ExpectedHTML'
import teaching from './replayExamples.json'
import './example-replay.css'

// Original, short teaching fixtures inspired by public reports. Do not imply
// that the GitHub text or any package call was loaded or executed at start.
const samples = teaching as {
  package: ReplayPackage
  title: string
  body: string
  short: string
  source?: string
  num?: number
}[]
const blank: Report = { title: '', body: '' }
const json = (value: unknown) => JSON.stringify(value, null, 2)
function initial(i: number): Report {
  const r = samples[i]
  return { package: r.package, title: r.title, body: r.body }
}

function Inputs({ spec, exact }: { spec: Proposal['spec']; exact?: Record<string, string> }) {
  return (
    <dl className="replay-inputs">
      {Object.entries(spec).map(([key, val]) => (
        <div key={key}>
          <dt>{key.replaceAll('_', ' ')}</dt>
          <dd>
            <pre>{typeof val === 'string' ? val : (exact?.[key] ?? JSON.stringify(val))}</pre>
          </dd>
        </div>
      ))}
    </dl>
  )
}

function Raw({ label, value, exact }: { label: string; value: unknown; exact: string | null }) {
  const source = exact ?? json(value)
  return (
    <div className="lab-raw">
      <div>
        <span>{label}</span>
        <CopyButton iconOnly label={'Copy ' + label.toLowerCase()} text={source} className="ghost" />
      </div>
      <pre tabIndex={0} aria-label={label}>
        {source}
      </pre>
    </div>
  )
}

function Evidence({ sample }: { sample: Proposal }) {
  return (
    <>
      <h2>{sample.summary}</h2>
      <p>{sample.limit}</p>
      <Inputs spec={sample.spec} exact={sample.exact_inputs} />
      {sample.expected && (
        <div className="lab-expect">
          <span>Expected literal</span>
          <code>{sample.expected.literal_json ?? JSON.stringify(sample.expected.value)}</code>
        </div>
      )}
      <details className="lab-detail">
        <summary>
          Show source excerpts <ChevronDown />
        </summary>
        {[...new Set([...sample.evidence, ...(sample.expected ? [sample.expected.evidence] : [])])].map(
          (text, i) => (
            <pre key={i}>{text}</pre>
          ),
        )}
      </details>
    </>
  )
}

function Versions({
  draft,
  selected,
  select,
}: {
  draft: Draft
  selected: string[]
  select: (list: string[]) => void
}) {
  const reported = draft.reported?.version
  const all = draft.releases.filter((r) => r.compatible).map((r) => r.version)
  const standard = draft.releases.filter((r) => r.compatible && !r.archive).map((r) => r.version)
  const archive = draft.releases.filter((r) => r.archive)
  const named = archive.find((r) => r.version === reported)
  const needsEarlierPython = archive.some((r) => r.python_311_only && !r.compatible)
  return (
    <>
      {reported && (
        <small className="lab-version-note">
          {all.includes(reported)
            ? 'Reported release ' +
              reported +
              (selected.includes(reported) ? ' is selected.' : ' is outside this selection.')
            : named?.python_311_only
              ? 'Reported release ' + reported + ' needs Python 3.11 for extension loading.'
              : 'Reported release ' + reported + ' is unavailable. Only local versions can be compared.'}
          {named?.compatible && !selected.includes(named.version) && (
            <button className="link-btn" onClick={() => select([...selected, named.version])}>
              Include {named.version}
            </button>
          )}
        </small>
      )}
      {draft.reported?.status === 'ambiguous' && (
        <small className="lab-version-note">
          The reported version is unclear. No release is treated as the failing baseline.
        </small>
      )}
      <details className="lab-detail lab-releases">
        <summary>
          {selected.length} of {all.length} releases selected
          {archive.length ? ' · Includes archive options' : ''} <ChevronDown />
        </summary>
        {archive.length > 0 && (
          <p className="lab-archive">
            The default comparison uses {standard.length} releases. Select earlier releases individually or
            include all {all.length} compatible versions.
            {needsEarlierPython && (
              <>
                {' '}
                Five older versions require Python 3.11. Start another local session with{' '}
                <code>python3.11 -EsBS -m stillbroken serve --port 0 --open</code> to use them.
              </>
            )}
          </p>
        )}
        <div className="lab-selection">
          {archive.length > 0 && (
            <button className="link-btn" onClick={() => select(standard)}>
              Default {standard.length}
            </button>
          )}
          <button className="link-btn" onClick={() => select(all)}>
            Select all
          </button>
          <button className="link-btn" onClick={() => select(all.slice(-2))}>
            Latest two
          </button>
          <button className="link-btn" onClick={() => select([])}>
            Clear
          </button>
        </div>
        <div className="lab-grid">
          {draft.releases.map((r) => (
            <label key={r.version} className={cls(!r.compatible && 'muted')}>
              <input
                type="checkbox"
                checked={selected.includes(r.version)}
                disabled={!r.compatible}
                onChange={(e) =>
                  select(
                    e.target.checked ? [...selected, r.version] : selected.filter((v) => v !== r.version),
                  )
                }
              />
              {r.version}
              {r.yanked && <small>Yanked</small>}
              {r.archive && r.compatible && <small className="archive-label">Archive</small>}
              {!r.compatible && <small>{r.python_311_only ? 'Python 3.11' : 'Incompatible'}</small>}
            </label>
          ))}
        </div>
      </details>
    </>
  )
}

function Observation({ rows, index, result }: { rows: Measurement[]; index: number; result: Outcome }) {
  const first = rows[0]
  return (
    <article className={cls('lab-observation', !!first.error && 'unmeasured')}>
      <div className="lab-observation-side">
        <span className="eyebrow">
          {first.error ? 'Unmeasured' : 'Observation ' + String(index + 1).padStart(2, '0')}
        </span>
        <h3>{headline(first.result, result.package, result.spec)}</h3>
        <div className="lab-version-list">
          {rows.map((r) => (
            <External key={r.version} href={r.url}>
              {r.version}
              {r.yanked ? ' · yanked' : ''}
            </External>
          ))}
        </div>
        {result.matching && !first.error && (
          <small className="lab-literal">
            {result.matching.includes(first.version)
              ? 'Matches the expected literal'
              : 'Differs from the expected literal'}
          </small>
        )}
      </div>
      {first.error ? (
        <Notice error>{first.error}</Notice>
      ) : (
        <Raw
          label={'Observed on ' + rows.length + (rows.length === 1 ? ' release' : ' releases')}
          value={first.result}
          exact={first.exact_json}
        />
      )}
    </article>
  )
}

function Results({
  result,
  edit,
  busy,
  run,
  summary,
  scope,
  expected,
  reported,
}: {
  result: Outcome
  edit: () => void
  busy: string
  run: () => void
  summary?: string
  scope?: string
  expected?: Proposal['expected']
  reported?: string | null
}) {
  const report = exampleMarkdown(result, expected)
  const comparison = result.comparison
  const segments = groups(result)
  const previous = segments[0].at(-1)
  const next = segments[1]?.[0]
  const third = segments.length === 3 ? segments[2]?.[0] : null
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    heading.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [result])
  return (
    <section className="replay-results">
      <div className="lab-actions">
        <button className="link-btn" disabled={!!busy} onClick={edit}>
          <ArrowLeft />
          Review inputs
        </button>
        <div>
          <button className="btn" onClick={run} disabled={!!busy}>
            {busy ? (
              <Loading>{busy}</Loading>
            ) : (
              <>
                <RotateCw />
                Run again
              </>
            )}
          </button>
          <button className="btn" onClick={() => download('example-replay.md', report, 'text/markdown')}>
            <FileText />
            Markdown
          </button>
          <button
            className="btn primary"
            onClick={() => download('example-receipt.json', result.receipt, 'application/json')}
          >
            <Braces />
            Save receipt
          </button>
        </div>
      </div>
      {comparison && (
        <Notice error={!comparison.matches}>
          {comparison.matches
            ? 'Replay matches every saved observation.'
            : 'Changed or unmeasured releases include ' + comparison.changed_or_failed.join(', ') + '.'}{' '}
          {comparison.saved_python !== result.python
            ? 'The original run used Python ' + comparison.saved_python + '.'
            : ''}
        </Notice>
      )}
      <div className="panel replay-summary">
        <div className="lab-heading">
          <span className={'pkg ' + result.package}>
            <FlaskConical />
            {result.package}
          </span>
          <span className="eyebrow">Example replay</span>
        </div>
        <h1 ref={heading} tabIndex={-1}>
          {finding(result)}
        </h1>
        {previous?.result &&
          next?.result &&
          result.observed === result.releases.length &&
          headline(previous.result, result.package, result.spec) !==
            headline(next.result, result.package, result.spec) && (
            <div className="lab-change" aria-label="First observed difference">
              <span>
                <code>{previous.version}</code>
                {headline(previous.result, result.package, result.spec)}
              </span>
              <ArrowRight />
              <span>
                <code>{next.version}</code>
                {headline(next.result, result.package, result.spec)}
              </span>
              {third?.result &&
                headline(third.result, result.package, result.spec) !==
                  headline(next.result, result.package, result.spec) && (
                  <>
                    <ArrowRight />
                    <span>
                      <code>{third.version}</code>
                      {headline(third.result, result.package, result.spec)}
                    </span>
                  </>
                )}
            </div>
          )}
        <p>{scope || 'Replayed the inputs from the saved receipt.'}</p>
        <dl className="lab-stats">
          <div>
            <dt>Releases measured</dt>
            <dd>
              {result.observed} / {result.releases.length}
            </dd>
          </div>
          <div>
            <dt>Distinct results</dt>
            <dd>{result.distinct}</dd>
          </div>
          <div>
            <dt>Runs per release</dt>
            <dd>{result.repeats}</dd>
          </div>
          <div>
            <dt>Elapsed</dt>
            <dd>{ms(result.duration_ms)}</dd>
          </div>
        </dl>
        <div className="lab-scope">
          <ShieldCheck />
          <span>
            Local Python {result.python} · Controls checked before and after runs in each of two processes. A
            change between tested releases does not establish a fix.
          </span>
        </div>
      </div>
      <ReleaseDifference key={result.digest} result={result} reported={reported} />
      <ExpectedHTML key={'html-' + result.digest} result={result} />
      <div className="lab-heading result-heading">
        <h2>Observed behavior</h2>
        <small>Grouped by consecutive tested releases</small>
      </div>
      {expected && (
        <div className="lab-expect">
          <span>Expected literal</span>
          <code>{expected.literal_json ?? JSON.stringify(expected.value)}</code>
        </div>
      )}
      <div className="panel result-rows">
        {segments.map((rows, i) => (
          <Observation key={rows[0].version} rows={rows} result={result} index={i} />
        ))}
      </div>
      <details className="panel lab-detail lab-provenance">
        <summary>
          Inputs and artifact hashes <ChevronDown />
        </summary>
        {summary && <p>{summary}</p>}
        <Inputs spec={result.spec} exact={result.exact_inputs} />
        <p>SHA-256 of each local release file</p>
        {result.releases.map((r) => (
          <div key={r.version} className="lab-hash">
            <strong>{r.version}</strong>
            <code>{r.sha256}</code>
          </div>
        ))}
        <div className="lab-hash">
          <strong>Receipt</strong>
          <code>{result.digest}</code>
        </div>
      </details>
      <p className="lab-privacy">
        Exports include the selected inputs and measured outputs. Review them before sharing. Use the JSON
        receipt to repeat this comparison.
      </p>
    </section>
  )
}

export function ExampleReplay({
  seed,
  start,
  project,
}: {
  seed?: ReplaySeed
  start?: string
  project?: Studio['project']
}) {
  const defaultIndex = Math.max(
    0,
    samples.findIndex((entry) => entry.package === start),
  )
  const [report, setReport] = useState<Report>(
    seed ? ('report' in seed ? seed.report : blank) : initial(defaultIndex),
  )
  const [sampleNumber, setNumber] = useState<number | null>(seed ? null : defaultIndex)
  const [saved, setSaved] = useState<SavedExample | undefined>(
    seed && 'saved' in seed ? seed.saved : undefined,
  )
  const [draft, setDraft] = useState<Draft>()
  const [choice, setChoice] = useState(0)
  const [versions, setVersions] = useState<string[]>([])
  const [busy, setBusy] = useState('')
  const [url, setUrl] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [error, setError] = useState('')
  const [outcome, setOutcome] = useState<Outcome>()
  const input = useRef<HTMLInputElement>(null)
  const area = useRef<HTMLTextAreaElement>(null)
  const sample = draft?.candidates[choice]
  const searchable =
    draft?.package === 'click' || draft?.package === 'pydash' || draft?.package === 'jsonpath-ng'
      ? draft.package
      : null
  const hasInput = (report.title + report.body).trim().length >= 4
  useEffect(() => {
    setDraft(undefined)
    setChoice(0)
    setVersions([])
    if (saved || !hasInput) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      exampleApi
        .plan(report, controller.signal)
        .then((d) => {
          if (controller.signal.aborted) return
          setDraft(d)
          setVersions(d.releases.filter((r) => r.compatible && !r.archive).map((r) => r.version))
        })
        .catch((err) => {
          if (!controller.signal.aborted) setError(errorMessage(err))
        })
    }, 170)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [report, hasInput, saved])
  function update(r: Report, n: number | null = null) {
    setDraft(undefined)
    setChoice(0)
    setSaved(undefined)
    setError('')
    setReport(r)
    setNumber(n)
    setOutcome(undefined)
  }
  function useSample(n: number) {
    setImportOpen(false)
    setUrl('')
    update(initial(n), n)
  }
  async function work(label: string, task: () => Promise<void>) {
    if (busy) return
    setError('')
    setBusy(label)
    try {
      await task()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy('')
    }
  }
  function importGithub() {
    if (!url.trim()) return
    work('Reading issue', async () => {
      const next = await api.issue(url.trim())
      update({ ...next, origin: 'github' })
      setImportOpen(false)
      setUrl('')
    })
  }
  function loadSaved(file?: File) {
    if (!file) return
    work('Checking receipt', async () => {
      if (file.size > 200000) throw Error('Choose a JSON receipt under 200 KB.')
      const next = await exampleApi.inspect(await file.text())
      setSaved(next)
      setDraft(undefined)
      setImportOpen(false)
      setOutcome(undefined)
      setNumber(null)
    })
  }
  function run() {
    work('Comparing', async () => {
      if (saved) setOutcome(await exampleApi.replay(saved.raw))
      else if (sample) setOutcome(await exampleApi.run(report, sample.id, versions))
    })
  }
  const useDemo = sampleNumber !== null ? samples[sampleNumber] : undefined
  const edit = (value: Partial<Report>) => update({ ...report, ...value, edited: true })
  const count = saved ? saved.versions.length : versions.length
  return (
    <div className="replay-page">
      {error && <Notice error>{error}</Notice>}
      {outcome ? (
        <Results
          result={outcome}
          summary={sample?.summary}
          scope={sample?.limit}
          expected={sample?.expected}
          reported={draft?.reported?.version}
          edit={() => {
            setOutcome(undefined)
            setError('')
          }}
          busy={busy}
          run={run}
        />
      ) : (
        <>
          <div className="section-heading">
            <div>
              <h1>Example replay</h1>
              <p>Compare a small example from a report across local releases.</p>
            </div>
            <div className="actions">
              <button
                className="btn"
                disabled={!!busy}
                aria-expanded={importOpen}
                onClick={() => {
                  setImportOpen(!importOpen)
                  setError('')
                }}
              >
                <Github />
                Import issue
              </button>
              <button className="btn" disabled={!!busy} onClick={() => input.current?.click()}>
                <FileUp />
                Open receipt
              </button>
              <input
                ref={input}
                type="file"
                hidden
                accept=".json,application/json"
                aria-label="Example receipt"
                onChange={(e) => {
                  loadSaved(e.target.files?.[0])
                  e.target.value = ''
                }}
              />
            </div>
          </div>
          {importOpen && (
            <form
              className="lab-import panel"
              onSubmit={(e) => {
                e.preventDefault()
                importGithub()
              }}
            >
              <label>
                Public GitHub issue URL
                <input
                  type="url"
                  autoFocus
                  value={url}
                  placeholder="https://github.com/owner/repo/issues/123"
                  onChange={(e) => setUrl(e.target.value)}
                />
                <small>Reads the title and body only. The comparison stays local.</small>
              </label>
              <button type="submit" className="btn primary" disabled={!!busy || !url.trim()}>
                {busy ? (
                  <Loading>{busy}</Loading>
                ) : (
                  <>
                    Read issue
                    <ArrowRight />
                  </>
                )}
              </button>
            </form>
          )}
          <fieldset disabled={!!busy} className="replay-controls">
            <div className="lab-samples" aria-label="Sample reports">
              {samples.map((s, i) => (
                <button key={s.package} aria-pressed={sampleNumber === i} onClick={() => useSample(i)}>
                  <span className={'replay-dot ' + s.package} />
                  <span>{s.short}</span>
                  <small>{s.package}</small>
                </button>
              ))}
              <button
                onClick={() => {
                  update(blank)
                  setImportOpen(false)
                  requestAnimationFrame(() => area.current?.focus())
                }}
              >
                <X /> Clear
              </button>
            </div>
            <div className="lab-columns">
              <section className="panel lab-source">
                {saved ? (
                  <>
                    <div className="lab-heading">
                      <Braces />
                      <h2>Saved example</h2>
                    </div>
                    <p>
                      {saved.package} · {saved.versions.length} releases · Python {saved.python}
                    </p>
                    <Inputs spec={saved.spec} exact={saved.exact_inputs} />
                    <span className="eyebrow">Receipt SHA-256</span>
                    <code className="lab-digest">{saved.digest}</code>
                    <button className="link-btn" onClick={() => update(report)}>
                      Return to report
                      <ArrowRight />
                    </button>
                  </>
                ) : (
                  <>
                    <div className="lab-heading">
                      <h2>Report</h2>
                      {useDemo?.source && useDemo.num ? (
                        <External href={'https://github.com/' + useDemo.source + '/issues/' + useDemo.num}>
                          Adapted from #{useDemo.num}
                        </External>
                      ) : useDemo ? (
                        <small>Built-in example</small>
                      ) : report.url ? (
                        <External href={report.url}>
                          {report.edited ? 'Edited · ' : ''}
                          {report.repository} #{report.number}
                        </External>
                      ) : (
                        <small>Stays in this tab</small>
                      )}
                    </div>
                    <label>
                      Package
                      <select
                        value={report.package ?? ''}
                        onChange={(e) =>
                          edit({
                            package: (e.target.value || null) as ReplayPackage | null,
                            repository: e.target.value ? report.repository : undefined,
                          })
                        }
                      >
                        <option value="">Detect from text</option>
                        <option value="click">click</option>
                        <option value="jsonpath-ng">jsonpath-ng</option>
                        <option value="pydash">pydash</option>
                        <option value="markdown">Python-Markdown</option>
                        <option value="python-dateutil">python-dateutil</option>
                      </select>
                    </label>
                    <label>
                      Title
                      <input
                        value={report.title}
                        maxLength={512}
                        placeholder="What happened?"
                        onChange={(e) => edit({ title: e.target.value })}
                      />
                    </label>
                    <label className="lab-editor">
                      Issue body
                      <textarea
                        ref={area}
                        spellCheck={false}
                        value={report.body}
                        maxLength={32000}
                        placeholder="Paste the smallest failing call and its inputs…"
                        onChange={(e) => edit({ body: e.target.value })}
                      />
                    </label>
                    <small>
                      Use literal inputs and remove secrets. Linked issues and attachments are ignored.
                    </small>
                  </>
                )}
              </section>
              <section className="panel lab-preview">
                <div className="lab-heading">
                  <span className="eyebrow">
                    <FlaskConical />
                    Review inputs
                  </span>
                  {!!(saved?.package || draft?.package) && (
                    <span className={'pkg ' + (saved?.package ?? draft?.package)}>
                      {saved?.package ?? draft?.package}
                    </span>
                  )}
                </div>
                {saved ? (
                  <>
                    <h2>Repeat the saved check</h2>
                    <p>
                      We’ll validate the input and wheel hashes, repeat the measurement and flag any changes.
                      A matching receipt cannot verify who made it.
                    </p>
                    <div className="lab-version-list">
                      {saved.versions.map((v) => (
                        <code key={v}>{v}</code>
                      ))}
                    </div>
                  </>
                ) : !draft && hasInput && !error ? (
                  <Loading>Reading the example</Loading>
                ) : draft && sample ? (
                  <>
                    {draft.candidates.length > 1 && (
                      <label>
                        Choose a call
                        <select value={choice} onChange={(e) => setChoice(Number(e.target.value))}>
                          {draft.candidates.map((c, i) => (
                            <option key={c.id} value={i}>
                              {i + 1}. {c.summary}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    <Evidence sample={sample} />
                    <Versions draft={draft} selected={versions} select={setVersions} />
                  </>
                ) : (
                  <div className="lab-prompt">
                    <Layers />
                    <h2>
                      {draft?.withheld
                        ? 'Use a sanitized example'
                        : hasInput
                          ? 'No complete example yet'
                          : 'Paste a call to get started'}
                    </h2>
                    <p>
                      {draft?.hint ??
                        'Try a Click command, a JSONPath query, a pydash call, a Python-Markdown document or a dateutil example.'}
                    </p>
                    {draft?.request && (
                      <details className="lab-detail lab-request">
                        <summary>
                          Ask for a smaller example <ChevronDown />
                        </summary>
                        <p>{draft.request}</p>
                        <CopyButton text={draft.request} label="Copy request" />
                      </details>
                    )}
                    {!draft?.withheld && (
                      <button className="link-btn" onClick={() => area.current?.focus()}>
                        Edit report <ArrowRight />
                      </button>
                    )}
                  </div>
                )}
                {(sample || saved) && (
                  <div className="lab-run">
                    <button className="btn primary" onClick={run} disabled={!count || !!busy}>
                      {busy ? (
                        <Loading>{busy}</Loading>
                      ) : (
                        <>
                          <Play />
                          {saved ? 'Replay' : 'Run on'} {count} release{count === 1 ? '' : 's'}
                        </>
                      )}
                    </button>
                    <small>Only the inputs shown go to the release worker. No issue code runs.</small>
                  </div>
                )}
              </section>
            </div>
          </fieldset>
          {hasInput && !saved && draft && !sample && !draft.withheld && (searchable || project) && (
            <section className="lab-fallback">
              <h2>Where to look next</h2>
              <p>
                Search the test suite for the behavior in this report. Review the linked lines before adapting
                a test. Search results cannot confirm a bug or suggest an upgrade.
              </p>
              <RelatedTests
                suggest={searchable === 'click'}
                project={project}
                initial={searchable}
                report={{ title: report.title, body: report.body }}
              />
            </section>
          )}
          <div className="lab-scope">
            <ShieldCheck />
            <span>
              Each release runs three times across two isolated processes with verified wheels. Example replay
              measures behavior without giving upgrade advice.{' '}
              <a href="#/benchmarks/coverage">See results on GitHub reports</a>
            </span>
          </div>
        </>
      )}
    </div>
  )
}
