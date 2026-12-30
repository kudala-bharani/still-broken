import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Braces,
  Check,
  ChevronDown,
  ChevronRight,
  CornerDownLeft,
  FileText,
  FlaskConical,
  FileUp,
  Github,
  Link2,
  Play,
  Settings2,
  Sparkles,
} from 'lucide-react'
import { FitReview } from './FitReview'
import { exampleApi, type Draft, type ReplaySeed, type SavedExample } from './examplesApi'
import { RelatedTests } from './RelatedTests'
import { api, chooseTest, pythonHints, releaseDefaults, replayPreview, runId, selectionFor } from './api'
import { ReviewBox } from './Investigation'
import { scopeFor, scopeQuestion } from './review'
import { cls, CopyButton, Dialog, errorMessage, External, Loading, ms, Notice, pretty } from './ui'
import type {
  ComposerSeed,
  Example,
  Investigation,
  Mode,
  PackageName,
  Params,
  Plan,
  Preview,
  Probe,
  Report,
  Review,
  Selection,
  Studio,
} from './types'

interface Props {
  studio: Studio
  seed: ComposerSeed
  done: (run: Investigation) => void
  close: () => void
  defaultMode: Mode
  replay: (seed: ReplaySeed) => void
}

type Entry = 'text' | 'github' | 'replay'
export function OptionInputs({
  probe,
  params,
  change,
  plan,
}: {
  probe: Probe
  params: Params
  change: (params: Params) => void
  plan?: Plan
}) {
  return (
    <div className="option-inputs">
      {Object.entries(probe.parameters.properties).map(([key, spec]) => {
        const update = (value: Params[string]) => change({ ...params, [key]: value })
        const source =
          plan?.probe_id === probe.id && plan?.params[key] === params[key]
            ? plan.parameter_sources[key]
            : undefined
        return (
          <label key={key}>
            <span>
              {pretty(key)}
              {source && (
                <span className="evidence-mark" title={'Input source: ' + source}>
                  <Sparkles />
                  Extracted
                </span>
              )}
              {!source && plan?.probe_id === probe.id && (
                <small>{plan.params[key] === params[key] ? 'Default' : 'Edited'}</small>
              )}
            </span>
            {spec.enum ? (
              <select value={String(params[key])} onChange={(e) => update(e.target.value)}>
                {spec.enum.map((s) => (
                  <option key={s} value={s}>
                    {pretty(s)}
                  </option>
                ))}
              </select>
            ) : spec.type === 'boolean' ? (
              <select value={String(params[key])} onChange={(e) => update(e.target.value === 'true')}>
                <option value="true">True</option>
                <option value="false">False</option>
              </select>
            ) : spec.type === 'integer' ? (
              <input
                type="number"
                step="1"
                min={spec.minimum}
                max={spec.maximum}
                value={params[key] as number}
                onChange={(e) => update(e.target.value === '' ? '' : e.target.valueAsNumber)}
              />
            ) : (
              <input
                value={String(params[key])}
                maxLength={spec.maxLength}
                pattern={spec.pattern?.replaceAll('-]', '\\-]')}
                onChange={(e) => update(e.target.value)}
              />
            )}
            <small>{spec.description}</small>
          </label>
        )
      })}
    </div>
  )
}

