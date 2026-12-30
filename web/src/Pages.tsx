import { useState } from 'react'
import {
  Download,
  ClipboardList,
  FlaskConical,
  ArrowRight,
  Box,
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  Cpu,
  FileText,
  Github,
  GitBranch,
  History,
  Plus,
  Search,
  Trash2,
  Layers3 as FilesIcon,
  ChartNoAxesColumn as ChartIcon,
  Settings2 as SettingsIcon,
} from 'lucide-react'
import { modelName, type RepositoryConfig } from './repoApi'
import { download, runTitle } from './api'
import { RelatedTests } from './RelatedTests'
import { median, reviewLog } from './review'
import { cls, DecisionIcon, Dialog, niceDate, resultLabels, sourceLabel } from './ui'
import type { ComposerSeed, Investigation, Mode, PackageName, Studio } from './types'

export function Library({
  studio,
  compose,
  upstream,
  go,
}: Pick<Navigation, 'studio' | 'compose' | 'go'> & { upstream: boolean }) {
  const setUpstream = (value: boolean) => go(value ? 'library/search' : 'library')
  const [pkg, setPkg] = useState('')
  const [q, setQ] = useState('')
  const items = studio.catalog.filter(
    (p) =>
      (!pkg || p.package === pkg) &&
      [p.package, p.label, p.description, p.id].join(' ').toLowerCase().includes(q.toLowerCase().trim()),
  )
  return (
    <>
      <div className="section-heading">
        <div>
          <h1>Test library</h1>
          <p>Run a reviewed regression test or look for a test in the upstream code.</p>
        </div>
      </div>
      <div className="replay-path">
        <FlaskConical />
        <span>Have a failing call that falls outside these tests?</span>
        <button className="link-btn" onClick={() => go('replay')}>
          Open example replay <ArrowRight />
        </button>
      </div>
      <nav className="tabs library-tabs" aria-label="Test sources">
        <button aria-current={!upstream ? 'page' : undefined} onClick={() => setUpstream(false)}>
          Runnable tests
        </button>
        <button aria-current={upstream ? 'page' : undefined} onClick={() => setUpstream(true)}>
          Find upstream tests
        </button>
      </nav>
      {upstream ? (
        <RelatedTests project={studio.project} initial={(pkg || 'click') as PackageName} query={q} />
      ) : (
        <>
          <div className="library-filters">
            <div className="segmented">
              {['', ...Object.keys(studio.packages)].map((k) => (
                <button key={k} aria-pressed={pkg === k} onClick={() => setPkg(k)}>
                  {k || 'All'}
                </button>
              ))}
            </div>
            <label className="search-field">
              <Search />
              <input
                placeholder="Find a test"
                aria-label="Find a test"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </label>
          </div>
          <div className="library-grid">
            {items.map((p) => (
              <button className="panel test-card" key={p.id} onClick={() => compose({ probe: p })}>
                <div className="flex-between">
                  <span className={'pkg ' + p.package}>
                    <Box />
                    {p.package}
                  </span>
                  <span>{studio.packages[p.package].length} releases</span>
                </div>
                <h2>{p.label}</h2>
                <p>{p.description}</p>
                <div className="test-fields">
                  {Object.entries(p.defaults).map(([k, v]) => (
                    <code key={k}>
                      {k}={String(v)}
                    </code>
                  ))}
                </div>
                <div className="link-btn">
                  Configure test
                  <ArrowRight />
                </div>
              </button>
            ))}
          </div>
          {!items.length && (
            <div className="empty">
              <p>No matching tests.</p>
              <button
                className="btn"
                onClick={() => {
                  setQ('')
                  setPkg('')
                }}
              >
                Clear filters
              </button>
              <button className="link-btn" onClick={() => setUpstream(true)}>
                Search upstream instead <ArrowRight />
              </button>
            </div>
          )}
        </>
      )}
    </>
  )
}

interface Navigation {
  studio: Studio
  history: Investigation[]
  go: (r: string) => void
  compose: (s: ComposerSeed) => void
}

