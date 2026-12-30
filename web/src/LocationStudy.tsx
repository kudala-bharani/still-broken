import { useEffect, useState } from 'react'
import { ArrowRight, ChevronRight, Download, FileSearch } from 'lucide-react'
import { download, request } from './api'
import { cls, Dialog, errorMessage, External, Loading, niceDate, Notice } from './ui'
import './location-study.css'

const methods = {
  largest: 'Largest files',
  filenames: 'Filenames',
  names: 'Test names only',
  keyword: 'Keyword',
  dense: 'Semantic',
  hybrid: 'Hybrid',
}
type Method = keyof typeof methods
type Group = 'all' | 'novel' | 'reachable' | 'single' | 'distinct'
const rankings = (transfer: boolean) =>
  (Object.keys(methods) as Method[]).filter((m) => transfer || !['filenames', 'names'].includes(m))
interface Metrics {
  n: number
  methods: Record<Method, { top1: number; top3: number; mrr10: number }>
  paired: Record<string, { gains: number; losses: number }>
}
interface Row {
  number: number
  created_at: string
  url: string
  pr: number
  pr_url: string
  commit: string
  commit_url: string
  commit_date: string
  reachable: boolean
  overlap: boolean
  paths: string[]
  predictions: Record<Method, string[]>
}
type Contributors = Partial<Record<Method, string[][]>>
interface AuditRow {
  number: number
  changed: string[]
  representatives: Record<Exclude<Method, 'largest'>, string[]>
}
interface Study extends Record<Group, Metrics> {
  sizes?: Record<string, number>
  context?: {
    methods: Partial<
      Record<Method, { expanded: number; leading_count: number; expanded_count: number; gained: number[] }>
    >
    additional: Record<string, Contributors>
  }
  audit?: {
    n: number
    missing: number
    reachable: number
    methods: Record<Method, { function_top3: number | null }>
    rows: AuditRow[]
  }
  version: string
  ref: string
  total_files: number
  total_tests: number
  rows: Row[]
}

function first(r: Row, m: Method) {
  const hit = r.predictions[m].findIndex((p) => r.paths.includes(p))
  return hit < 0 ? null : hit + 1
}
const found = (r: Row, m: Method) => (first(r, m) ?? 11) <= 3

function Case({
  row,
  audit,
  additional,
  snapshot,
  transfer,
  close,
}: {
  row: Row
  audit?: AuditRow
  additional?: Contributors
  transfer: boolean
  snapshot: string
  close: () => void
}) {
  const url = (sha: string, path: string) =>
    'https://github.com/' + (transfer ? 'pytest-dev/pytest' : 'pallets/click') + '/blob/' + sha + '/' + path
  return (
    <Dialog
      title={(transfer ? 'pytest #' : 'Click #') + row.number}
      onClose={close}
      kicker={'Opened ' + niceDate(row.created_at)}
    >
      <div className="dialog-body stack location-detail">
        <p>
          <External href={row.url}>Issue #{row.number}</External> ·{' '}
          <External href={row.pr_url}>Pull request #{row.pr}</External> ·{' '}
          <External href={row.commit_url}>Merge {row.commit.slice(0, 7)}</External>
        </p>
        <div>
          <h3>Changed in the fix · {niceDate(row.commit_date)}</h3>
          {row.paths.map((p) => (
            <External key={p} href={url(row.commit, p)}>
              <code>{p}</code>
            </External>
          ))}
          {!row.reachable && (
            <p>No changed test file was available in the older index. This counts as a miss.</p>
          )}
          {transfer && !row.predictions.keyword.length && (
            <p>
              This report exceeded the 32,000-character intake limit. Only the baseline that ignores the
              report could return a file.
            </p>
          )}
          {row.overlap && <p>The issue appeared in earlier project material.</p>}
        </div>
        {audit && (
          <div>
            <h3>Were those functions changed?</h3>
            <p>
              {audit.changed.length
                ? 'The merge changed these test definitions from the older index.'
                : 'None of the tests added or modified in the merge appeared under the same name and file in the older index.'}
            </p>
            {audit.changed.map((node) => (
              <code key={node} className="changed-node">
                {node}
              </code>
            ))}
          </div>
        )}
        <div>
          <h3>First three files in each ranking</h3>
          <p>
            Open the historical code. A check mark means the file changed in the merge.{' '}
            {additional && 'A plus sign marks an additional test that contributed to the file score.'}
          </p>
          {rankings(transfer).map((m) => (
            <div className="location-ranks" key={m}>
              <h4>{methods[m]}</h4>
              <ol>
                {row.predictions[m].slice(0, 3).map((p, i) => (
                  <li key={p}>
                    <External href={url(snapshot, p)}>
                      <code>{p}</code>
                    </External>
                    {row.paths.includes(p) && <span className="tag pass">✓ Changed</span>}
                    {audit && m !== 'largest' && (
                      <small className="audit-function">
                        {audit.representatives[m][i].slice(p.length + 2)}
                        {audit.changed.includes(audit.representatives[m][i]) && <b> · Function changed</b>}
                      </small>
                    )}
                    {audit &&
                      additional?.[m]?.[i]?.map((node) => (
                        <small key={node} className="audit-function supporting-test">
                          + {node.slice(p.length + 2)}
                          {audit.changed.includes(node) && <b> · Function changed</b>}
                        </small>
                      ))}
                  </li>
                ))}
                {!row.predictions[m].length && <li>No result</li>}
              </ol>
            </div>
          ))}
        </div>
      </div>
    </Dialog>
  )
}

