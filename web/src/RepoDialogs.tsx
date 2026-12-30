import { useEffect, useState, useRef } from 'react'
import {
  Activity as Pulse,
  ChevronRight,
  CircleStop,
  Cpu,
  FileCode2,
  FolderGit2,
  Github,
  GitCommitHorizontal,
  ShieldCheck,
} from 'lucide-react'
import { api } from './api'
import { importedIssue, type EditorReport } from './repoOrigin'
import { cls, CopyButton, Dialog, errorMessage, Loading, ms, Notice } from './ui'
import {
  command,
  modelName,
  pending,
  pathArg,
  runnerName,
  runScript,
  type Activity,
  type AssistedEntry,
  type PredictionEntry,
  type OriginalCase,
  type RepositoryConfig,
  type Send,
  type Task,
} from './repoApi'

type Close = { close: () => void }
function Command({ text }: { text: string }) {
  return (
    <div className="repo-command">
      <code>{text}</code>
      <CopyButton label="Copy command" iconOnly text={text} />
    </div>
  )
}

const checkNames = {
  value: 'Full value',
  list: 'Complete list',
  exception: 'Exception',
  terminal: 'Method result',
  display: 'Displayed lines only',
  'non-null': 'Non-None only',
  property: 'One property',
}
function PredictionList({ send, open, busy }: { send: Send; open: (id: string) => void; busy: string }) {
  const [items, show] = useState<PredictionEntry[]>()
  const [error, fail] = useState('')
  const [query, search] = useState('')
  const [phase, select] = useState('all')
  useEffect(() => {
    const controller = new AbortController()
    send<PredictionEntry[]>('predictions', {}, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) show(data)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(errorMessage(e))
      })
    return () => controller.abort()
  }, [send])
  if (error) return <Notice error>{error}</Notice>
  if (!items) return <Loading>Checking saved tests</Loading>
  if (!items.length) return <Notice>No saved predictions are available in this copy.</Notice>
  const term = query.trim().toLowerCase()
  const visible = items.filter(
    (item) =>
      (phase === 'all' || phase === item.phase) &&
      [item.id, item.title, item.repo, '#' + item.number].join(' ').toLowerCase().includes(term),
  )
  return (
    <>
      <p>
        These tests failed on the original code and passed on the fix. Development reports informed the
        design. The secondary analysis used a reader frozen during collection. The unseen sample used new
        projects and a reader frozen before collection.
      </p>
      <div className="repo-find-prediction">
        <label>
          Find a test
          <input
            type="search"
            value={query}
            placeholder="Case, project or issue"
            onChange={(e) => search(e.target.value)}
          />
        </label>
        <label>
          Study phase
          <select value={phase} onChange={(e) => select(e.target.value)}>
            <option value="all">All phases</option>
            <option value="secondary">Secondary</option>
            <option value="unseen">Unseen</option>
            <option value="development">Development</option>
          </select>
        </label>
      </div>
      <small aria-live="polite">
        {visible.length} of {items.length} verified tests · {visible.filter((i) => i.available).length} with
        local source files
      </small>
      {!visible.length && (
        <button
          className="btn"
          onClick={() => {
            search('')
            select('all')
          }}
        >
          Clear filters
        </button>
      )}
      {visible.map((item) => (
        <section className="repo-case-item repo-prediction" key={item.id}>
          <div className="repo-row">
            <h3>{item.title}</h3>
            <small>
              {item.id} ·{' '}
              {item.phase === 'unseen' ? 'Unseen' : item.phase === 'secondary' ? 'Secondary' : 'Development'}
            </small>
          </div>
          <p>
            {item.repo} #{item.number}
          </p>
          <div className="repo-row">
            <small>{checkNames[item.scope]}</small>
            {item.available && (
              <button className="btn" disabled={!!busy} onClick={() => open(item.id)}>
                {busy === item.id ? 'Opening…' : 'Inspect ' + item.id}
                <ChevronRight />
              </button>
            )}
          </div>
          {!item.available && /^[G-O][0-9]{2}$/.test(item.id) && (
            <details>
              <summary>Get the pinned sources</summary>
              <p>
                Run this command from the project folder to download the missing public source files from
                GitHub and open the test for review. No repository code runs until approval.
              </p>
              <Command text={runScript + 'replay_prediction.py ' + item.id + ' --fetch --open'} />
            </details>
          )}
        </section>
      ))}
    </>
  )
}