function Ratings({ history, close }: { history: Investigation[]; close: () => void }) {
  const log = reviewLog(history),
    n = log.entries.length
  const typical = median(
    log.entries.flatMap((r) => (r.result_to_first_rating_ms === null ? [] : [r.result_to_first_rating_ms])),
  )
  return (
    <Dialog title="Review log" onClose={close}>
      <div className="dialog-body stack">
        {n > 0 ? (
          <>
            <dl className="pairs">
              <dt>Rated investigations</dt>
              <dd>{n}</dd>
              <dt>Marked useful</dt>
              <dd>
                {log.entries.filter((r) => r.rating === 'useful').length} / {n}
              </dd>
              <dt>Drafts edited</dt>
              <dd>
                {log.entries.filter((r) => r.edited_reply).length} / {n}
              </dd>
              {typical !== null && (
                <>
                  <dt>Median time to first rating</dt>
                  <dd>{(typical / 1000).toFixed(1)} s</dd>
                </>
              )}
            </dl>
            <p className="muted">
              Elapsed time starts when results arrive and includes pauses. A useful rating is a personal
              judgment. Only rated investigations still in your history appear here.
            </p>
          </>
        ) : (
          <p>
            Rate an investigation below its release notes to add it to this log. Examples, study reports and
            replays stay excluded after edits.
          </p>
        )}
        <p>
          The export includes test IDs, package names, planner choices, edit flags, timings and ratings. It
          omits report text, URLs, input values and draft replies.
        </p>
        <p className="muted">
          This log stays in your browser until you download it. Ratings never train the model automatically.
        </p>
      </div>
      <div className="dialog-actions">
        <button className="btn" onClick={close}>
          Close
        </button>
        <button
          className="btn primary"
          disabled={!n}
          onClick={() => download('review-log.json', JSON.stringify(log, null, 2), 'application/json')}
        >
          <Download />
          Download review log
        </button>
      </div>
    </Dialog>
  )
}

