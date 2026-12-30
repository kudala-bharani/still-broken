import {
  Activity,
  Component,
  Fragment,
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { createRoot } from 'react-dom/client'
import {
  Braces,
  ChevronDown,
  ChevronRight,
  Download,
  FileCode2,
  FileText,
  Moon,
  PanelLeft,
  RotateCw,
  Search,
  Sun,
} from 'lucide-react'
import { api, download, getSelection, markdown, refreshed, runExample, scopedRun } from './api'
import { InvestigationView } from './Investigation'
import { Composer } from './Composer'
import { Help, Start, HistoryPage, Library, Preferences, SearchDialog, Sidebar } from './Pages'
import { cls, Dialog, errorMessage, Loading, readSetting, saveSetting } from './ui'
import type { ComposerSeed, EditRun, Investigation, Mode, Studio } from './types'
import './style.css'
import { ExampleReplay } from './ExampleReplay'
import type { ReplaySeed } from './examplesApi'

const Repository = lazy(() => import('./Repository'))
const Benchmarks = lazy(() => import('./Benchmarks'))
const Pilot = lazy(() => import('./Pilot'))

function Export({ run }: { run: Investigation }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (e: Event) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        ref.current?.querySelector('button')?.focus()
      }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  return (
    <div ref={ref} className="export">
      <button className="btn" aria-label="Export results" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Download />
        <span>Export</span>
        <ChevronDown />
      </button>
      {open && (
        <div className="popover" onClick={() => setOpen(false)}>
          <button
            onClick={() =>
              download('evidence.json', JSON.stringify(run.evidence, null, 2), 'application/json')
            }
          >
            <Braces />
            Replayable JSON
          </button>
          <button onClick={() => download('investigation.md', markdown(run), 'text/markdown')}>
            <FileText />
            Markdown report
          </button>
          <button
            onClick={() =>
              download('test_' + run.evidence.matrix.package.replaceAll('-', '_') + '.py', run.evidence.test)
            }
          >
            <FileCode2 />
            Python test
          </button>
        </div>
      )}
    </div>
  )
}

