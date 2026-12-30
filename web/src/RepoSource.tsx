import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowDown,
  ArrowUp,
  Code2,
  Expand,
  FileCode2,
  FileSearch,
  GitCompareArrows,
  Search,
  TestTubeDiagonal,
} from 'lucide-react'
import { cls, CopyButton, Dialog, errorMessage, Loading } from './ui'
import type { Comparison, DiffLine, Hits, Location, RepositoryConfig, Send, SourceHit } from './repoApi'

const basename = (path: string) => path.split('/').at(-1)
const address = (hit: Location) => hit.path + ':' + hit.line
const shortName = (hit: SourceHit) => [hit.owner, hit.name].filter(Boolean).join('.')
function signal(item: SourceHit) {
  if (item.signals?.line) return 'Traceback line'
  if (item.signals?.file) return 'File match'
  if (item.signals?.reference) return 'Named in report'
  if (item.signals?.linked_symbol) return 'Calls a related API'
  if (item.signals?.linked_test) return 'Linked test'
  return 'Related source'
}
function highlight(source: string): ReactNode {
  if (source.length > 1400) return source
  const tokens =
    /(#[^\n]*|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\b(?:def|class|if|else|elif|from|import|return|assert|raise|for|in|is|None|True|False|pass|with|as|not|lambda|yield|and|or|async|await|try|except)\b|\b[0-9]+\b|\b[a-zA-Z_]\w*(?=\())/g
  return source.split(tokens).map((part, j) =>
    j % 2 ? (
      <span
        key={j}
        className={
          part.startsWith('#')
            ? 'tok-comment'
            : /^['"]/.test(part)
              ? 'tok-string'
              : /^\d/.test(part)
                ? 'tok-number'
                : /^(?:def|class|if|else|elif|from|import|return|assert|raise|for|in|is|None|True|False|pass|with|as|not|lambda|yield|and|or|async|await|try|except)$/.test(
                      part,
                    )
                  ? 'tok-key'
                  : 'tok-fn'
        }
      >
        {part}
      </span>
    ) : (
      part
    ),
  )
}

function Lines({ lines, view }: { lines: DiffLine[]; view: string }) {
  const ref = useRef<HTMLPreElement>(null)
  useLayoutEffect(() => {
    const block = ref.current
    if (!block) return
    const change = block.querySelector('.added, .removed')
    const top = change
      ? change.getBoundingClientRect().top -
        block.getBoundingClientRect().top +
        block.scrollTop -
        block.clientHeight * 0.38
      : 0
    block.scrollTo(0, top)
  }, [view])
  return (
    <pre ref={ref} tabIndex={0} className="repo-lines" aria-label={view + ' source'}>
      <code>
        {lines.map(([kind, b, t, line], i) => (
          <span key={i} className={cls('repo-code-line', kind === '+' && 'added', kind === '-' && 'removed')}>
            <span aria-hidden="true" className="line-no">
              {kind === '+' ? t : (b ?? t)}
            </span>
            <span className="diff-marker">{kind}</span>
            <span>{highlight(line)}</span>
          </span>
        ))}
      </code>
    </pre>
  )
}

function SourceCode({
  preview,
  config,
  expand,
  expanded = false,
}: {
  preview: Comparison
  config: RepositoryConfig
  expand?: () => void
  expanded?: boolean
}) {
  const { base, target, diff } = preview
  const changes = diff?.filter((row) => row[0] !== ' ') ?? []
  const [side, setSide] = useState<'base' | 'target' | 'diff'>(changes.length ? 'diff' : 'base')
  const section = side === 'target' && target ? target : base
  const lines: DiffLine[] =
    side === 'diff' && diff
      ? diff
      : section.source.split('\n').map((line, i) => [' ', section.line + i, null, line])
  return (
    <>
      <div className="repo-source-code">
        <div className="repo-code-head">
          <span title={section.path}>
            <FileCode2 />
            {basename(section.path)}
          </span>
          {changes.length > 0 && (
            <span className="repo-change-count">
              <b>+{changes.filter((change) => change[0] === '+').length}</b>{' '}
              <i>−{changes.filter((change) => change[0] === '-').length}</i>
            </span>
          )}
          <span className="repo-gap" />
          {expand && (
            <button className="icon-btn" onClick={expand} aria-label="Expand source" title="Expand source">
              <Expand />
            </button>
          )}
          <CopyButton
            iconOnly
            label="Copy visible code"
            text={lines.map(([c, , , s]) => (side === 'diff' ? c : '') + s).join('\n')}
          />
        </div>
        <Lines
          lines={lines}
          view={
            side === 'diff'
              ? 'Change'
              : side === 'base'
                ? config.base_label
                : (config.target_label ?? 'Target')
          }
        />
        {section.clipped && (
          <p className="repo-code-limit">Excerpt ends here. Open the file locally for the full definition.</p>
        )}
      </div>
      {config.target && (
        <div className="repo-versions">
          {target ? (
            <>
              {changes.length > 0 && (
                <button aria-pressed={side === 'diff'} onClick={() => setSide('diff')}>
                  <GitCompareArrows />
                  Diff
                </button>
              )}
              <button aria-pressed={side === 'base'} onClick={() => setSide('base')}>
                {config.base_label}
              </button>
              <button aria-pressed={side === 'target'} onClick={() => setSide('target')}>
                {config.target_label}
              </button>
              {!changes.length && <small>Same excerpt</small>}
            </>
          ) : (
            <small>Couldn’t pair this definition with the other snapshot.</small>
          )}
        </div>
      )}
      {expanded && (
        <small>
          {section.path} · line {section.line}
        </small>
      )}
    </>
  )
}

export function RepoSource({
  config,
  send,
  analysis,
  query,
  focus,
}: {
  config: RepositoryConfig
  send: Send
  analysis?: Hits
  query: string
  focus?: SourceHit
}) {
  const [lookup, setLookup] = useState('')
  const [searching, setSearching] = useState(false)
  const [tab, setTab] = useState<'symbols' | 'tests'>('symbols')
  const [selected, setSelected] = useState<string>()
  const [expanded, setExpanded] = useState(false)
  const [all, setAll] = useState(false)
  const [search, setSearch] = useState<{ term: string; hits?: Hits; error?: string }>()
  const [source, setSource] = useState<{ key: string; value?: Comparison; error?: string }>()
  const term = searching ? lookup.trim() : query.trim().slice(0, 500)
  const results = search?.term === term ? search : undefined
  const ranked = searching ? undefined : analysis
  const hits = ranked ?? results?.hits
  const searchError = !ranked && results?.error
  useEffect(() => {
    setSelected(undefined)
    setSearch(undefined)
    setAll(false)
    if (ranked) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      send<Hits>(term ? 'search' : 'examples', term ? { query: term } : {}, controller.signal)
        .then((hits) => {
          if (!controller.signal.aborted) setSearch({ term, hits })
        })
        .catch((e) => {
          if (!controller.signal.aborted) setSearch({ term, error: errorMessage(e) })
        })
    }, 220)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [term, ranked, send])
  const chosen = focus ? address(focus) : ''
  useEffect(() => {
    setTab('symbols')
    setSelected(undefined)
    setAll(false)
    setSearching(false)
    setLookup('')
  }, [chosen, analysis])
  const matches = hits?.[tab] ?? []
  const pinned =
    tab === 'symbols' && !searching && focus && (matches.find((item) => address(item) === chosen) ?? focus)
  const pool = pinned ? [pinned, ...matches.filter((item) => address(item) !== chosen)] : matches
  const rows = pool.slice(0, all ? pool.length : 4)
  const first = pool[0]
  const current = pool.find((item) => address(item) === selected) ?? first
  const path = current?.path
  const line = current?.line
  const key = current ? address(current) : ''
  const preview = key === source?.key ? source.value : null
  const sourceError = key === source?.key && source.error
  useEffect(() => {
    setSource(undefined)
    if (!path || !line) return
    const controller = new AbortController()
    send<Comparison>('source', { path, line }, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setSource({ key, value })
      })
      .catch((err) => {
        if (!controller.signal.aborted) setSource({ key, error: errorMessage(err) })
      })
    return () => controller.abort()
  }, [path, line, key, send])
  function switchTab(next: 'symbols' | 'tests') {
    setAll(false)
    setTab(next)
    setSelected(undefined)
  }
  return (
    <aside className="repo-source panel" aria-label="Source explorer">
      <header className="repo-panel-head">
        <h2>
          <FileSearch />
          Source explorer
        </h2>
        <button
          className={cls('icon-btn', searching && 'pressed')}
          aria-pressed={searching}
          aria-label="Search project"
          title="Search project"
          onClick={() => setSearching(!searching)}
        >
          <Search />
        </button>
      </header>
      {searching && (
        <label className="repo-search">
          <Search />
          <input
            type="search"
            autoFocus
            value={lookup}
            maxLength={500}
            aria-label="Search definitions and tests"
            onChange={(e) => setLookup(e.target.value)}
            placeholder="Find an API or test"
          />
        </label>
      )}
      <div className="repo-switch" role="group" aria-label="Search results">
        <button aria-pressed={tab === 'symbols'} onClick={() => switchTab('symbols')}>
          <Code2 />
          Definitions{' '}
          {hits && (
            <span title="Related definitions">{tab === 'symbols' ? pool.length : hits.symbols.length}</span>
          )}
        </button>
        <button aria-pressed={tab === 'tests'} onClick={() => switchTab('tests')}>
          <TestTubeDiagonal />
          Tests {hits && <span title="Related tests">{hits.tests.length}</span>}
        </button>
      </div>
      {searchError && (
        <p className="repo-note error" role="alert">
          {searchError}
        </p>
      )}
      {!hits && !pinned ? (
        !searchError && (
          <div className="repo-note">
            <Loading>Reading index</Loading>
          </div>
        )
      ) : !rows.length ? (
        <p className="repo-note">
          No {tab === 'symbols' ? 'definitions' : 'tests'} found. Try a different name or search phrase.
        </p>
      ) : (
        <>
          <div className="repo-file-list">
            {rows.map((item) => (
              <button
                key={address(item)}
                className="repo-file"
                aria-pressed={key === address(item)}
                onClick={() => setSelected(address(item))}
              >
                {tab === 'symbols' ? (
                  <span className="repo-kind" aria-hidden="true">
                    {item.kind === 'class' ? 'C' : item.kind === 'method' ? 'm' : 'ƒ'}
                  </span>
                ) : (
                  <TestTubeDiagonal />
                )}
                <strong title={item.signature ?? item.name}>{shortName(item)}</strong>
                <span title={address(item)}>
                  {basename(item.path)}:{item.line}
                </span>
              </button>
            ))}
            {pool.length > 4 && (
              <button className="link-btn repo-more" aria-expanded={all} onClick={() => setAll(!all)}>
                {all ? <ArrowUp /> : <ArrowDown />}
                {all ? 'Show less' : `${pool.length - 4} more matches`}
              </button>
            )}
          </div>
          {current && (
            <div className="repo-source-body">
              <div className="repo-source-detail">
                <div>
                  <code title={address(current)}>{current.path}</code>
                  <small>{key === chosen ? 'Selected call' : signal(current)}</small>
                </div>
                {current.doc && (
                  <p>
                    {current.doc.slice(0, 180)}
                    {current.doc.length > 180 ? '…' : ''}
                  </p>
                )}
              </div>
              {sourceError ? (
                <p className="repo-note error" role="alert">
                  {sourceError}
                </p>
              ) : preview ? (
                <SourceCode preview={preview} config={config} key={key} expand={() => setExpanded(true)} />
              ) : (
                <Loading>Reading source</Loading>
              )}
            </div>
          )}
        </>
      )}
      {expanded && current && preview && (
        <Dialog
          title={shortName(current)}
          kicker="Indexed source"
          className="repo-dialog repo-expanded"
          onClose={() => setExpanded(false)}
        >
          <div className="dialog-body">
            <SourceCode preview={preview} config={config} expanded key={key} />
          </div>
        </Dialog>
      )}
    </aside>
  )
}