export function HistoryPage({
  studio,
  history,
  go,
  compose,
  remove,
  remember,
}: { remove: (id: string) => void; remember: boolean } & Navigation) {
  const [confirmId, setConfirmId] = useState('')
  const [ratings, setRatings] = useState(false)
  const [query, setQuery] = useState('')
  const matches = history.filter((r) =>
    (runTitle(r) + ' ' + r.evidence.matrix.package + ' ' + r.evidence.decision.heading)
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  )
  return (
    <>
      <div className="section-heading">
        <div>
          <h1>Investigations</h1>
          <p>
            {remember
              ? 'The last 20 investigations are saved in this browser.'
              : 'History is kept for this tab session only.'}
          </p>
        </div>
        <div className="actions">
          <button className="btn" onClick={() => setRatings(true)}>
            <ClipboardList />
            Review log
          </button>
          <button className="btn primary" onClick={() => compose({})}>
            <Plus />
            New investigation
          </button>
        </div>
      </div>
      {ratings && <Ratings history={history} close={() => setRatings(false)} />}
      <article className="panel history-list">
        <div className="panel-head">
          <h2>
            <History />
            Recent runs
          </h2>
          {history.length > 0 && (
            <label className="search-field">
              <Search />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Find an investigation"
                placeholder="Find a run"
              />
            </label>
          )}
        </div>
        {matches.map((r) => (
          <div key={r.id} className="history-row">
            <button onClick={() => go('run/' + r.id)}>
              <DecisionIcon decision={r.evidence.decision} />
              <span>
                <strong>{runTitle(r)}</strong>
                <small>
                  {r.evidence.matrix.package} · {niceDate(r.evidence.created_at)}
                </small>
              </span>
              <span>{resultLabels[r.evidence.decision.code]}</span>
              <ChevronRight />
            </button>
            <button
              className="icon-btn"
              title="Delete run"
              aria-label={'Delete ' + runTitle(r)}
              onClick={() => setConfirmId(r.id)}
            >
              <Trash2 />
            </button>
          </div>
        ))}
        {!matches.length && (
          <div className="empty">
            <Clock3 />
            <h3>{history.length ? 'No matches' : 'Your first run will appear here'}</h3>
            <p>
              {history.length
                ? 'Try a different title or package.'
                : 'Start with a public issue, a pasted report or one of the examples below.'}
            </p>
          </div>
        )}
      </article>
      <h2 className="section-title">Example reports</h2>
      <div className="example-grid">
        {studio.examples.map((e) => (
          <button className="panel" key={e.id} onClick={() => go('example/' + e.id)}>
            <Github />
            <span>
              <strong>{e.title}</strong>
              <small>{sourceLabel(e)}</small>
            </span>
            <ArrowRight />
          </button>
        ))}
      </div>
      {confirmId && (
        <Dialog title="Delete this run?" onClose={() => setConfirmId('')}>
          <div className="dialog-body">
            <p>
              The saved evidence and draft for this investigation will be removed from this browser. Export a
              copy first if you need to keep it.
            </p>
          </div>
          <div className="dialog-actions">
            <button className="btn" onClick={() => setConfirmId('')}>
              Cancel
            </button>
            <button
              className="btn danger"
              onClick={() => {
                remove(confirmId)
                setConfirmId('')
              }}
            >
              Delete run
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}

export function SearchDialog({ studio, history, go, compose, close }: Navigation & { close: () => void }) {
  const [query, setQuery] = useState('')
  const [current, setCurrent] = useState(0)
  const results = [
    { name: 'New investigation', type: 'Action', open: () => compose({}) },
    ...(studio.repository
      ? [
          { name: 'Repository lab', type: 'Go to', open: () => go('repository') },
          { name: 'Repository evaluation', type: 'Benchmarks', open: () => go('benchmarks/repository') },
        ]
      : []),
    ...['investigations', 'replay', 'library', 'benchmarks'].map((s, i) => ({
      name: ['All investigations', 'Example replay', 'Test library', 'Benchmarks'][i],
      type: 'Go to',
      open: () => go(s),
    })),
    ...history.map((r) => ({
      name: runTitle(r),
      type: r.evidence.matrix.package,
      open: () => go('run/' + r.id),
    })),
    ...studio.examples.map((e) => ({
      name: e.title,
      type: sourceLabel(e),
      open: () => go('example/' + e.id),
    })),
    ...studio.catalog.map((p) => ({
      name: p.label,
      type: 'Test · ' + p.package,
      open: () => compose({ probe: p }),
    })),
  ].filter((o) => (o.name + ' ' + o.type).toLowerCase().includes(query.trim().toLowerCase()))
  const pick = (i: number) => {
    const hit = results[i]
    if (hit) {
      close()
      hit.open()
    }
  }
  return (
    <Dialog title="Search workspace" className="search-dialog" onClose={close}>
      <div className="dialog-body">
        <label className="search-field">
          <Search />
          <input
            data-initial
            value={query}
            role="combobox"
            aria-expanded="true"
            aria-controls="command-list"
            aria-activedescendant={results.length ? 'command-' + current : undefined}
            placeholder="Search reports, tests and pages"
            aria-label="Search all"
            onChange={(e) => {
              setQuery(e.target.value)
              setCurrent(0)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') pick(current)
              if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && results.length) {
                e.preventDefault()
                const i = (current + (e.key === 'ArrowDown' ? 1 : -1) + results.length) % results.length
                setCurrent(i)
                document.getElementById('command-' + i)?.scrollIntoView({ block: 'nearest' })
              }
            }}
          />
        </label>
        <div role="listbox" id="command-list" aria-label="Matches">
          {results.map((r, i) => (
            <button
              tabIndex={-1}
              key={i}
              id={'command-' + i}
              role="option"
              aria-selected={i === current}
              onMouseMove={() => setCurrent(i)}
              onClick={() => pick(i)}
            >
              <span>{r.name}</span>
              <small>{r.type}</small>
            </button>
          ))}
          {!results.length && <p className="empty">No results</p>}
        </div>
      </div>
    </Dialog>
  )
}

export function Preferences({
  studio,
  remember,
  mode,
  onRemember,
  onMode,
  close,
}: {
  studio: Studio
  remember: boolean
  mode: Mode
  onRemember: (b: boolean) => void
  onMode: (v: Mode) => void
  close: () => void
}) {
  const [confirm, setConfirm] = useState(false)
  return (
    <Dialog title="Workspace settings" onClose={close} className="settings">
      <div className="dialog-body stack">
        <h3>
          <Cpu />
          {studio.repository ? 'Release comparison planner' : 'Default planner'}
        </h3>
        {studio.repository && (
          <p className="muted">
            These settings apply to the five supported packages. In Repository lab, choose the planner beside
            Analyze report and use Activity to manage local jobs.
          </p>
        )}
        <div className="models">
          {studio.planner.modes.map((m) => (
            <button
              key={m.id}
              disabled={!m.available}
              aria-pressed={mode === m.id}
              onClick={() => onMode(m.id)}
            >
              {mode === m.id && <Check />}
              <strong>
                {m.label} {!m.available && <small>Unavailable</small>}
              </strong>
              <p>{m.description}</p>
              {!m.available && (
                <small>
                  {m.id === 'device'
                    ? 'Requires Apple Intelligence and the optional Swift helper.'
                    : 'See docs/planner.md for server configuration.'}
                </small>
              )}
            </button>
          ))}
        </div>
        <div className="muted">
          The classifier trains locally on {studio.planner.local.examples} authored examples. It can choose
          from {studio.catalog.length} reviewed tests. No remote model is required.
        </div>
        <hr />
        <div className="flex-between">
          <h3>
            {studio.repository ? 'Save release checks in this browser' : 'Save history in this browser'}
          </h3>
          <button
            className="switch"
            aria-label="Save history"
            role="switch"
            aria-checked={remember}
            onClick={() => (remember ? setConfirm(true) : onRemember(true))}
          >
            <span />
          </button>
        </div>
        {confirm ? (
          <div className="stack">
            <p>This removes the saved browser copy. Runs will stay in memory until you reload.</p>
            <div className="actions">
              <button className="btn" onClick={() => setConfirm(false)}>
                Cancel
              </button>
              <button
                className="btn danger"
                onClick={() => {
                  onRemember(false)
                  setConfirm(false)
                }}
              >
                Remove saved copy
              </button>
            </div>
          </div>
        ) : (
          <p className="muted">
            Up to 20 recent investigations, including your pasted text, results and draft replies, can be
            stored locally. Sidebar examples stay in memory. Running an example from New investigation creates
            a history entry. The server keeps no issue history.
          </p>
        )}
        <div className="footnote">
          Still Broken? v{studio.version} · Python {studio.python}
        </div>
      </div>
    </Dialog>
  )
}

export function Start({
  close,
  project,
  begin,
  replay,
  versions,
}: {
  close: () => void
  project: RepositoryConfig
  begin: () => void
  replay: () => void
  versions: () => void
}) {
  return (
    <Dialog title="What would you like to check?" kicker="New investigation" onClose={close}>
      <div className="dialog-body start-choices">
        <button onClick={begin} data-initial>
          <GitBranch />
          <span>
            <strong>Start a new repository report</strong>
            <small>
              Replace the current draft. Plan a test against {project.name}
              {project.example ? ' (sample)' : ''}, or open another checkout.
            </small>
          </span>
          <ChevronRight />
        </button>
        <button onClick={versions}>
          <Box />
          <span>
            <strong>Compare published releases</strong>
            <small>
              Match a report to a reviewed test and draft a reply for one of five supported Python packages.
            </small>
          </span>
          <ChevronRight />
        </button>
        <button onClick={replay}>
          <FlaskConical />
          <span>
            <strong>Replay an example</strong>
            <small>
              Extract a specific operation from a code snippet and compare outputs across the supported
              releases.
            </small>
          </span>
          <ChevronRight />
        </button>
      </div>
    </Dialog>
  )
}

export function Help({ close, repository = false }: { close: () => void; repository?: boolean }) {
  return (
    <Dialog title="How it works" className="help" onClose={close}>
      <div className="dialog-body stack prose">
        {repository && (
          <>
            <div>
              <h3>Check a Python repository</h3>
              <p>
                Try the sample, or choose Open project to point the server at a checkout on this device.
                Describe the failure or enter a Python call. The planner looks for definitions and nearby
                tests without importing your source.
              </p>
            </div>
            <div>
              <h3>Review the proposed test</h3>
              <p>
                Check the evidence, inputs and expected result. After approval the worker runs the same call
                twice per snapshot. If you gave an expectation, it also runs the generated unittest. A passing
                check covers only that input.
              </p>
            </div>
            <div>
              <h3>Keep the evidence</h3>
              <p>
                Use Activity to stop or reopen work. Jobs expire in memory. Save a receipt for later replay
                with the same snapshots. Receipts include your inputs and measured outputs.
              </p>
            </div>
            <hr />
            <h3>Compare published package releases</h3>
          </>
        )}
        {[
          [
            'Bring a report',
            'Paste details or import a public GitHub issue. You decide whether to add linked reports. This workspace never posts replies or changes a repository.',
          ],
          [
            'Check the AI’s proposal',
            'The planner matches the report to a reviewed test and extracts inputs. Look at its evidence, correct mistakes or ask a second planner to check it.',
          ],
          [
            'Try an example from the issue',
            'Example replay recognizes bounded Click, jsonpath-ng, pydash, Python-Markdown and python-dateutil inputs. Check the highlighted operation and confirm the values before measuring it. This route compares outputs without suggesting an upgrade.',
          ],
          [
            'Compare real outputs',
            'Each selected package release runs in a fresh Python process. Click a result to see the code and actual output. Nothing from the report is executed as code.',
          ],
          [
            'Decide what to do',
            'A passing test alone cannot prove a fix. The rules look for a prior failure and exclude withdrawn or incompatible releases. Review the suggested reply and copy it when ready.',
          ],
        ].map(([title, text], i) => (
          <div className="step" key={i}>
            <span>{i + 1}</span>
            <div>
              <h3>{title}</h3>
              <p>{text}</p>
            </div>
          </div>
        ))}
        <div className="flex-between">
          <div>
            <h3>Review a sample queue</h3>
            <p>Compare manual and assisted decisions on eight synthetic reports.</p>
          </div>
          <a className="btn" target="_blank" rel="noreferrer" href="/?pilot">
            Reviewer pilot <ArrowRight />
          </a>
        </div>
        <div className="help-shortcuts">
          <h3>
            <CircleHelp />
            Keyboard shortcuts
          </h3>
          <div>
            <kbd>N</kbd> New investigation
          </div>
          <div>
            <kbd>⌘ K</kbd> Search
          </div>
          <div>
            <kbd>Esc</kbd> Close
          </div>
        </div>
      </div>
    </Dialog>
  )
}

export function Sidebar({
  studio,
  history,
  go,
  compose,
  page,
  openSearch,
  settings,
  help,
  close,
  mode,
}: Navigation & {
  page: string
  openSearch: () => void
  settings: () => void
  help: () => void
  close: () => void
  mode: Mode
}) {
  const tabs = ['Investigations', 'Example replay', 'Test library', 'Benchmarks']
  return (
    <div className="sidebar-inner">
      <div className="brand-row">
        <button
          className="brand"
          onClick={() => go(studio.repository ? 'repository' : 'example/' + studio.examples[0].id)}
          aria-label="Still Broken home"
        >
          <img src="/favicon.svg" alt="" />
          Still Broken<span>?</span>
        </button>
        <button
          className="icon-btn search-toggle"
          aria-label="Search workspace"
          title="Search (⌘ K)"
          onClick={openSearch}
        >
          <Search />
        </button>
        <button className="icon-btn mobile-only" aria-label="Close navigation" onClick={close}>
          <ChevronRight />
        </button>
      </div>
      <button
        type="button"
        aria-label="New investigation"
        aria-keyshortcuts="n"
        className="btn primary new-case"
        onClick={() => compose({})}
      >
        <Plus />
        New investigation <kbd aria-hidden="true" data-key="N" />
      </button>
      <nav aria-label="Workspace" className="main-nav">
        {studio.repository && (
          <button
            className={cls('nav-row', page.split('/')[0] === 'repository' && 'active')}
            aria-current={page.split('/')[0] === 'repository' ? 'page' : undefined}
            onClick={() => go('repository')}
          >
            <GitBranch />
            Repository lab
          </button>
        )}
        {['investigations', 'replay', 'library', 'benchmarks'].map((s, i) => {
          const Icon = [FilesIcon, FlaskConical, Box, ChartIcon][i]
          return (
            <button
              key={s}
              className={cls('nav-row', page.split('/')[0] === s && 'active')}
              aria-current={page.split('/')[0] === s ? 'page' : undefined}
              onClick={() => go(studio.repository && s === 'benchmarks' ? 'benchmarks/repository' : s)}
            >
              <Icon />
              {tabs[i]}
              {i === 0 && history.length > 0 && <span className="nav-count">{history.length}</span>}
            </button>
          )
        })}
      </nav>
      <div className="side-scroll">
        <div className="sidebar-heading">{studio.repository ? 'Release examples' : 'Examples'}</div>
        {studio.examples.map((e) => (
          <button
            key={e.id}
            className={cls('side-item', page === 'example/' + e.id && 'active')}
            aria-current={page === 'example/' + e.id ? 'page' : undefined}
            onClick={() => go('example/' + e.id)}
          >
            <FileText />
            <span>
              <strong>{e.short}</strong>
              <small>
                {e.package} {'#' + e.number}
              </small>
            </span>
          </button>
        ))}
        {history.length > 0 && (
          <>
            <div className="sidebar-heading">Recent</div>
            {history.slice(0, 7).map((r) => (
              <button
                key={r.id}
                title={runTitle(r)}
                className={cls('side-item', page === 'run/' + r.id && 'active')}
                onClick={() => go('run/' + r.id)}
              >
                <DecisionIcon decision={r.evidence.decision} />
                <span>
                  <strong>{runTitle(r)}</strong>
                  <small>{r.evidence.matrix.package}</small>
                </span>
              </button>
            ))}
          </>
        )}
      </div>
      <div className="side-bottom">
        <button className="nav-row" onClick={help}>
          <CircleHelp />
          How it works
        </button>
        <button className="engine-btn" onClick={settings}>
          <span className="engine-logo">
            <Cpu />
          </span>
          <span>
            <strong>
              {studio.repository
                ? 'Workspace settings'
                : studio.planner.modes.find((o) => o.id === mode)?.label}
            </strong>
            <small>
              {studio.repository
                ? modelName(studio.repository.model) + ' · local'
                : mode === 'llm'
                  ? 'Configured provider'
                  : 'Runs locally'}
            </small>
          </span>
          <SettingsIcon />
        </button>
      </div>
    </div>
  )
}