const locationKey = () => location.hash.replace(/^#\/?/, '')
const rememberKey = 'remember'
const historyKey = 'history'
const loadHistory = (): Investigation[] => {
  if (readSetting<boolean>(rememberKey, false) !== true) return []
  const rows = readSetting<Investigation[]>(historyKey, [])
  if (!Array.isArray(rows)) return []
  return rows
    .filter(
      (r) =>
        r?.evidence?.schema === 1 &&
        r?.id &&
        r.report &&
        r.evidence.matrix?.releases?.length &&
        r.evidence.decision,
    )
    .slice(0, 20)
}
type Panel = 'start' | 'search' | 'settings' | 'help' | 'mobile' | 'composer' | null

function Workspace({ studio: s }: { studio: Studio }) {
  const home = s.repository ? 'repository' : 'example/' + s.examples[0].id
  const [page, setPage] = useState(locationKey() || home)
  const [history, setHistory] = useState<Investigation[]>(loadHistory)
  const [remember, setRemember] = useState(readSetting<boolean>(rememberKey, false) === true)
  const storedMode = readSetting<Mode>('planner', s.planner.default)
  const [mode, setMode] = useState<Mode>(
    s.planner.modes.find((m) => m.id === storedMode && m.available)?.id ?? s.planner.default,
  )
  const [exampleCache, setExampleCache] = useState<Record<string, Investigation>>({})
  const [collapsed, setCollapsed] = useState(readSetting('collapsed', false))
  const [dark, setDark] = useState(readSetting('dark', false))
  const [panel, setPanel] = useState<Panel>(null)
  const [repoGeneration, setRepoGeneration] = useState(0)
  const [seed, setSeed] = useState<ComposerSeed>({})
  const [replaySource, setReplaySource] = useState<{ seed: ReplaySeed; key: number }>()
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)
  const [notice, setNotice] = useState('')
  const [retry, setRetry] = useState(0)
  const [section, id] = page.split('/')
  const isExample = section === 'example',
    isRun = section === 'run' || isExample
  const original = isExample
    ? Object.hasOwn(exampleCache, id)
      ? exampleCache[id]
      : undefined
    : section === 'run'
      ? history.find((r) => r.id === id)
      : undefined
  const run = original && scopedRun(original)
  const crumb =
    {
      library: 'Test library',
      benchmarks: 'Benchmarks',
      investigations: 'Investigations',
      replay: 'Example replay',
      repository: 'Repository lab',
    }[section] ?? 'Investigations'
  const close = () => setPanel(null)
  function go(path: string) {
    close()
    location.hash = '/' + path
  }
  function showReplay(seed: ReplaySeed) {
    setReplaySource((previous) => ({ seed, key: (previous?.key ?? 0) + 1 }))
    go('replay')
  }
  function compose(next: ComposerSeed) {
    if (s.repository && !Object.keys(next).length) {
      setPanel('start')
      return
    }
    setSeed(next)
    setPanel('composer')
  }
  function toast(msg: string) {
    setNotice(msg)
  }
  function navigateSidebar() {
    if (matchMedia('(max-width: 880px)').matches) setPanel('mobile')
    else {
      setCollapsed(!collapsed)
      saveSetting('collapsed', !collapsed)
    }
  }
  // Write the specific change against the latest saved rows. An async action
  // must never restore a run deleted elsewhere or turn persistence back on.
  function commit(change: (rows: Investigation[]) => Investigation[]) {
    if (remember && readSetting<boolean>(rememberKey, false) === true) {
      const next = change(loadHistory())
      if (!saveSetting(historyKey, next)) {
        setRemember(false)
        toast('Storage is full. New edits stay in this tab until reload.')
      }
      setHistory(next)
    } else setHistory(change)
  }
  function optIn(enabled: boolean) {
    if (!enabled) {
      const disabled = saveSetting(rememberKey, false)
      const cleared = saveSetting(historyKey, [])
      if (!cleared || !disabled) toast('Could not clear browser storage. Clear site data in your browser.')
      setRemember(false)
      return
    }
    const merged = [
      ...history,
      ...loadHistory().filter((r) => !history.some((item) => item.id === r.id)),
    ].slice(0, 20)
    if (!saveSetting(historyKey, merged) || !saveSetting(rememberKey, true)) {
      saveSetting(historyKey, [])
      toast('Could not enable browser storage. Your session will stay in memory.')
      return
    }
    setHistory(merged)
    setRemember(true)
  }
  function open(run: Investigation) {
    commit((prev) => [run, ...prev.filter((r) => r.id !== run.id)].slice(0, 20))
    go('run/' + run.id)
  }
  function modify(change: (current: Investigation) => Investigation) {
    if (isExample) setExampleCache((prev) => ({ ...prev, [id]: change(prev[id]) }))
    else commit((prev) => prev.map((r) => (r.id === id ? change(r) : r)))
  }
  const update: EditRun = (patch) => modify((current) => ({ ...current, ...patch }))
  async function rerun() {
    if (!run || !original || running) return
    setRunning(true)
    try {
      const next = await api.run(getSelection(run))
      // Only persist the underlying measurement. A pending review is a
      // reversible presentation state. Imported restrictions stay on the file.
      const now = Date.now()
      const revised = scopedRun(refreshed(original, next, now)).evidence
      const same =
        revised.fingerprint === run.evidence.fingerprint &&
        JSON.stringify(run.evidence.decision) === JSON.stringify(revised.decision)
      modify((current) => refreshed(current, next, now))
      toast(same ? 'Rerun complete · same observations' : 'Rerun complete · results changed')
    } catch (e) {
      toast(errorMessage(e))
    } finally {
      setRunning(false)
    }
  }
  useEffect(() => {
    const route = () => {
      if (locationKey().split('/')[0] !== 'replay') setReplaySource(undefined)
      setPage(locationKey() || home)
      window.scrollTo(0, 0)
      close()
      setError('')
    }
    window.addEventListener('hashchange', route)
    return () => window.removeEventListener('hashchange', route)
  }, [home])
  useEffect(() => {
    // A browser may sync tab titles even when investigation history is off.
    document.title = (run ? 'Investigation' : crumb) + ' · Still Broken?'
  }, [run, crumb])
  useEffect(() => {
    if (!isExample || Object.hasOwn(exampleCache, id)) return
    let active = true
    setError('')
    runExample(id, s)
      .then((r) => {
        if (active) setExampleCache((prev) => ({ ...prev, [id]: r }))
      })
      .catch((e) => {
        if (active) setError(errorMessage(e))
      })
    return () => {
      active = false
    }
  }, [id, isExample, s, retry, exampleCache])
  useEffect(() => {
    if (!remember) return
    const sync = (ev: StorageEvent) => {
      if (ev.key !== null && !['stillbroken.v1.history', 'stillbroken.v1.remember'].includes(ev.key)) return
      if (readSetting<boolean>(rememberKey, false) !== true) {
        setRemember(false)
        return
      }
      setHistory(loadHistory())
    }
    window.addEventListener('storage', sync)
    return () => window.removeEventListener('storage', sync)
  }, [remember])
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    saveSetting('dark', dark)
  }, [dark])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 3400)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (panel || document.querySelector('dialog[open]')) return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPanel('search')
        return
      }
      if (
        e.defaultPrevented ||
        e.metaKey ||
        e.ctrlKey ||
        e.altKey ||
        (e.target as HTMLElement).closest('input,select,textarea,[contenteditable]')
      )
        return
      if (e.key.toLowerCase() === 'n') {
        e.preventDefault()
        compose({})
      }
      if (e.key === '/') {
        e.preventDefault()
        setPanel('search')
      }
    }
    document.addEventListener('keydown', handle)
    return () => document.removeEventListener('keydown', handle)
  }, [panel])
  const nav = { studio: s, history: history.map(scopedRun), go, compose }
  const sidebar = (
    <Sidebar
      {...nav}
      page={page}
      close={close}
      openSearch={() => setPanel('search')}
      settings={() => setPanel('settings')}
      help={() => setPanel('help')}
      mode={mode}
    />
  )
  return (
    <div className={cls('layout', collapsed && 'collapsed')}>
      <a
        href="#main"
        className="skip"
        onClick={(e) => {
          e.preventDefault()
          document.getElementById('main')?.focus()
        }}
      >
        Skip to content
      </a>
      <aside className="desktop-sidebar">{sidebar}</aside>
      <div className="shell">
        <header className="topbar">
          <div className="crumbs">
            <button
              className="icon-btn"
              aria-label="Toggle sidebar"
              title="Toggle sidebar"
              onClick={navigateSidebar}
            >
              <PanelLeft />
            </button>
            <span className="vline" />
            {isRun ? (
              <>
                <button onClick={() => go('investigations')}>Investigations</button>
                <ChevronRight />
                <strong>
                  {run?.report.number
                    ? `${run.evidence.matrix.package} #${run.report.number}`
                    : (run?.evidence.matrix.package ?? 'Report')}
                </strong>
              </>
            ) : (
              <strong>{crumb}</strong>
            )}
          </div>
          <div className="actions">
            <button className="icon-btn mobile-only" aria-label="Search" onClick={() => setPanel('search')}>
              <Search />
            </button>
            <button
              className="icon-btn theme-btn"
              title={dark ? 'Light mode' : 'Dark mode'}
              aria-label={dark ? 'Light mode' : 'Dark mode'}
              onClick={() => setDark(!dark)}
            >
              {dark ? <Sun /> : <Moon />}
            </button>
            {isRun && run && (
              <>
                <span className="vline" />
                <Export run={run} />
                <button className="btn strong" aria-label="Re-run checks" onClick={rerun} disabled={running}>
                  <RotateCw className={cls(running && 'spin')} />
                  <span>{running ? 'Running' : 'Re-run'}</span>
                </button>
              </>
            )}
          </div>
        </header>
        <main id="main" tabIndex={-1} className="content">
          {s.repository && (
            <Activity mode={section === 'repository' ? 'visible' : 'hidden'}>
              <Suspense fallback={<Loading>Opening the source index</Loading>}>
                <Repository
                  config={s.repository}
                  key={repoGeneration}
                  go={go}
                  page={repoGeneration ? 'new' : section === 'repository' ? id : undefined}
                />
              </Suspense>
            </Activity>
          )}
          <Fragment key={page}>
            {section === 'repository' && s.repository ? null : isRun && run ? (
              <InvestigationView key={run.id} run={run} studio={s} update={update} compose={compose} />
            ) : isExample && !error ? (
              <div className="empty">
                <Loading>Testing the example on pinned releases</Loading>
              </div>
            ) : section === 'replay' ? (
              <ExampleReplay
                project={s.project}
                key={replaySource?.key}
                seed={id ? undefined : replaySource?.seed}
                start={id}
              />
            ) : section === 'investigations' ? (
              <HistoryPage
                {...nav}
                remember={remember}
                remove={(id) => commit((prev) => prev.filter((r) => r.id !== id))}
              />
            ) : section === 'benchmarks' ? (
              <Suspense fallback={<Loading>Loading benchmarks</Loading>}>
                <Benchmarks repository={s.repository} compose={compose} section={id} go={go} />
              </Suspense>
            ) : section === 'library' ? (
              <Library studio={s} compose={compose} upstream={id === 'search'} go={go} />
            ) : (
              <div className="empty">
                <h2>{error || 'Investigation unavailable'}</h2>
                <p>Saved investigations belong to this browser.</p>
                {error && (
                  <button className="btn" onClick={() => setRetry((v) => v + 1)}>
                    Retry
                  </button>
                )}
                <button className="btn primary" onClick={() => go('investigations')}>
                  View investigations
                </button>
              </div>
            )}
          </Fragment>
        </main>
      </div>
      {panel === 'start' && s.repository && (
        <Start
          close={close}
          project={s.repository}
          begin={() => {
            setRepoGeneration((n) => n + 1)
            go('repository')
            window.scrollTo(0, 0)
          }}
          replay={() => go('replay')}
          versions={() => {
            setSeed({})
            setPanel('composer')
          }}
        />
      )}
      {panel === 'composer' && (
        <Composer seed={seed} studio={s} close={close} done={open} defaultMode={mode} replay={showReplay} />
      )}
      {panel === 'help' && <Help close={close} repository={Boolean(s.repository)} />}
      {panel === 'mobile' && (
        <Dialog title="Navigation" className="mobile-nav" onClose={close}>
          {sidebar}
        </Dialog>
      )}
      {panel === 'search' && <SearchDialog {...nav} close={close} />}
      {panel === 'settings' && (
        <Preferences
          studio={s}
          mode={mode}
          remember={remember}
          close={close}
          onRemember={optIn}
          onMode={(v) => {
            setMode(v)
            saveSetting('planner', v)
          }}
        />
      )}
      {notice && (
        <div role="status" className="toast">
          {notice}
        </div>
      )}
    </div>
  )
}