function Settings({
  studio,
  probe,
  plan,
  value,
  change,
}: {
  studio: Studio
  probe: Probe
  plan?: Plan
  value: Selection
  change: (s: Selection, customized?: boolean) => void
}) {
  const versions = studio.packages[probe.package]
  const [open, setOpen] = useState(!value.target_python)
  function toggle(v: string) {
    const next = new Set(value.versions)
    if (next.has(v)) next.delete(v)
    else next.add(v)
    change({ ...value, versions: versions.map((r) => r.version).filter((i) => next.has(i)) }, true)
  }
  return (
    <>
      <section>
        <h3>Test inputs</h3>
        <OptionInputs
          probe={probe}
          plan={plan}
          params={value.params}
          change={(params) => change({ ...value, params })}
        />
        {plan?.probe_id === probe.id &&
          (Object.keys(plan.parameter_sources).length > 0 || plan.reported_version_source) && (
            <details className="source-list">
              <summary>
                Where did these inputs come from?
                <ChevronDown />
              </summary>
              {Object.entries({
                ...plan.parameter_sources,
                ...(plan.reported_version_source ? { reported_release: plan.reported_version_source } : {}),
              }).map(([key, quote]) => (
                <div key={key}>
                  <span>
                    {pretty(key)} ·{' '}
                    <code>
                      {String(key === 'reported_release' ? plan.reported_version : plan.params[key])}
                    </code>
                  </span>
                  <blockquote>{quote}</blockquote>
                </div>
              ))}
              <small>
                These excerpts explain the original proposal. Check any edited values before running.
              </small>
            </details>
          )}
      </section>
      <section>
        <div className="flex-between">
          <h3>Releases to compare</h3>
          <button
            className="link-btn"
            onClick={() =>
              change(
                {
                  ...value,
                  versions:
                    value.versions.length === versions.length
                      ? releaseDefaults(probe, studio, value.reported)
                      : versions.map((v) => v.version),
                },
                value.versions.length !== versions.length,
              )
            }
          >
            {value.versions.length === versions.length ? 'Use defaults' : 'Select all'}
          </button>
        </div>
        <div className="version-select">
          {versions.map((v) => (
            <button
              key={v.version}
              className={cls('version-choice', v.yanked && 'yanked')}
              title={v.yanked ? (v.yanked_reason ?? 'Excluded from recommendations') : v.version}
              onClick={() => toggle(v.version)}
              aria-pressed={value.versions.includes(v.version)}
            >
              {value.versions.includes(v.version) && <Check />}
              {v.version}
              {v.yanked && <em>Yanked</em>}
            </button>
          ))}
        </div>
        {value.versions.length === 0 && <Notice error>Select at least one release.</Notice>}
        {value.reported && !value.versions.includes(value.reported) && (
          <Notice>
            The reported release {value.reported} is outside this run. An upgrade recommendation will be
            withheld.
          </Notice>
        )}
      </section>
      <section>
        <button className="disclosure" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Settings2 />
          Environment{' '}
          <span>
            {value.reported ? `Reported ${value.reported} · ` : ''}
            {value.target_python ? 'Python ' + value.target_python : 'Choose a Python target'}
          </span>
          <ChevronDown className={cls(open && 'flip')} />
        </button>
        {open && (
          <>
            <div className="field-pair">
              <label>
                Reported release
                <input
                  value={value.reported ?? ''}
                  placeholder="Unknown"
                  maxLength={14}
                  onChange={(e) => change({ ...value, reported: e.target.value || null })}
                />
              </label>
              <label>
                Python target
                <select
                  value={value.target_python}
                  onChange={(e) => change({ ...value, target_python: e.target.value })}
                >
                  {!value.target_python && (
                    <option value="" disabled>
                      Select a target…
                    </option>
                  )}
                  {studio.targets.map((t) => (
                    <option key={t} value={t}>
                      Python {t}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <small>
              Tests run on Python {studio.python}. The target filters upgrade suggestions by the minimum
              version listed on PyPI.
            </small>
          </>
        )}
      </section>
    </>
  )
}

function LinkedReports({
  report,
  change,
  readLink,
  disabled,
  saved,
}: {
  report: Report
  saved: Report[]
  change: (r: Report) => void
  readLink: (url: string) => void
  disabled: boolean
}) {
  if (!report.links?.length && !report.linked?.length) return null
  const picked = report.linked ?? []
  const options = report.links?.length
    ? report.links
    : picked.map((l) => ({ url: l.url!, number: l.number! }))
  return (
    <div className="context-links">
      <h3 className="composer-heading">
        <Link2 />
        Linked context
      </h3>
      {options.map((link) => {
        const active = picked.find((p) => p.url === link.url)
        return (
          <div key={link.url}>
            <External href={link.url}>{'#' + link.number}</External>
            <span>{active?.title ?? saved.find((r) => r.url === link.url)?.title ?? 'Same repository'}</span>
            <button
              className="link-btn"
              disabled={disabled || (!active && picked.length >= 2)}
              onClick={() => {
                if (active) change({ ...report, linked: picked.filter((p) => p.url !== link.url) })
                else readLink(link.url)
              }}
            >
              {active ? 'Remove' : 'Include'}
            </button>
          </div>
        )
      })}
    </div>
  )
}

export function primaryExample(item: Example): Report {
  // Start with the main issue and keep its saved context available offline.
  return {
    ...item,
    origin: 'example',
    linked: [],
    links: (item.linked ?? []).map((r) => ({ number: r.number!, url: r.url! })),
  }
}

// The GitHub intake has already stripped both fields using Python's
// normalization. Include only these fields in the frozen source comparison.
function StudySource({ expected, report }: { expected: string; report: Report }) {
  const [comparison, setComparison] = useState<'same' | 'changed' | 'unknown'>()
  useEffect(() => {
    let cancelled = false
    const source = [report.title, report.body].filter(Boolean).join('\n\n')
    async function compare() {
      try {
        const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(source))
        const hex = Array.from(new Uint8Array(bytes), (n) => n.toString(16).padStart(2, '0')).join('')
        if (!cancelled) setComparison(hex === expected ? 'same' : 'changed')
      } catch {
        if (!cancelled) setComparison('unknown')
      }
    }
    setComparison(undefined)
    if (!report.edited) void compare()
    return () => {
      cancelled = true
    }
  }, [expected, report.title, report.body, report.edited])
  return (
    <small className="study-source" role="status">
      {report.edited
        ? 'Edited report. The study grades apply to the original text.'
        : comparison === 'same'
          ? 'The title and body match the study snapshot.'
          : comparison === 'changed'
            ? 'The issue has changed since the study. Check the new inputs before comparing results.'
            : comparison === 'unknown'
              ? 'Could not verify this text against the study snapshot.'
              : 'Checking the study snapshot…'}
      {!!report.linked?.length && ' The study excluded linked issues.'}
    </small>
  )
}

export function Composer({ studio, seed, done, close, defaultMode, replay }: Props) {
  const [entry, setEntry] = useState<Entry>(seed.githubUrl ? 'github' : 'text')
  const [step, setStep] = useState<'input' | 'plan'>(seed.selection || seed.probe ? 'plan' : 'input')
  const [url, setUrl] = useState(seed.githubUrl ?? '')
  const [file, setFile] = useState<ReturnType<typeof replayPreview>>()
  const [savedExample, setSavedExample] = useState<SavedExample>()
  const [draft, setDraft] = useState<Draft>()
  const sample = draft?.candidates[0]
  const [savedLinks, setSavedLinks] = useState<Report[]>(
    seed.startExample?.linked ?? seed.report?.linked ?? [],
  )
  const [report, setReport] = useState<Report>(
    seed.startExample ? primaryExample(seed.startExample) : (seed.report ?? { title: '', body: '' }),
  )
  const [example, setExample] = useState(seed.startExample?.id ?? seed.example)
  const [mode, setMode] = useState<Mode>(
    studio.planner.modes.find((m) => m.id === (seed.initialMode ?? seed.plan?.mode) && m.available)?.id ??
      defaultMode,
  )
  const [consent, setConsent] = useState(false)
  const [plan, setPlan] = useState<Plan | undefined>(seed.plan)
  const [selection, setSelection] = useState<Selection | undefined>(
    seed.selection ?? (seed.probe ? chooseTest(seed.probe, studio, seed.plan, seed.report) : undefined),
  )
  const [resetVersion, setResetVersion] = useState<string>()
  const customized = useRef<boolean | undefined>(seed.selection ? undefined : false)
  const [prompt, setPrompt] = useState('')
  const reportArea = useRef<HTMLTextAreaElement>(null)
  const targets = pythonHints(report)
  const [preview, setPreview] = useState<Preview[]>([])
  // A scope review describes the operation and inputs. It still applies after
  // reopening the plan or adjusting only the releases or Python target.
  const [inspection, setInspection] = useState<{ selection: Selection; review: Review } | undefined>(
    seed.selection && seed.review ? { selection: seed.selection, review: seed.review } : undefined,
  )
  const review =
    inspection &&
    selection &&
    inspection.selection.probe_id === selection.probe_id &&
    Object.entries(inspection.selection.params).every(([key, value]) => selection.params[key] === value)
      ? inspection.review
      : undefined
  const [previewError, setPreviewError] = useState<string>()
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState('')
  const [checking, setChecking] = useState(false)
  const [tested, setTested] = useState(false)
  const [showReport, setShowReport] = useState(false)
  const section = useRef<HTMLDivElement>(null)
  const mounted = useRef(true)
  const probe = studio.catalog.find((p) => p.id === selection?.probe_id)
  const model = studio.planner.modes.find((m) => m.id === mode)!
  const second =
    mode === 'local' || mode === 'guard' || mode === 'claim'
      ? studio.planner.modes.find((i) => i.id === 'device')?.available
        ? 'Apple Foundation Models'
        : 'the keyword baseline'
      : 'the local classifier'
  const disabled = !!busy || checking
  const isInput = step === 'input',
    loadingUrl = entry === 'github' && !report.url
  const canAnalyze =
    entry === 'replay'
      ? !!(file || savedExample)
      : loadingUrl
        ? !!url.trim()
        : (report.title + report.body).trim().length >= 4 && (mode !== 'llm' || consent)
  const canRun = !!selection?.target_python && selection.versions.length > 0 && tested && !previewError
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  useEffect(() => {
    section.current?.scrollTo(0, 0)
  }, [step])
  useEffect(() => {
    setDraft(undefined)
    if (!plan || step !== 'plan' || (!report.body && !report.title)) return
    const controller = new AbortController()
    exampleApi
      .plan(report, controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setDraft(next)
      })
      .catch(() => {
        /* A failed optional preview must leave the original test picker usable. */
      })
    return () => controller.abort()
  }, [step, report, plan])
  useEffect(() => {
    setPreviewError(undefined)
    setTested(false)
    setPreview([])
    if (!selection || step !== 'plan') return
    const controller = new AbortController()
    const timeout = setTimeout(() => {
      api
        .preview(selection.probe_id, selection.params, controller.signal)
        .then((out) => {
          if (!controller.signal.aborted) {
            setPreview(out.checks)
            setTested(true)
          }
        })
        .catch((err) => {
          if (!controller.signal.aborted) setPreviewError(errorMessage(err))
        })
    }, 130)
    return () => {
      clearTimeout(timeout)
      controller.abort()
    }
  }, [selection?.params, selection?.probe_id, step])
  function revise(question: string) {
    setConsent(false)
    setPrompt(question)
    setStep('input')
    setError(undefined)
    requestAnimationFrame(() => reportArea.current?.focus({ preventScroll: true }))
  }
  function adopt(value: Plan) {
    if (value.status !== 'ready') return
    const next = selectionFor(value, studio, report)
    if (selection) {
      next.target_python = selection.target_python
      if (probe?.package === value.package && customized.current) next.versions = selection.versions
      else customized.current = false
    }
    setPlan(value)
    setMode(value.mode)
    setInspection(undefined)
    setResetVersion(undefined)
    setConsent(false)
    change(next)
    section.current?.scrollTo(0, 0)
  }
  function change(value: Selection, custom?: boolean) {
    if (custom !== undefined) customized.current = custom
    setSelection(value)
    setError(undefined)
  }
  function choose(id: string) {
    const p = studio.catalog.find((p) => p.id === id)
    if (!p) return
    const next = chooseTest(p, studio, plan, report, selection, customized.current)
    if (probe?.package !== p.package) customized.current = false
    const original = probe?.package ?? plan?.package ?? report.package
    const prior = selection ? selection.reported : plan?.reported_version
    setResetVersion(prior && original !== p.package ? prior : undefined)
    change(next)
  }
  async function work(label: string, fn: () => Promise<void>) {
    setBusy(label)
    setError(undefined)
    try {
      await fn()
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setBusy('')
    }
  }
  function readExport(item?: File) {
    setError(undefined)
    setFile(undefined)
    setSavedExample(undefined)
    if (!item) return
    if (item.size > 256 * 1024) return setError('Choose a JSON evidence export smaller than 256 KB.')
    work('Reading file', async () => {
      const raw = await item.text()
      if (raw.includes('still-broken/example-v1')) {
        setSavedExample(await exampleApi.inspect(raw))
      } else setFile(replayPreview(raw, studio))
    })
  }
  function analyze() {
    if (entry === 'replay') {
      if (savedExample) return replay({ saved: savedExample })
      if (!file) return
      return work('Replaying checks', async () => {
        const { matches, evidence } = await api.replay(file.raw)
        if (mounted.current)
          done({
            id: runId(),
            evidence,
            replay: { matches, original: file.fingerprint },
            report: {
              origin: 'replay',
              title: 'Replay · ' + evidence.matrix.label,
              body: '',
              package: evidence.matrix.package,
            },
          })
      })
    }
    if (loadingUrl) {
      return work('Reading issue', async () => {
        const item = await api.issue(url)
        setReport({ ...item, origin: seed.fromStudy && seed.githubUrl === url ? 'benchmark' : 'github' })
        setSavedLinks([])
        setExample(undefined)
      })
    }
    return work('Analyzing', async () => {
      setConsent(false)
      setResetVersion(undefined)
      setPrompt('')
      customized.current = false
      const result = await api.plan(report, mode, consent)
      setPlan(result)
      setInspection(undefined)
      setSelection(result.status === 'ready' ? selectionFor(result, studio, report) : undefined)
      setStep('plan')
    })
  }
  async function crossCheck() {
    if (!selection) return
    setChecking(true)
    setError(undefined)
    try {
      const review = await api.review(report, mode, selection.probe_id, selection.params)
      setInspection({ selection, review })
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setChecking(false)
    }
  }
  function submit() {
    if (!canRun || !selection || !probe) return
    work('Running checks', async () => {
      const evidence = await api.run(selection)
      if (mounted.current)
        done({ id: runId(), report, plan, review, evidence, example, resultsAt: Date.now() })
    })
  }
  function startExample(item: Example) {
    setPrompt('')
    setExample(item.id)
    setError(undefined)
    setConsent(false)
    const context = item.linked ?? []
    setSavedLinks(context)
    // A new investigation starts from the main report. Linked context is a
    // separate, explicit choice and stays available offline for this example.
    setReport(primaryExample(item))
  }
  const missingLink = report.links?.find((l) => !report.linked?.some((r) => r.url === l.url))
  function reset(source: Entry) {
    setPrompt('')
    setSavedLinks([])
    setEntry(source)
    setFile(undefined)
    setSavedExample(undefined)
    setReport({ title: '', body: '' })
    setExample(undefined)
    setUrl('')
    setError(undefined)
    setConsent(false)
  }
  return (
    <Dialog
      title={isInput ? 'New investigation' : seed.selection ? 'Edit test plan' : 'Review test plan'}
      onClose={close}
      className="wide composer"
      kicker={
        entry === 'replay'
          ? 'Reproduce a saved run'
          : seed.probe
            ? 'Manual test'
            : isInput
              ? 'Step 1 of 2 · Report'
              : 'Step 2 of 2 · Test plan'
      }
    >
      <div className="dialog-body stack" ref={section}>
        <fieldset disabled={disabled} className="stack">
          {isInput ? (
            <div
              className="stack"
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && canAnalyze) analyze()
              }}
            >
              <div className="segmented input-source">
                <button aria-pressed={entry === 'text'} onClick={() => entry !== 'text' && reset('text')}>
                  <FileText />
                  Report text
                </button>
                <button
                  aria-pressed={entry === 'github'}
                  onClick={() => entry !== 'github' && reset('github')}
                >
                  <Github />
                  GitHub issue
                </button>
                <button
                  aria-pressed={entry === 'replay'}
                  onClick={() => entry !== 'replay' && reset('replay')}
                >
                  <FileUp />
                  Replay
                </button>
              </div>
              {entry === 'replay' && (
                <>
                  <label>
                    Evidence file
                    <input
                      type="file"
                      accept=".json,application/json"
                      onChange={(e) => readExport(e.target.files?.[0])}
                    />
                    <small>Choose an investigation export or an example replay receipt.</small>
                  </label>
                  {savedExample && (
                    <div className="proposal">
                      <span className="eyebrow">
                        {savedExample.package} · {savedExample.versions.length} releases
                      </span>
                      <h3>Example receipt</h3>
                      <p>Review its inputs before running the comparison.</p>
                    </div>
                  )}
                  {file && (
                    <div className="proposal">
                      <span className="eyebrow">
                        {file.probe.package} · {file.count} release{file.count === 1 ? '' : 's'}
                      </span>
                      <h3>{file.label}</h3>
                      <p>
                        <code>{file.fingerprint}</code>
                      </p>
                    </div>
                  )}
                  <p className="muted">
                    The runner verifies the saved fingerprint and reruns the selected releases with local
                    tests. It ignores any code or draft reply in the file. A matching fingerprint shows
                    consistency, not who created the file.
                  </p>
                </>
              )}
              {entry === 'github' && (
                <label>
                  Public issue URL
                  <input
                    type="url"
                    autoFocus
                    value={url}
                    onChange={(e) => {
                      setPrompt('')
                      setUrl(e.target.value)
                      setConsent(false)
                      setReport({ title: '', body: '' })
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && loadingUrl && canAnalyze && !e.metaKey && !e.ctrlKey) analyze()
                    }}
                    placeholder="https://github.com/pallets/click/issues/2897"
                  />
                  <small>
                    Imports the public title and description only. Linked issues require your selection.
                  </small>
                </label>
              )}
              {!loadingUrl && entry !== 'replay' && (
                <>
                  {report.title && (
                    <div className="fetched-title">
                      <strong>{report.title}</strong>
                      {report.url && (
                        <External href={report.url}>{report.edited ? 'Original source' : 'Source'}</External>
                      )}
                      <button className="link-btn" onClick={() => reset(entry)}>
                        Clear
                      </button>
                    </div>
                  )}
                  {report.origin === 'benchmark' && seed.studyDigest && (
                    <StudySource expected={seed.studyDigest} report={report} />
                  )}
                  {prompt && (
                    <aside className="fit-box" role="status">
                      <h3>Detail to clarify</h3>
                      <p>{prompt}</p>
                    </aside>
                  )}
                  <label>
                    What went wrong?
                    <textarea
                      ref={reportArea}
                      data-initial
                      rows={6}
                      maxLength={32000}
                      placeholder={
                        'Paste a bug report or a small example. Include the version, what you expected and what happened.\n\nExample: In Click 8.2.0, --verbose stays False with type=click.BOOL and is_flag=True.'
                      }
                      value={report.body}
                      onChange={(e) => {
                        setReport({
                          ...report,
                          edited: !!report.origin || !!report.url || !!example,
                          origin: example ? 'example' : report.origin,
                          body: e.target.value,
                        })
                        setExample(undefined)
                        setConsent(false)
                      }}
                    />
                  </label>
                  <LinkedReports
                    report={report}
                    saved={savedLinks}
                    change={(r) => {
                      setReport(r)
                      setConsent(false)
                    }}
                    disabled={disabled}
                    readLink={(url) =>
                      work('Reading context', async () => {
                        const copy = savedLinks.find((item) => item.url === url)
                        const extra = copy ?? (await api.issue(url))
                        if (!copy) setSavedLinks([...savedLinks, extra])
                        setConsent(false)
                        setReport({ ...report, linked: [...(report.linked ?? []), extra] })
                      })
                    }
                  />
                  <div className="field-pair">
                    <label>
                      Package
                      <select
                        value={report.package ?? ''}
                        onChange={(e) => {
                          setReport({ ...report, package: (e.target.value || null) as PackageName | null })
                          setConsent(false)
                        }}
                      >
                        <option value="">Detect automatically</option>
                        {Object.keys(studio.packages).map((k) => (
                          <option key={k} value={k}>
                            {k}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      Planner
                      <select
                        value={mode}
                        onChange={(e) => {
                          setMode(e.target.value as Mode)
                          setConsent(false)
                        }}
                      >
                        {studio.planner.modes
                          .filter((p) => p.available)
                          .map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.label}
                            </option>
                          ))}
                      </select>
                    </label>
                  </div>
                  <small>{model.description} Review each proposed test before it runs.</small>
                  {mode === 'llm' && (
                    <label className="consent">
                      <input
                        type="checkbox"
                        checked={consent}
                        onChange={(e) => setConsent(e.target.checked)}
                      />
                      Send this report and any linked context to the configured{' '}
                      {model.remote ? 'remote' : 'local'} model.
                    </label>
                  )}
                  {entry === 'text' && !report.title && (
                    <div className="example-choices">
                      <h3 className="composer-heading">Or start with an example</h3>
                      {studio.examples.map((item) => (
                        <button key={item.id} onClick={() => startExample(item)}>
                          <span>{item.package}</span>
                          {item.short}
                          <ChevronRight />
                        </button>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          ) : (
            <>
              {sample && draft && (
                <div className="sample-found">
                  <span className="eyebrow">
                    <FlaskConical /> Example in this report · {draft.package}
                  </span>
                  <h3>{sample.summary}</h3>
                  <p>{sample.limit}</p>
                  <button className="link-btn" onClick={() => replay({ report })}>
                    Compare this example on {draft.releases.filter((r) => r.compatible && !r.archive).length}{' '}
                    releases <ArrowRight />
                  </button>
                </div>
              )}
              {plan && sample && plan.status !== 'ready' && !plan.fit_review && (
                <div className="lab-scope">
                  <span>
                    Upgrade advice is paused. The example can show what this call does across versions. It
                    falls outside the reviewed upgrade checks.
                  </span>
                </div>
              )}
              {plan && (!sample || plan.status === 'ready' || plan.fit_review) && (
                <div className="proposal">
                  <span className="eyebrow">
                    <Sparkles />
                    {plan.engine} · {ms(plan.duration_ms)}
                  </span>
                  <h3>
                    {plan.status === 'ready'
                      ? studio.catalog.find((p) => p.id === plan.probe_id)?.label
                      : plan.status === 'clarify'
                        ? 'More detail needed'
                        : sample
                          ? 'No matching upgrade check'
                          : 'No supported test found'}
                  </h3>
                  <p>{plan.explanation}</p>
                  {plan.question && (
                    <>
                      <p>
                        <strong>{plan.question}</strong>
                      </p>
                      <div className="fit-actions">
                        <CopyButton label="Copy question" text={plan.question} />
                        {!plan.fit_review && (
                          <button className="link-btn" onClick={() => revise(plan.question!)}>
                            Revise report <ArrowRight />
                          </button>
                        )}
                      </div>
                    </>
                  )}
                  {plan.status !== 'ready' && missingLink && (
                    <p>
                      <button className="link-btn" onClick={() => setStep('input')}>
                        <Link2 />
                        Review linked context {'#' + missingLink.number}
                        <ArrowRight />
                      </button>
                    </p>
                  )}
                  {plan.evidence[0] && <blockquote>{plan.evidence[0]}</blockquote>}
                  <button className="link-btn" onClick={() => setShowReport(!showReport)}>
                    {showReport ? 'Hide' : 'Show'} report
                    <ChevronDown className={cls(showReport && 'flip')} />
                  </button>
                  {showReport && (
                    <div className="plain-text">
                      {[report.title, report.body, ...(report.linked ?? []).map((s) => s.body)]
                        .filter(Boolean)
                        .join('\n\n')}
                    </div>
                  )}
                </div>
              )}
              {plan && !sample && plan.status !== 'ready' && draft && !draft.withheld && (
                <div className="replay-path">
                  <FlaskConical />
                  <span>{draft.hint}</span>
                  <button className="link-btn" onClick={() => replay({ report })}>
                    Open example replay
                    <ArrowRight />
                  </button>
                </div>
              )}
              {plan && <FitReview plan={plan} studio={studio} adopt={adopt} revise={revise} />}
              {plan && (
                <RelatedTests
                  key={plan.mode}
                  suggest={
                    !!draft &&
                    !draft.withheld &&
                    draft.package === 'click' &&
                    !sample &&
                    plan.status !== 'ready' &&
                    !plan.fit_review &&
                    !report.linked?.length
                  }
                  project={studio.project}
                  report={report}
                  initial={report.package ?? plan.package ?? plan.fit_review?.package}
                />
              )}
              <label>
                {plan?.status === 'ready' ? 'Selected test' : 'Choose a supported test manually'}
                <select
                  value={selection?.probe_id ?? ''}
                  onChange={(e) => choose(e.target.value)}
                  data-initial
                >
                  {!selection && (
                    <option value="" disabled>
                      Select a test…
                    </option>
                  )}
                  {Object.keys(studio.packages).map((pkg) => (
                    <optgroup key={pkg} label={pkg}>
                      {studio.catalog
                        .filter((p) => p.package === pkg)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.package} · {p.label}
                          </option>
                        ))}
                    </optgroup>
                  ))}
                </select>
              </label>
              {selection && probe && (
                <>
                  <div className="scope-note">
                    <strong>Test scope</strong> · {scopeFor(probe)}
                    {plan?.status === 'ready' && (
                      <details key={probe.id}>
                        <summary>
                          Does this cover the report?
                          <ChevronRight />
                        </summary>
                        <p>{scopeQuestion(probe)}</p>
                        <CopyButton label="Copy follow-up" text={scopeQuestion(probe)} />
                      </details>
                    )}
                  </div>
                  {plan && plan.probe_id !== probe.id && (
                    <Notice>
                      {plan.status !== 'ready' || plan.fit_review
                        ? 'This manual test can show measurements only. Revise the report and analyze it again to check whether an upgrade applies.'
                        : 'This is a manual choice. Confirm this test matches the issue before interpreting its results.'}
                    </Notice>
                  )}
                  {resetVersion && (
                    <Notice>
                      Changing packages cleared the previous reported release ({resetVersion}). Check the
                      environment for {probe.package}.
                    </Notice>
                  )}
                  {targets.length > 0 && (
                    <Notice>
                      The report mentions Python {targets.join(' and ')}.{' '}
                      {selection.target_python
                        ? 'Advice uses Python ' +
                          selection.target_python +
                          ' as a metadata filter. Tests run on ' +
                          studio.python +
                          '.'
                        : 'Select a supported target in Environment before running. This checks package metadata only.'}
                    </Notice>
                  )}
                  <Settings
                    key={probe.id}
                    studio={studio}
                    probe={probe}
                    plan={plan}
                    value={selection}
                    change={change}
                  />
                  {previewError && <Notice error>{previewError}</Notice>}
                  {preview.length > 0 && (
                    <details className="mini-preview">
                      <summary>
                        <Braces />
                        {preview.length} checks per release
                        <ChevronDown />
                      </summary>
                      {preview.map((c) => (
                        <div key={c.id}>
                          <span>
                            {c.label}
                            {c.kind === 'control' ? ' · control' : ''}
                          </span>
                          <code>{c.expected}</code>
                        </div>
                      ))}
                    </details>
                  )}
                  {plan && tested && (
                    <ReviewBox
                      sharedRules={
                        (mode === 'guard' || mode === 'claim') && second === 'the keyword baseline'
                      }
                      review={review}
                      engine={second}
                      busy={checking}
                      onReview={crossCheck}
                    />
                  )}
                </>
              )}
            </>
          )}
        </fieldset>
      </div>
      {error && (
        <div className="sticky-error">
          <Notice error>{error}</Notice>
        </div>
      )}
      <div className="dialog-actions">
        {isInput || seed.probe ? (
          <button className="btn ghost" onClick={close}>
            Cancel
          </button>
        ) : (
          <button
            className="btn ghost"
            disabled={disabled}
            onClick={() => {
              setError(undefined)
              setStep('input')
            }}
          >
            <ArrowLeft />
            Report
          </button>
        )}
        {isInput ? (
          <button className="btn primary" disabled={!canAnalyze || disabled} onClick={analyze}>
            {busy ? (
              <Loading>{busy}</Loading>
            ) : entry === 'replay' ? (
              <>
                <Play />
                {savedExample ? 'Review example' : 'Replay checks'}
              </>
            ) : loadingUrl ? (
              <>
                Import issue
                <ArrowRight />
              </>
            ) : (
              <>
                Analyze report
                <CornerDownLeft />
              </>
            )}
          </button>
        ) : sample && !selection ? (
          <button className="btn primary" disabled={disabled} onClick={() => replay({ report })}>
            Review example <ArrowRight />
          </button>
        ) : (
          <button className="btn primary" disabled={!canRun || disabled} onClick={submit}>
            {busy ? (
              <Loading>{busy}</Loading>
            ) : (
              <>
                <Play />
                Run checks
                {selection
                  ? ` · ${selection.versions.length} release${selection.versions.length === 1 ? '' : 's'}`
                  : ''}
              </>
            )}
          </button>
        )}
      </div>
    </Dialog>
  )
}