const sampleNames: Record<string, string> = {
  G: 'Original 16',
  H: 'Linked fixes',
  I: 'Wider search',
  J: 'Replication',
  K: 'Issue search',
  L: 'Package filter',
  M: 'Broad search',
  N: 'Continuation',
}

function OriginalReports({ send, busy, open }: { send: Send; busy: string; open: (key: string) => void }) {
  const [items, show] = useState<OriginalCase[]>()
  const [sample, choose] = useState('G')
  const [query, search] = useState('')
  const [error, fail] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    send<OriginalCase[]>('reports', {}, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) show(data)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(errorMessage(e))
      })
    return () => controller.abort()
  }, [send])
  if (error) return <Notice error>{error}</Notice>
  if (!items) return <Loading>Checking local reports</Loading>
  if (!items.length) return <Notice>Original reports are unavailable in this copy.</Notice>
  const groups = [...new Set(items.map((item) => item.id.charAt(0)))]
  const term = query.trim().toLowerCase()
  const visible = items.filter(
    (item) =>
      (!sample || item.id.startsWith(sample)) &&
      [item.id, item.repo, '#' + item.number, item.title].join(' ').toLowerCase().includes(term),
  )
  return (
    <>
      <p>
        Start with an issue and two source revisions. Analyze the report to make a new prediction. No saved
        answer is loaded.
      </p>
      <div className="repo-find-prediction">
        <label>
          Find a report
          <input
            type="search"
            value={query}
            placeholder="Case, project or issue"
            onChange={(e) => {
              const value = e.target.value
              search(value)
              const id = value.trim().toUpperCase()
              if (sample && items.some((item) => item.id === id)) choose(id.charAt(0))
            }}
          />
        </label>
        <label>
          Report sample
          <select
            value={sample}
            onChange={(e) => {
              choose(e.target.value)
              search('')
            }}
          >
            <option value="">All reports</option>
            {groups.map((group) => (
              <option value={group} key={group}>
                {group} · {sampleNames[group]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="repo-row">
        <small role="status">
          {visible.length} {visible.length === 1 ? 'report' : 'reports'} ·{' '}
          {visible.filter((item) => item.available).length} ready locally
        </small>
        {!visible.length && (
          <button className="link-btn" onClick={() => choose('')} disabled={!sample}>
            Search all samples
          </button>
        )}
      </div>
      {sample === 'M' && (
        <p>
          The first broad search stopped when GitHub could not return commit details. Its one eligible report
          is kept separate.
        </p>
      )}
      {visible.map((item) => (
        <section key={item.id} className="repo-case-item repo-first-report">
          <h3>{item.title}</h3>
          <div className="repo-row">
            <small>
              {item.id} ·{' '}
              {item.id[0] === 'G' ? item.repo + ' #' + item.number : sampleNames[item.id.charAt(0)]}
            </small>
            {item.available && (
              <button className="btn" disabled={!!busy} onClick={() => open(item.id)}>
                {busy === item.id ? 'Opening…' : 'Start ' + item.id}
                <ChevronRight />
              </button>
            )}
          </div>
          {item.limited && (
            <p>The source exceeded the study limit. No snapshot pair is available for this report.</p>
          )}
          {!item.limited && !item.available && /^[G-O](?:0[1-9]|[12][0-9]|3[0-2])$/.test(item.id) && (
            <details>
              <summary>Get the report and both revisions</summary>
              <p>
                Run this command in the project folder. It downloads missing public files from GitHub and
                checks that the issue text still matches the study.
              </p>
              <Command text={runScript + 'start_report.py ' + item.id + ' --fetch --open'} />
            </details>
          )}
        </section>
      ))}
    </>
  )
}

function AssistedList({ send, busy, open }: { send: Send; busy: string; open: (id: string) => void }) {
  const [items, show] = useState<AssistedEntry[]>()
  const [error, fail] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    send<AssistedEntry[]>('assisted', {}, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) show(data)
      })
      .catch((e) => {
        if (!controller.signal.aborted) fail(errorMessage(e))
      })
    return () => controller.abort()
  }, [send])
  if (error) return <Notice error>{error}</Notice>
  if (!items) return <Loading>Checking saved reproductions</Loading>
  if (!items.length) return <Notice>Assisted cases are unavailable in this copy.</Notice>
  return (
    <>
      <p>
        These tests needed a change to the setup, the assertion or the starting revision. The original
        benchmark keeps its first results. Assisted replays stay outside that score.
      </p>
      {items.map((item) => (
        <section key={item.id} className="repo-case-item repo-assisted">
          <div className="repo-row">
            <h3>{item.title}</h3>
            <small>{item.id} · Assisted</small>
          </div>
          <small>
            {item.repo} #{item.number}
          </small>
          <p>{item.summary}</p>
          <div className="repo-row">
            <small>
              {item.base.slice(0, 8)} → {item.merge.slice(0, 8)}
            </small>
            {item.available && (
              <button type="button" className="btn" disabled={!!busy} onClick={() => open(item.id)}>
                {busy === item.id ? 'Opening…' : 'Inspect ' + item.id}
                <ChevronRight />
              </button>
            )}
          </div>
          {!item.available && (
            <details>
              <summary>Read the saved test</summary>
              <p>This copy lacks the local sources. Preview the test and receipt from the project folder.</p>
              <Command text={runScript + 'replay_assisted.py ' + pathArg(item.id)} />
            </details>
          )}
        </section>
      ))}
    </>
  )
}