function App() {
  const [studio, setStudio] = useState<Studio>()
  const [failed, setFailed] = useState('')
  useEffect(() => {
    api
      .bootstrap()
      .then(setStudio)
      .catch((e) => setFailed(errorMessage(e)))
  }, [])
  if (studio && new URLSearchParams(location.search).has('pilot')) {
    return (
      <Suspense fallback={<Loading>Opening reviewer pilot</Loading>}>
        <Pilot studio={studio} />
      </Suspense>
    )
  }
  return studio ? (
    <Workspace studio={studio} />
  ) : (
    <div className="opening">
      <img src="/favicon.svg" alt="Still Broken?" />
      {failed ? (
        <>
          <p>{failed}</p>
          <button className="btn" onClick={() => location.reload()}>
            Retry
          </button>
        </>
      ) : (
        <Loading>Opening workspace</Loading>
      )}
    </div>
  )
}

class Recovery extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="opening">
        <h1>This view couldn’t load</h1>
        <p>Reopen the workbench or try another investigation.</p>
        <button
          className="btn"
          onClick={() => {
            location.hash = '/investigations'
            location.reload()
          }}
        >
          Back to investigations
        </button>
      </div>
    )
  }
}
createRoot(document.getElementById('root')!).render(
  <Recovery>
    <App />
  </Recovery>,
)
