import { useEffect, useRef, useState } from 'react'
import { ChevronDown, FileSearch, Search } from 'lucide-react'
import { request } from './api'
import { pointTo, type PointerQuery } from './pointer'
import ranking from '../../benchmarks/coverage-ranking-model.json'
import { cls, CopyButton, errorMessage, External, Loading, Notice } from './ui'
import type { PackageName, Report, Studio } from './types'
import './related.css'

const names = { keyword: 'Keyword', dense: 'Semantic', hybrid: 'Hybrid' }
type Method = keyof typeof names
type Source = PackageName | 'project'
const launch = "sh './Launch Still Broken.command' --project '/path/to/your/repo'"
interface Hit {
  path: string
  name: string
  node: string
  line: number
  end: number
  url: string | null
  matches: string[]
  keyword_rank: number | null
  dense_rank: number | null
  also?: Hit[]
}
interface Results {
  package: Source
  version: string
  repository: string
  ref: string
  tests: number
  files: number
  results: Record<Method, Hit[]>
}
const examples: Record<PackageName, [string, string]> = {
  click: ['Shell completion', 'Tab completion suggests hidden commands in the shell.'],
  'jsonpath-ng': ['Regular expressions', 'Filtering on a field with a regular expression.'],
  pydash: ['Rounding', 'Rounding decimals to a given precision.'],
}

function StartingPoint({ data, report }: { data: Results; report: PointerQuery }) {
  const chosen = pointTo(
    { title: report.title.trim(), body: report.body.trim() },
    data.results,
    ranking.model,
  )
  const lead = chosen && data.results[chosen.method][0]
  if (!lead?.url || !chosen)
    return (
      <p className="reading-caution">
        The local model found no strong starting point among the first results. You can still inspect each
        ranking below.
      </p>
    )
  const shared = lead.matches.slice(0, 3).join(', ')
  const methods = (Object.keys(names) as Method[]).filter((k) => data.results[k][0]?.node === lead.node)
  return (
    <div className="reading-lead">
      <div className="flex-between">
        <strong>Suggested starting point</strong>
        <small>Local model</small>
      </div>
      <External href={lead.url}>
        <code>{lead.name}</code>
      </External>
      <p>
        First in {new Intl.ListFormat('en').format(methods.map((k) => names[k]))}.
        {shared && ' Shared terms include ' + shared + '.'} Review the assertion before borrowing it.
      </p>
      <small>
        On 168 Click reports the model highlighted 76 tests. Two AI reviewers agreed on 13 direct matches and
        34 related setups. No test ran here.
      </small>
    </div>
  )
}

function Matches({ data, query }: { data: Results; query?: PointerQuery }) {
  const [mode, setMode] = useState<Method>('keyword')
  const hits = data.results[mode]
  const local = data.package === 'project'
  const exact = hits.length > 0 && hits.every((h) => h.keyword_rank == null && h.dense_rank == null)
  return (
    <div className="related-results">
      {query && !exact && data.package === 'click' && data.version === '8.5.1' && (
        <StartingPoint data={data} report={query} />
      )}
      <div className="flex-between">
        <div>
          <h3>{local ? 'Local checkout' : data.package + ' ' + data.version}</h3>
          <small>
            {data.tests} tests in {data.files} files ·{' '}
            {local ? (
              'index ' + data.ref.slice(0, 7)
            ) : (
              <External href={'https://github.com/' + data.repository + '/tree/' + data.ref}>
                {data.ref.slice(0, 7)}
              </External>
            )}
          </small>
        </div>
        <div className="segmented" role="group" aria-label="Search method">
          {(Object.keys(names) as Method[]).map((key) => (
            <button key={key} aria-pressed={mode === key} onClick={() => setMode(key)}>
              {names[key]}
            </button>
          ))}
        </div>
      </div>
      <p role="status" className="search-hint">
        {exact
          ? 'Exact match for a test name or ID. The three methods use the same direct lookup.'
          : hits.length
            ? mode === 'keyword'
              ? 'Ranks matching names and calls. Each file shows its strongest match.'
              : mode === 'dense'
                ? 'Ranks by similarity to the report using local embeddings. Check for unrelated results.'
                : 'Combines keyword and semantic ranks when the index has at least one keyword match.'
            : 'No matches for this method. Try the API name, another package or a different method.'}
      </p>
      {hits.length > 0 && (
        <ol>
          {hits.map((hit, i) => (
            <li key={mode + hit.node}>
              <span aria-hidden="true">{i + 1}</span>
              <div>
                {hit.url ? (
                  <External href={hit.url}>
                    <code>
                      {hit.path} · L{hit.line}–{hit.end}
                    </code>
                  </External>
                ) : (
                  <code className="local-path">
                    {hit.path} · L{hit.line}–{hit.end}
                  </code>
                )}
                <code className="match-file">{hit.name}</code>
                <div className="match-reason">
                  {hit.matches.length > 0 ? (
                    <span>Shared terms · {hit.matches.join(', ')}</span>
                  ) : (
                    <span>Semantic match only</span>
                  )}
                  {!exact && mode === 'hybrid' && (
                    <span>
                      Test ranks · keyword {hit.keyword_rank ?? '—'}, semantic {hit.dense_rank ?? '—'}
                    </span>
                  )}
                </div>
                {!!hit.also?.length && (
                  <details className="other-tests">
                    <summary>
                      {hit.also.length} more {hit.also.length === 1 ? 'test' : 'tests'} in this file
                    </summary>
                    {hit.also.map((h) => {
                      const title = (
                        <code>
                          {h.name} · L{h.line}–{h.end}
                        </code>
                      )
                      return (
                        <div key={h.node}>
                          <div>
                            {h.url ? <External href={h.url}>{title}</External> : title}
                            {h.matches.length > 0 && <small>Shared terms · {h.matches.join(', ')}</small>}
                          </div>
                          <CopyButton iconOnly label={'Copy test ID for ' + h.name} text={h.node} />
                        </div>
                      )
                    })}
                    <small>These matches also contributed to the file’s rank.</small>
                  </details>
                )}
              </div>
              <CopyButton iconOnly label={'Copy test ID for ' + hit.name} text={hit.node} />
            </li>
          ))}
        </ol>
      )}
      <small>
        {local
          ? 'Paths are relative to your checkout. Copy the test ID to find the definition locally. Restart to pick up edits.'
          : 'Each function is a reading suggestion. Open its lines on GitHub or copy the test ID for this checkout.'}{' '}
        No test was run.
      </small>
    </div>
  )
}