export function CasesDialog({
  config,
  send,
  close,
  open,
}: Close & { config: RepositoryConfig; send: Send; open: (next: RepositoryConfig) => void }) {
  const [busy, setBusy] = useState('')
  const [collection, browse] = useState(0)
  const predictions = collection === 1
  const assisted = collection === 2
  const reports = collection === 3
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])
  async function load(id: string) {
    const controller = new AbortController()
    request.current = controller
    setBusy(id)
    setError('')
    try {
      const prefix = /^[K-O]/.test(id) ? 'app-' : 'v8-'
      const scope = reports ? 'report-' + id : predictions ? prefix + id : assisted ? 'assisted-' + id : id
      const session = await send<RepositoryConfig>('open_case', { case: scope }, controller.signal)
      if (!controller.signal.aborted) {
        if (
          session.scope !== scope ||
          (reports
            ? session.starting_issue?.id !== id || !!session.replay
            : session.replay?.id !== id ||
              Boolean(session.replay.phase) !== predictions ||
              (session.replay.source === 'assisted') !== assisted)
        )
          throw new Error('Check the local replay catalog.')
        open(session)
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(errorMessage(e))
    } finally {
      if (!controller.signal.aborted) setBusy('')
    }
  }
  return (
    <Dialog
      title="Replay a GitHub issue"
      kicker="Saved investigations"
      className="repo-dialog"
      onClose={close}
    >
      <div className="dialog-body repo-stack">
        <p>
          {reports
            ? 'Open the original issue without the saved test or answer. '
            : 'Inspect the saved call and the exact source used in the original run. '}
          Opening a case reads local files. You decide whether to run the call.
        </p>
        <div className="repo-case-mode" role="group" aria-label="Report collection">
          {['Classic cases', 'Verified predictions', 'Assisted cases', 'Start from report'].map(
            (label, index) => (
              <button
                type="button"
                key={label}
                disabled={!!busy}
                aria-pressed={collection === index}
                onClick={() => {
                  setError('')
                  browse(index)
                }}
              >
                {label}
              </button>
            ),
          )}
        </div>
        {error && <Notice error>{error}</Notice>}
        {reports ? (
          <OriginalReports send={send} open={(id) => void load(id)} busy={busy} />
        ) : assisted ? (
          <AssistedList send={send} open={(id) => void load(id)} busy={busy} />
        ) : predictions ? (
          <PredictionList send={send} open={(id) => void load(id)} busy={busy} />
        ) : (
          config.cases?.map((item) => (
            <section className="repo-case-item" key={item.id}>
              <div className="repo-row">
                <h3>
                  <Github />
                  {item.repo} #{item.number}
                </h3>
                <small>{item.id}</small>
              </div>
              <p>{item.summary}</p>
              <div className="repo-row">
                <small>
                  {item.source === 'characterization'
                    ? 'Expectation from the later revision'
                    : item.paired
                      ? 'First proposal · fail → pass'
                      : 'First proposal · one snapshot'}
                </small>
                {item.available && (
                  <button disabled={!!busy} className="btn" onClick={() => void load(item.id)}>
                    {busy === item.id ? 'Opening…' : 'Inspect ' + item.id}
                    <ChevronRight />
                  </button>
                )}
              </div>
              {!item.available && /^[A-G][0-9]{2}$/.test(item.id) && (
                <>
                  <p className="repo-help">
                    Source files are missing. This command downloads the pinned public source and opens a
                    review.
                  </p>
                  <Command text={`sh './Replay GitHub Case.command' ${item.id} --fetch --open`} />
                </>
              )}
            </section>
          ))
        )}
        {busy && (
          <span role="status">
            Checking the {reports ? 'report and source' : 'source and receipt'} for {busy}…
          </span>
        )}
      </div>
    </Dialog>
  )
}