export function LocationStudy({
  transfer,
  switchStudy,
}: {
  transfer: boolean
  switchStudy: (route: string) => void
}) {
  const [study, setStudy] = useState<Study>()
  const [error, setError] = useState('')
  const [group, setGroup] = useState<Group>('all')
  const [method, setMethod] = useState<Method>('keyword')
  const [filter, setFilter] = useState('all')
  const [detail, setDetail] = useState<Row>()
  useEffect(() => {
    const controller = new AbortController()
    request<Study>(transfer ? 'benchmarks/transfer' : 'benchmarks/location', undefined, controller.signal)
      .then(setStudy)
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorMessage(e))
      })
    return () => controller.abort()
  }, [transfer])
  if (error) return <Notice error>{error}</Notice>
  if (!study) return <Loading>Checking the search study</Loading>
  const { n, methods: scores, paired } = study[group]
  const ids = new Set<string>()
  const sample = study.rows
    .map((r) =>
      study.sizes ? { ...r, reachable: r.paths.some((path) => Object.hasOwn(study.sizes!, path)) } : r,
    )
    .filter((r) => {
      if (group === 'novel') return !r.overlap
      if (group === 'single') return r.paths.length === 1
      if (group === 'distinct') {
        if (ids.has(r.commit)) return false
        ids.add(r.commit)
        return true
      }
      return group === 'all' || r.reachable
    })
  const audit = study.audit
  const support = study.context?.methods[method === 'largest' ? 'keyword' : method]
  const project = transfer ? 'pytest' : 'Click'
  const rows = sample.filter(
    (r) =>
      filter === 'all' ||
      (filter === 'hits' && found(r, method)) ||
      (filter === 'misses' && !found(r, method)) ||
      (filter === 'disagree' && found(r, 'hybrid') !== found(r, 'keyword')),
  )
  return (
    <div className="results-stack location-study">
      <div className="segmented location-chooser" aria-label="Search study" role="group">
        <button aria-pressed={!transfer} onClick={() => switchStudy('location')}>
          Click · 49 issues
        </button>
        <button aria-pressed={transfer} onClick={() => switchStudy('transfer')}>
          pytest · 80 issues
        </button>
      </div>
      <div className="study-intro">
        <p>
          {transfer ? (
            <>
              Does search work on a different project? We indexed 2,209 tests in 105 files from pytest{' '}
              {study.version}, then ranked files for 80 later issues. The same three search methods ran
              without tuning.
            </>
          ) : (
            <>
              Given a Click issue, could we have pointed a maintainer to a test file changed in the eventual
              fix? Search had access to {study.total_tests} tests in {study.total_files} files from Click{' '}
              {study.version}, released before these reports.
            </>
          )}
        </p>
        <button
          className="btn"
          onClick={() =>
            download(
              project.toLowerCase() + '-test-search.json',
              JSON.stringify(study, null, 2),
              'application/json',
            )
          }
        >
          <Download />
          Study data
        </button>
      </div>
      <article className="panel scoring">
        <div className="panel-head">
          <h2>
            <FileSearch />
            Changed file in the first three
          </h2>
          <select
            aria-label="Search sample"
            value={group}
            onChange={(e) => {
              setGroup(e.target.value as Group)
              setFilter('all')
            }}
          >
            <option value="all">All {study.all.n} issues</option>
            {transfer ? (
              <>
                <option value="single">One changed file ({study.single.n})</option>
                <option value="distinct">One issue per merge ({study.distinct.n})</option>
              </>
            ) : (
              <option value="novel">New issue IDs ({study.novel.n})</option>
            )}
            <option value="reachable">File in index ({study.reachable.n})</option>
          </select>
        </div>
        <div className={cls('score-grid', transfer && 'six-scores')}>
          {rankings(transfer).map((m) => {
            const s = scores[m]
            return (
              <button aria-pressed={m === method} key={m} onClick={() => setMethod(m)}>
                <h3>{methods[m]}</h3>
                <strong>
                  {s.top3} / {n}
                </strong>
                <small>{s.top1} ranked first</small>
                <div className="meter" aria-hidden="true">
                  <span style={{ width: (100 * s.top3) / n + '%' }} />
                </div>
                <span>MRR@10 · {s.mrr10.toFixed(3)}</span>
              </button>
            )
          })}
        </div>
        <p className="paired-score" role="status">
          {transfer ? (
            <>
              Keyword search found a file in{' '}
              <b>
                {scores.keyword.top3} of {n}
              </b>
              , compared with {scores.filenames.top3} for filename overlap. Adding calls and identifiers to
              test names gained {paired.names.gains} hits and lost {paired.names.losses}.
            </>
          ) : (
            <>
              Hybrid found a file for {paired.keyword.gains} issues that keyword search missed and missed{' '}
              {paired.keyword.losses} that keyword search found. <b>Keyword is the default.</b> Hybrid needed
              to beat it in the first three and at least tie it at rank one on the full sample.
            </>
          )}
        </p>
        {audit ? (
          <div className="audit-result">
            <h3>How close was the suggested function?</h3>
            <p>
              In a follow-up check on all {audit.n} issues,{' '}
              <b>{method === 'largest' ? 'keyword search' : methods[method].toLowerCase() + ' search'}</b>{' '}
              pointed to a changed test definition in{' '}
              <b>
                {audit.methods[method === 'largest' ? 'keyword' : method].function_top3} of {audit.n}
              </b>
              . Only {audit.reachable} issues had a changed definition under the same name and file in the
              older index.
            </p>
            {support && (
              <details className="reading-cost">
                <summary>What if I read the other matches in each file?</summary>
                <p>
                  Expanding all three files raises the number of test names from {support.leading_count} to{' '}
                  {support.expanded_count} across this sample. The expanded lists contain a changed function
                  for {support.expanded} of {audit.n} issues. This follow-up gives readers a larger list to
                  inspect.
                </p>
                {support.gained.length > 0 && (
                  <div>
                    Additional hits{' '}
                    {support.gained.map((n) => (
                      <button
                        key={n}
                        className="link-btn"
                        onClick={() => setDetail(study.rows.find((r) => r.number === n))}
                      >
                        #{n}
                      </button>
                    ))}
                  </div>
                )}
              </details>
            )}
          </div>
        ) : (
          <div className="audit-result">
            <h3>First suggestion or first three?</h3>
            <p>
              Across all 80 issues, hybrid found two more files in the top three. Keyword ranked a changed
              file first seven more times. Two reports exceeded the input limit and count as misses. A file
              match alone cannot confirm the bug.
            </p>
          </div>
        )}
        <a className="link-btn" href="#/library/search">
          Try the current index <ArrowRight />
        </a>
      </article>
      <details className="methodology panel">
        <summary>
          What does a hit mean?
          <ChevronRight />
        </summary>
        <div className="prose">
          <p>
            Each hit is one issue where at least one predicted file changed in the first qualifying merge.
            Other files can also be relevant. This is a way to measure where to start reading. It cannot
            establish which test failed, or whether an issue was reproduced.
          </p>
          {transfer ? (
            <p>
              We took the first 80 qualifying reports in merge order from 2025 through December 27, 2026. Each
              had an explicit closing reference and an added or changed test file. Two share a merge. The
              simple filename method counts overlap, breaking ties by file size. “Test names only” uses the
              keyword ranker on test and file names. Inputs may include later edits.
            </p>
          ) : (
            <p>
              49 issues were linked to 48 merges through explicit closing references. One target was absent in
              Click {study.version}. The earlier snapshot and search methods were fixed before inspecting the
              results. Thirteen issue IDs had appeared in previous work. Issue text may include later edits.
            </p>
          )}
          <p>
            The baseline always suggests the biggest test files by number of definitions. Keyword uses
            weighted BM25, semantic uses a local embedding model, and hybrid combines both rankings. MRR@10
            averages the reciprocal of the first matching rank, giving zero for a miss in ten.
          </p>
          <p>
            The library searches recent snapshots and optionally a local checkout. These results apply only to
            this set of {project} issues. The download contains rankings, links and input digests. Report text
            stays out.
          </p>
        </div>
      </details>
      <article className="panel case-list">
        <div className="panel-head">
          <h2>
            {methods[method]}{' '}
            <span role="status" className="muted">
              {rows.length} of {n}
            </span>
          </h2>
          <select
            aria-label="Filter search results"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="all">All issues</option>
            <option value="hits">Found in top three</option>
            <option value="misses">Missed in top three</option>
            <option value="disagree">Keyword and hybrid differ</option>
          </select>
        </div>
        {rows.map((r) => (
          <button key={r.number} className="location-row" onClick={() => setDetail(r)}>
            <span>
              <strong>
                {project} #{r.number}
              </strong>
              <small>PR #{r.pr}</small>
            </span>
            <span>
              <small>Changed in the merge</small>
              <code>{r.paths.join(', ')}</code>
            </span>
            <span className={cls('tag', found(r, method) ? 'pass' : 'neutral')}>
              {found(r, method) ? 'Rank ' + first(r, method) : 'Miss'}
            </span>
            <ChevronRight />
          </button>
        ))}
        {rows.length === 0 && <p className="empty">No issues in this filter.</p>}
      </article>
      {detail && (
        <Case
          row={detail}
          audit={audit?.rows.find((r) => r.number === detail.number)}
          transfer={transfer}
          additional={study.context?.additional[String(detail.number)]}
          snapshot={study.ref}
          close={() => setDetail(undefined)}
        />
      )}
    </div>
  )
}