export function RelatedTests({
  report,
  suggest = false,
  initial,
  query = '',
  project,
}: {
  report?: Report
  suggest?: boolean
  initial?: PackageName | null
  project?: Studio['project']
  query?: string
}) {
  const [open, setOpen] = useState(!report)
  const [pkg, setPkg] = useState<Source | ''>(
    project && (!report || !initial) ? 'project' : (initial ?? (report ? '' : 'click')),
  )
  const [text, setText] = useState(query)
  const [data, setData] = useState<Results>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const last = useRef<AbortController | null>(null)
  useEffect(() => () => last.current?.abort(), [])
  function clear() {
    last.current?.abort()
    setData(undefined)
    setError('')
    setLoading(false)
  }
  async function search(key = pkg, body = text) {
    clear()
    if (!key || (!report && body.trim().length < 4)) return
    const controller = new AbortController()
    last.current = controller
    setLoading(true)
    try {
      const result = await request<Results>(
        'related',
        { report: report ?? { body }, package: key },
        controller.signal,
      )
      if (!controller.signal.aborted) setData(result)
    } catch (e) {
      if (!controller.signal.aborted) setError(errorMessage(e))
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }
  return (
    <section className={cls('related', report ? 'embedded' : 'panel')}>
      {report ? (
        <button
          className="related-toggle"
          aria-expanded={open}
          onClick={() => {
            if (!open && !data && pkg && !loading) void search()
            setOpen(!open)
          }}
        >
          <FileSearch /> Find related tests <ChevronDown className={cls(open && 'flip')} />
        </button>
      ) : (
        <div className="related-top">
          <div className="flex-between">
            <h2>Search test files</h2>
            <a className="link-btn" href="#/benchmarks/location">
              How well does it work?
            </a>
          </div>
          <p>
            {project ? (
              <>
                Indexed {project.tests.toLocaleString('en-US')} tests in {project.files} files from your
                checkout. {project.skipped ? project.skipped + ' files skipped. ' : ''}The index stays in
                memory until you stop this workbench.
              </>
            ) : (
              'Search names and calls in 1,302 tests from three repositories. The search runs locally and leaves your history unchanged.'
            )}
          </p>
          {!project && (
            <details className="project-guide">
              <summary>
                Use your own Python checkout <ChevronDown />
              </summary>
              <p>
                Start another workbench from the Still Broken folder. Replace the path with a local repository
                you trust.
              </p>
              <div className="project-command">
                <code>{launch}</code>
                <CopyButton text={launch} iconOnly label="Copy launch command" />
              </div>
              <p>
                The indexer reads test files once and saves nothing to disk. It never imports the project or
                runs its tests. Local processes can query relative paths and identifiers while the server is
                running.
              </p>
            </details>
          )}
        </div>
      )}
      {open && (
        <div className="related-body">
          {report ? (
            <p className="search-hint">
              Search this report and any included context locally, even if no runnable test fits.
            </p>
          ) : (
            <label>
              Describe a behavior
              <textarea
                rows={3}
                maxLength={32000}
                value={text}
                onChange={(e) => {
                  setText(e.target.value)
                  clear()
                }}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                    e.preventDefault()
                    void search()
                  }
                }}
                placeholder="Paste a report, a function name or a description of the symptom."
              />
            </label>
          )}
          <div className="related-form">
            <select
              aria-label="Search repository"
              value={pkg}
              onChange={(e) => {
                const name = e.target.value as Source
                clear()
                setPkg(name)
                if (report) void search(name)
              }}
            >
              {!pkg && (
                <option disabled value="">
                  Choose a package
                </option>
              )}
              {project && <option value="project">Local checkout</option>}
              {Object.keys(examples).map((k) => (
                <option key={k} value={k}>
                  {k}
                </option>
              ))}
            </select>
            <button
              className={cls('btn', !report && 'primary')}
              disabled={loading || !pkg || (!report && text.trim().length < 4)}
              onClick={() => void search()}
            >
              {loading ? (
                <Loading>Searching</Loading>
              ) : (
                <>
                  <Search />
                  Search tests
                </>
              )}
            </button>
          </div>
          {!report && (
            <div className="related-try">
              <span>{project ? 'Bundled examples' : 'Try'}</span>
              {(Object.entries(examples) as [PackageName, [string, string]][]).map(
                ([key, [label, example]]) => (
                  <button
                    key={key}
                    className="link-btn"
                    onClick={() => {
                      setPkg(key)
                      setText(example)
                      void search(key, example)
                    }}
                  >
                    {label}
                  </button>
                ),
              )}
            </div>
          )}
          {error && <Notice error>{error}</Notice>}
          {data && <Matches data={data} query={suggest ? report : undefined} />}
        </div>
      )}
    </section>
  )
}