function tableWarning(paths: string[], git: boolean, extraSetup: boolean) {
  if (!paths.length) return
  if (git) return 'Choose one checkout or two local checkouts above to include a dictionary file.'
  if (extraSetup)
    return 'Use dictionary files on their own. Clear the wheel paths, version file and metadata options first.'
  if (paths.length > 3 || new Set(paths.map((p) => p.toLowerCase())).size !== paths.length)
    return 'Use up to three different dictionary files.'
  if (
    paths.some(
      (p) =>
        !p.endsWith('.py') ||
        p.length > 512 ||
        p
          .slice(0, -3)
          .split('/')
          .some((part) => !/^[a-zA-Z_][a-zA-Z0-9_]{0,127}$/.test(part) || part.startsWith('__')),
    )
  )
    return 'Use a relative path to a Python module, such as package/data.py.'
}

function modulePaths(text: string) {
  return text
    .split(/\r?\n/)
    .map((p) => p.trim())
    .filter(Boolean)
}

export function ProjectDialog({ close, config }: { config: RepositoryConfig } & Close) {
  const [source, setSource] = useState<'diff' | 'single' | 'pair'>('diff')
  const [versionFiles, setVersionFiles] = useState(false)
  const [packageName, setPackageName] = useState('')
  const selected = packageName.trim()
  const valid =
    !selected ||
    (/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(selected) && !selected.includes('__') && !selected.endsWith('_'))
  const [wheelPaths, setWheelPaths] = useState('')
  const [modulesOnly, setModulesOnly] = useState(false)
  const paths = modulePaths(wheelPaths)
  const [tablePaths, setTablePaths] = useState('')
  const [renderTables, setRenderTables] = useState(false)
  const tables = modulePaths(tablePaths)
  const invalidTables = tableWarning(tables, source === 'diff', !!(paths.length || versionFiles || selected))
  const [folder, setFolder] = useState('/path/to/project')
  const [other, setOther] = useState('/path/to/other-checkout')
  const text =
    command(folder.trim(), source === 'diff' ? 'HEAD' : '') +
    (source === 'pair' ? ' --against ' + pathArg(other.trim()) : '') +
    (versionFiles ? ' --version-files' : '') +
    (selected && valid ? ' --distribution-metadata ' + pathArg(selected) : '') +
    paths.map((p) => ' --dependency-wheel ' + pathArg(p)).join('') +
    (paths.length && modulesOnly ? ' --wheel-modules-only' : '') +
    tables.map((p) => ' --literal-table ' + pathArg(p)).join('') +
    (tables.length && renderTables ? ' --render-tables' : '')
  return (
    <Dialog title="Open a Python project" kicker="Local source" onClose={close} className="repo-dialog">
      <div className="dialog-body repo-stack">
        <p>
          On Mac, double-click <strong>Open Python Project.command</strong> in the Still Broken folder and
          choose a checkout. Or run the command below from the same folder.
        </p>
        <label className="repo-field">
          Compare
          <select value={source} onChange={(e) => setSource(e.target.value as typeof source)}>
            <option value="diff">Last Git commit → working tree</option>
            <option value="pair">Two local checkouts</option>
            <option value="single">One checkout only</option>
          </select>
        </label>
        <label className="repo-field">
          Project directory
          <input value={folder} placeholder="/path/to/project" onChange={(e) => setFolder(e.target.value)} />
        </label>
        {source === 'pair' && (
          <label className="repo-field">
            Second checkout
            <input value={other} onChange={(e) => setOther(e.target.value)} />
          </label>
        )}
        <details>
          <summary>Missing a generated version file?</summary>
          <p>
            Prefer the project’s own file. For an eligible version re-export, the worker can supply a
            temporary <code>0+unknown</code> value. Results are exploratory and carry a different snapshot
            identifier.
          </p>
          <label className="repo-check-support">
            <input
              type="checkbox"
              checked={versionFiles}
              onChange={(e) => setVersionFiles(e.target.checked)}
            />{' '}
            Include the exploratory flag in the command
          </label>
        </details>
        <details>
          <summary>Missing the installed package version?</summary>
          <p>
            If a package reads its own version from installed metadata at import time, supply its top-level
            Python name. For eligible packages, the worker creates a temporary
            <code> 0+unknown </code>version on both checkouts. Results are exploratory. Skip this option when
            testing version-dependent behavior.
          </p>
          <label className="repo-field">
            Package name for temporary metadata
            <input
              value={packageName}
              onChange={(event) => setPackageName(event.target.value)}
              placeholder="e.g. my_package"
              autoComplete="off"
              spellCheck={false}
              aria-invalid={!valid}
            />
          </label>
        </details>
        <details>
          <summary>Does the project need other packages?</summary>
          <p>
            Supply trusted local pure Python wheels for the isolated runs. Both revisions use exactly those
            files. The app records their hashes and labels the result exploratory. It never installs packages.
          </p>
          <label className="repo-field">
            Wheel paths, one per line
            <textarea
              className="repo-wheel-paths"
              value={wheelPaths}
              rows={3}
              placeholder="/path/to/library-1.0-py3-none-any.whl"
              onChange={(e) => setWheelPaths(e.target.value)}
            />
          </label>
          <label className="repo-check-support">
            <input
              type="checkbox"
              checked={paths.length > 0 && modulesOnly}
              disabled={!paths.length}
              onChange={(event) => setModulesOnly(event.target.checked)}
            />{' '}
            Allow wheels with supported launchers or credits
          </label>
          <p className="repo-help">
            Keep only the importable modules. Results may differ if the package needs omitted files.
          </p>
        </details>
        <details>
          <summary>Did the index skip a large dictionary?</summary>
          <p>
            Include up to three Python files containing only a dictionary assignment. Use paths relative to
            each checkout. This exploratory option requires local directories and cannot be combined with
            other setup options.
          </p>
          {config.support?.base.tables?.length ? (
            <button
              className="link-btn"
              onClick={() => {
                setTablePaths(config.support!.base.tables!.map((t) => t.path).join('\n'))
                setSource(config.target ? 'pair' : 'single')
                setRenderTables(false)
              }}
            >
              Use the current dictionary paths
            </button>
          ) : null}
          <label className="repo-field">
            Dictionary files, one per line
            <textarea
              className="repo-wheel-paths"
              value={tablePaths}
              rows={2}
              placeholder="package/data.py"
              spellCheck={false}
              aria-invalid={!!invalidTables}
              onChange={(event) => setTablePaths(event.target.value)}
            />
          </label>
          <label className="repo-check-support">
            <input
              type="checkbox"
              checked={tables.length > 0 && renderTables}
              disabled={!tables.length}
              onChange={(event) => setRenderTables(event.target.checked)}
            />{' '}
            Rebuild the dictionaries in smaller modules
          </label>
          <p className="repo-help">
            Try the original files first. If a worker runs out of memory, this changes the source it runs.
            Imports and code inspection can behave differently. Your checkout stays untouched.
          </p>
        </details>
        {invalidTables ? (
          <p role="alert">{invalidTables}</p>
        ) : valid ? (
          <Command text={text} />
        ) : (
          <p role="alert">
            Use a single Python package name, such as my_package, or clear the metadata field.
          </p>
        )}
        <p className="repo-help">
          Paths stay in this dialog. Run the command in Terminal to grant access. To refresh a changed
          checkout, restart the server. Use self-contained Python projects or supply their dependencies above.
        </p>
        <hr />
        <h3>
          <FolderGit2 />
          {config.name} {config.example ? '· sample project' : ''}
        </h3>
        {config.support?.base.tables?.length ? (
          <details>
            <summary>Exploratory dictionary files</summary>
            <p>
              {config.support.base.mode === 'rendered_tables'
                ? 'The worker rebuilds these dictionaries from smaller generated modules. The source bytes change, which can affect imports and inspection. The original files stay on disk.'
                : 'The worker reads the exact dictionary bytes from each frozen checkout. These files are too large for the normal source index.'}
            </p>
            {Object.entries(config.support).map(([side, item]) =>
              item?.tables?.map((table) => (
                <div key={side + table.path} className="repo-snapshot">
                  <strong>
                    {side === 'base' ? config.base_label : config.target_label} · {table.path}
                  </strong>
                  <span>{table.bytes.toLocaleString()} bytes</span>
                  <code>SHA-256 {table.sha256}</code>
                </div>
              )),
            )}
            {Object.entries(config.support).map(([side, item]) =>
              item?.derived?.length ? (
                <details key={side}>
                  <summary>
                    {side === 'base' ? config.base_label : config.target_label} · {item.derived.length}{' '}
                    generated files
                  </summary>
                  {item.derived.map((entry) => (
                    <div key={entry.path} className="repo-snapshot">
                      <strong>{entry.path}</strong>
                      <span>{entry.bytes.toLocaleString()} bytes</span>
                      <code>SHA-256 {entry.sha256}</code>
                    </div>
                  ))}
                </details>
              ) : null,
            )}
          </details>
        ) : null}
        {config.support?.base.distribution && (
          <div className="repo-snapshot">
            <strong>Temporary metadata · {config.support.base.distribution}</strong>
            <span>Exploratory version {config.support.base.version}</span>
            <code>SHA-256 {config.support.base.metadata_sha256}</code>
          </div>
        )}
        {config.support?.base.wheels?.length ? (
          <details>
            <summary>Dependency files in this run · {config.support.base.wheels.length}</summary>
            {config.support.base.wheels.map((wheel) => (
              <div key={wheel.filename} className="repo-snapshot">
                <strong>{wheel.filename}</strong>
                <span>
                  {wheel.files} Python files · {wheel.bytes.toLocaleString()} bytes
                </span>
                {wheel.modules_only && wheel.omissions && (
                  <span>
                    Modules only · {wheel.omitted} omitted
                    {wheel.omitted
                      ? ' (' +
                        Object.entries(wheel.omissions)
                          .filter(([, n]) => n)
                          .map(
                            ([key]) =>
                              ({
                                authors: 'credits',
                                entry_points: 'console entry',
                                package_main: 'package launcher',
                                script: 'command script',
                                documentation: 'documentation',
                                legacy_command: 'legacy command package',
                              })[key],
                          )
                          .join(', ') +
                        ')'
                      : ''}
                  </span>
                )}
                <code>SHA-256 {wheel.sha256}</code>
              </div>
            ))}
          </details>
        ) : null}
        {[config.base, config.target].map(
          (row, i) =>
            row && (
              <div className="repo-snapshot" key={i}>
                <strong>
                  <GitCommitHorizontal />
                  {i ? config.target_label : config.base_label}
                </strong>
                <span>
                  {row.files} files · {row.symbols} definitions · {row.tests} tests
                </span>
                <code title={row.digest}>{row.digest}</code>
                {Object.keys(row.skipped).length > 0 && (
                  <details>
                    <summary>Skipped while indexing</summary>
                    {Object.entries(row.skipped).map(([reason, count]) => (
                      <p key={reason}>
                        {reason.replaceAll('_', ' ')} · {count}
                      </p>
                    ))}
                  </details>
                )}
              </div>
            ),
        )}
        <p className="repo-tiny">
          <ShieldCheck />
          {runnerName(config.runner.backend)} · {config.runner.detail}
        </p>
        <p className="repo-tiny">
          <Cpu />
          {config.model
            ? modelName(config.model) + (config.revision ? ' · ' + config.revision.slice(0, 12) : '')
            : config.replay?.phase
              ? 'The local model is disabled for prediction replays. The saved test runs without it.'
              : 'No local model is active. You can still analyze literal examples and review calls.'}
        </p>
        {!config.model && (
          <details>
            <summary>Set up local generation</summary>
            <p className="repo-help">
              {config.replay?.phase
                ? 'To plan a new check with an installed model, open Launch Still Broken.command.'
                : 'If you started with --literal-only, restart without that option.'}
            </p>
            <p className="repo-help">
              To install the optional model on Apple silicon with Python 3.12, run this command from the Still
              Broken folder. It downloads the model and runtime. Then open Launch Still Broken.command.
            </p>
            <Command text={runScript + 'install_local_model.py --install'} />
          </details>
        )}
      </div>
    </Dialog>
  )
}

function elapsed(value: number) {
  return value < 1500
    ? 'just now'
    : value < 60000
      ? Math.floor(value / 1000) + 's ago'
      : Math.floor(value / 60000) + 'm ago'
}

export function ActivityDialog({
  send,
  busy,
  close,
  reopen,
  cleared,
}: { send: Send; busy: boolean; reopen: (t: Task) => void; cleared: () => void } & Close) {
  const [data, setData] = useState<Activity>()
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [updating, setUpdating] = useState(false)
  const opening = useRef<AbortController | null>(null)
  const locked = busy || updating
  useEffect(() => () => opening.current?.abort(), [busy])
  useEffect(() => {
    let live = true,
      timer: number | undefined
    const load = () =>
      send<Activity>('activity')
        .then((value) => {
          if (!live) return
          setData(value)
          timer = window.setTimeout(load, value.active ? 650 : 4000)
        })
        .catch((e) => {
          if (live) setError(errorMessage(e))
        })
    void load()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [send, refresh])
  async function act(op: 'job' | 'clear' | 'cancel', id?: string) {
    if (op !== 'cancel' && locked) return
    if (op !== 'cancel') setUpdating(true)
    const controller = op === 'job' ? new AbortController() : undefined
    try {
      setError('')
      if (controller) {
        opening.current = controller
        const job = await send<Task>('job', { id }, controller.signal)
        if (!controller.signal.aborted && job.id === id) reopen(job)
        return
      }
      await send(op, { id })
      if (op === 'clear') cleared()
      setRefresh((v) => v + 1)
    } catch (e) {
      if (!controller?.signal.aborted) setError(errorMessage(e))
    } finally {
      if (controller) opening.current = null
      if (op !== 'cancel') setUpdating(false)
    }
  }
  function dismiss() {
    opening.current?.abort()
    close()
  }
  const stats = data?.totals
  return (
    <Dialog title="Worker activity" kicker="This local session" onClose={dismiss} className="repo-dialog">
      <div className="dialog-body repo-stack">
        {error && <Notice error>{error}</Notice>}
        {data && stats ? (
          <>
            <div className="repo-metrics">
              <div>
                <strong>
                  {data.active}
                  <small> / {data.capacity}</small>
                </strong>
                <span>Active + queued</span>
              </div>
              <div>
                <strong>{stats.calls}</strong>
                <span>Model calls</span>
              </div>
              <div>
                <strong>{(stats.input_tokens + stats.output_tokens).toLocaleString()}</strong>
                <span>Tokens</span>
              </div>
              <div>
                <strong>$0</strong>
                <span>API fees</span>
              </div>
            </div>
            <p className="repo-help">
              Totals cover this local session. Recent work and clearing apply only to the active project.
              {busy && ' Wait for the current job to finish before opening or clearing results.'}
            </p>
            <div className="repo-queue">
              <div className="repo-row">
                <h3>
                  <Pulse />
                  Recent work
                </h3>
                <button
                  className="link-btn"
                  onClick={() => act('clear')}
                  disabled={locked || !data.recent.some((job) => !pending(job))}
                >
                  Clear finished jobs
                </button>
              </div>
              {data.recent.length === 0 && (
                <p className="repo-help">Analyze an issue or run a check to see it here.</p>
              )}
              {data.recent.map((job) => (
                <div key={job.id} className="repo-queue-row">
                  {job.kind === 'check' ? <FileCode2 /> : <Cpu />}
                  <div>
                    <strong>{job.kind === 'check' ? 'Isolated check' : 'Report analysis'}</strong>
                    <small>
                      {elapsed(job.age_ms)} · {ms(job.run_ms)}
                    </small>
                  </div>
                  <span className={cls(job.state === 'done' && 'pass', job.state === 'failed' && 'fail')}>
                    {job.label}
                  </span>
                  {pending(job) ? (
                    <button
                      aria-label={`Stop ${job.kind} job`}
                      className="icon-btn"
                      onClick={() => act('cancel', job.id)}
                      disabled={job.state === 'stopping'}
                    >
                      <CircleStop />
                    </button>
                  ) : job.state === 'done' ? (
                    <button className="link-btn" disabled={locked} onClick={() => act('job', job.id)}>
                      Open <ChevronRight />
                    </button>
                  ) : (
                    <span />
                  )}
                </div>
              ))}
            </div>
            <details className="repo-disclosure">
              <summary>Timing and reliability</summary>
              <dl className="repo-pairs">
                <dt>Workers · queued</dt>
                <dd>
                  {data.workers} · {data.queued}
                </dd>
                <dt>Completed · failed · cancelled</dt>
                <dd>
                  {stats.done} · {stats.failed} · {stats.cancelled}
                </dd>
                <dt>Median · p95, last {data.latency_ms.n} completed</dt>
                <dd>
                  {data.latency_ms.p50 === null ? '—' : ms(data.latency_ms.p50)} ·{' '}
                  {data.latency_ms.p95 === null ? '—' : ms(data.latency_ms.p95)}
                </dd>
                <dt>Input · output tokens</dt>
                <dd>
                  {stats.input_tokens} · {stats.output_tokens}
                </dd>
                <dt>Model time · errors</dt>
                <dd>
                  {ms(stats.model_ms)} · {stats.errors}
                </dd>
                <dt>Invalid tool requests · expectations dropped</dt>
                <dd>
                  {stats.rejections} · {stats.dropped_expectations}
                </dd>
                <dt>No proposal · analyses</dt>
                <dd>
                  {stats.abstentions} / {stats.investigate}
                </dd>
                <dt>Isolated runs · verified test files</dt>
                <dd>
                  {stats.probes} · {stats.verified}
                </dd>
                <dt>Inconclusive checks · checks</dt>
                <dd>
                  {stats.inconclusive} / {stats.check}
                </dd>
                <dt>Duplicate requests · over capacity</dt>
                <dd>
                  {stats.deduplicated} · {stats.over_capacity}
                </dd>
              </dl>
            </details>
            <p className="repo-help">
              Finished jobs stay in memory for up to {data.ttl / 60} minutes. Numerical counters reset on
              restart. Model and probe totals cover completed jobs. Local compute and electricity are excluded
              from API fees.
            </p>
          </>
        ) : (
          !error && <Loading>Reading activity</Loading>
        )}
      </div>
    </Dialog>
  )
}

export function ImportDialog({
  close,
  load,
  project,
  sample,
}: { load: (report: EditorReport) => void; project: string; sample: boolean } & Close) {
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [closed] = useState(() => ({ value: false }))
  useEffect(
    () => () => {
      closed.value = true
    },
    [closed],
  )
  async function submit() {
    setBusy(true)
    setError('')
    try {
      const report = await api.issue(value.trim())
      if (!closed.value)
        load({ title: report.title, body: report.body, issueUrl: importedIssue(report, value.trim()) })
    } catch (e) {
      if (!closed.value) setError(errorMessage(e))
    } finally {
      if (!closed.value) setBusy(false)
    }
  }
  return (
    <Dialog title="Import a public issue" onClose={close} className="repo-dialog">
      <form
        className="dialog-body repo-stack"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <label className="repo-field">
          GitHub issue URL
          <input
            data-initial
            type="url"
            maxLength={1000}
            value={value}
            placeholder="https://github.com/owner/repo/issues/123"
            onChange={(e) => setValue(e.target.value)}
            required
          />
        </label>
        <p className="repo-help">
          Imports the issue text only. Your active {sample ? 'sample project' : 'project'} is <b>{project}</b>
          . To test another project’s code, open its checkout first.
        </p>
        <p className="repo-help">
          Import sends the repository name and issue number to GitHub for a read-only lookup. Your checkout
          stays on this device. To stay offline, paste the report directly.
        </p>
        {error && <Notice error>{error}</Notice>}
        <div className="repo-end">
          <button type="button" className="btn" onClick={close}>
            Cancel
          </button>
          <button className="btn primary" disabled={busy || !value.trim()}>
            <Github />
            {busy ? 'Fetching…' : 'Import issue'}
          </button>
        </div>
      </form>
    </Dialog>
  )
}
