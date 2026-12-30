import scopePolicies from '../../stillbroken/scope-policy.json' with { type: 'json' }
import type {
  AdviceStudy,
  FieldStudyData,
  Benchmark,
  Evidence,
  Decision,
  Investigation,
  Mode,
  Params,
  PilotPacket,
  Plan,
  Preview,
  Probe,
  ReplayStudy,
  Report,
  Review,
  Selection,
  Studio,
} from './types'

export async function request<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: typeof body === 'string' ? body : body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'Local request failed.')
  return data as T
}

export const api = {
  pilot: (schedule: string) => request<PilotPacket>('pilot/' + schedule),
  check: (probe_id: string, params: Params, reported: string | null, target_python: string) =>
    request<Pick<Evidence, 'matrix' | 'test'> & Pick<Decision, 'warnings'>>('pilot/check', {
      probe_id,
      params,
      reported,
      target_python,
    }),
  bootstrap: () => request<Studio>('bootstrap'),
  field: () => request<FieldStudyData>('benchmarks/field'),
  patchStudy: () =>
    request<{
      extended_test: string
      variants: Array<{ id: string; recipe_passed: number; extra_passed: number }>
    }>('benchmarks/mutations'),
  decisions: () => request<AdviceStudy>('benchmarks/decisions'),
  consequences: () => request<ReplayStudy>('benchmarks/consequences'),
  validation: () => request<Benchmark>('benchmarks/validation'),
  benchmarks: (original = false, initial = false) => {
    const view = initial ? (original ? '/v1-regression' : '/v1') : original ? '/regression' : ''
    return request<Benchmark>('benchmarks' + view)
  },
  issue: (url: string) => request<Report>('issue', { url }),
  plan: (report: Report, mode: Mode, consent = false) =>
    request<Plan>('plan', {
      report,
      mode,
      package: report.package,
      provider_consent: consent,
      review_fit: true,
    }),
  preview: (probe_id: string, params: Params, signal?: AbortSignal) =>
    request<{ checks: Preview[]; params: Params }>('preview', { probe_id, params }, signal),
  review: (report: Report, mode: Mode, probe_id: string, params: Params) =>
    request<Review>('review', { report, mode, package: report.package, probe_id, params }),
  replay: (raw: string) => request<{ matches: boolean; evidence: Evidence }>('replay', raw),
  run: (selection: Selection) => request<Evidence>('run', selection),
}

// Only the primary report can describe the reporter's interpreter. A Python
// version in linked material often belongs to someone else.
export function pythonHints(report?: Report): string[] {
  if (!report) return []
  const text = [report.title, report.body].join('\n')
  const labels = /\bc?python(?:[ _-]+versions?)?(?:\b|(?=\d+\.))[ \t]*[:=]?[ \t]*\[?/gi
  const version = /['"`]?v?(\d{1,2})\.(\d{1,2})(?:\.\d+)?\b(?!\.\d)['"`]?/iy
  const separator = /[ \t]*(?:[,/](?:[ \t]+(?:and|or)\b)?|\b(?:and|or|to|through)\b|[–-])[ \t]*/iy
  const targets = new Set<string>()
  for (const label of text.matchAll(labels)) {
    // Read only a contiguous version list. Never search forward past a package
    // name, a line break, or a new sentence to complete the list.
    version.lastIndex = label.index + label[0].length
    let first = true
    for (let item = version.exec(text); item; item = version.exec(text)) {
      if (!first && item[1] !== '2' && item[1] !== '3') break
      targets.add(item[1] + '.' + item[2])
      first = false
      separator.lastIndex = version.lastIndex
      if (!separator.test(text)) break
      version.lastIndex = separator.lastIndex
    }
  }
  return [...targets]
}

export function releaseDefaults(item: Probe, studio: Studio, version: string | null) {
  const selected = new Set(item.releases)
  if (version) selected.add(version)
  return studio.packages[item.package].map((p) => p.version).filter((v) => selected.has(v))
}

export function chooseTest(
  probe: Probe,
  studio: Studio,
  plan?: Plan,
  report?: Report,
  previous?: Selection,
  customized?: boolean,
): Selection {
  const prior = studio.catalog.find((p) => p.id === previous?.probe_id)
  const hints = pythonHints(report)
  const fallback = studio.python.split('.').slice(0, 2).join('.')
  const target =
    hints.length === 0 ? fallback : hints.length === 1 && studio.targets.includes(hints[0]) ? hints[0] : ''
  const same = prior?.package === probe.package
  const original =
    plan?.package ?? studio.catalog.find((p) => p.id === plan?.probe_id)?.package ?? report?.package
  const reported =
    previous && same
      ? previous.reported
      : original === probe.package
        ? (plan?.reported_version ?? null)
        : null
  // Switching the operation also switches its proposed releases. Retain an
  // intentional subset only within a package, never across package names.
  const priorDefault = prior && previous ? releaseDefaults(prior, studio, previous.reported) : []
  const edited =
    same &&
    previous &&
    (customized ??
      (priorDefault.length !== previous.versions.length ||
        priorDefault.some((v) => !previous.versions.includes(v))))
  return {
    probe_id: probe.id,
    params: plan?.probe_id === probe.id ? plan.params : probe.defaults,
    reported,
    versions: previous && edited ? previous.versions : releaseDefaults(probe, studio, reported),
    target_python: previous?.target_python ?? target,
  }
}

export function selectionFor(plan: Plan, studio: Studio, report?: Report): Selection {
  const item = studio.catalog.find((p) => p.id === plan.probe_id)
  if (!item) throw new Error('Choose an available test before running.')
  return chooseTest(item, studio, plan, report)
}

export function getSelection({ evidence: { matrix: m, decision: d } }: Investigation): Selection {
  return {
    probe_id: m.probe_id,
    params: m.params,
    versions: m.releases.map((v) => v.version),
    reported: d.reported,
    target_python: d.target_python,
  }
}

export function replayPreview(raw: string, studio: Studio) {
  let saved: Evidence
  try {
    saved = JSON.parse(raw)
  } catch {
    throw new Error('Select a JSON evidence export from Still Broken.')
  }
  if (
    saved?.schema !== 1 ||
    typeof saved.fingerprint !== 'string' ||
    !/^[a-f0-9]{64}$/.test(saved.fingerprint)
  )
    throw new Error('Select the replayable JSON export from an investigation.')
  // Only trusted catalog labels are displayed before server-side validation.
  const probe = studio.catalog.find((p) => p.id === saved.matrix?.probe_id)
  const rows = saved.matrix?.releases
  if (
    !probe ||
    !Array.isArray(rows) ||
    rows.length === 0 ||
    rows.length > studio.packages[probe.package].length ||
    !rows.every((r) => studio.packages[probe.package].some((v) => r?.version === v.version))
  )
    throw new Error('This export uses an unavailable test or release.')
  return {
    probe,
    label: operationLabel(probe.id, saved.matrix.params ?? {}, probe.label),
    count: rows.length,
    fingerprint: saved.fingerprint,
    raw,
  }
}

// Keep the display title separate from the text the user actually submitted.
export function runTitle(run: Investigation) {
  if (run.report.title?.trim()) return run.report.title.trim()
  const line = run.report.body.trim().split('\n')[0]
  if (!line) return testLabel(run)
  const chars = Array.from(line)
  if (chars.length <= 100) return line
  const start = chars.slice(0, 99).join('')
  const shortened = start.replace(/\s+\S*$/u, '')
  return (shortened.length > 45 ? shortened : start) + '…'
}

export function testLabel(run: Investigation) {
  const m = run.evidence.matrix
  return operationLabel(m.probe_id, m.params, m.label)
}

export function operationLabel(id: string, params: Params, fallback: string) {
  const m = { probe_id: id, params, label: fallback }
  if (m.probe_id === 'click-typed-flag' && m.params.typed === false)
    return 'Boolean flag with an inferred type'
  if (
    m.probe_id === 'jsonpath-nonmapping' &&
    ['both', 'update', 'filter'].includes(String(m.params.operations)) &&
    ['both', 'list', 'string'].includes(String(m.params.inputs))
  ) {
    const op =
      m.params.operations === 'both'
        ? 'Update and filter'
        : m.params.operations === 'filter'
          ? 'Filter'
          : 'Update'
    const inputs =
      m.params.inputs === 'both' ? 'lists and strings' : m.params.inputs === 'list' ? 'a list' : 'a string'
    return op + ' on ' + inputs
  }
  return m.label
}

export function refreshed(run: Investigation, evidence: Evidence, now: number): Investigation {
  if (run.evidence.scope_status) evidence = limited(evidence, run.evidence.scope_status)
  const same =
    run.evidence.fingerprint === evidence.fingerprint &&
    JSON.stringify(run.evidence.decision) === JSON.stringify(evidence.decision)
  if (same) return { ...run, evidence }
  return {
    ...run,
    evidence,
    report: run.replay ? { ...run.report, origin: 'replay' } : run.report,
    replay: undefined,
    approval: undefined,
    followup: undefined,
    reply: undefined,
    feedback: undefined,
    reason: undefined,
    reviewMs: undefined,
    resultsAt: now,
  }
}

export const runId = () => crypto.randomUUID()

export async function runExample(id: string, studio: Studio): Promise<Investigation> {
  const report = studio.examples.find((e) => e.id === id)
  if (!report) throw new Error('This example does not exist.')
  const plan = await api.plan(report, studio.planner.default)
  const evidence = await api.run(selectionFor(plan, studio, report))
  return {
    id: runId(),
    report: { ...report, origin: 'example' },
    plan,
    evidence,
    example: id,
    approval: 'curated',
  }
}

export function download(name: string, text: string, type = 'text/plain') {
  const href = URL.createObjectURL(new Blob([text], { type: type + ';charset=utf-8' }))
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 2000)
}

// A change to the reported package version cannot settle a disagreement
// about what the test actually measures.
export function disputed(run: Investigation) {
  const plan = run.plan
  return !!(
    plan?.fit_review &&
    plan.probe_id === run.evidence.matrix.probe_id &&
    Object.entries(plan.params).every(([k, v]) => run.evidence.matrix.params[k] === v)
  )
}

export function fitQuestion(plan?: Plan) {
  const claim = plan?.claim
  if (claim?.cues?.length && claim.probe_id === 'jsonpath-full-path')
    return 'Does the error occur when building the dictionary, or later when reading or saving it? What is the first operation that fails?'
  return plan?.question ?? claim?.question
}

function limited(evidence: Evidence, status: NonNullable<Evidence['scope_status']>): Evidence {
  const { draft, ...summary } = scopePolicies[status]
  return {
    ...evidence,
    scope_status: status,
    decision: { ...evidence.decision, ...summary, code: 'inconclusive', candidate: null },
    draft,
  }
}

// One product rule for results, history, copy, exports and the review log.
// Retain all observations. A new test selection alone is not confirmation of
// scope. Adopting the alternative replaces the plan and resolves the warning.
export function scopedRun(run: Investigation): Investigation {
  const status =
    run.evidence.scope_status === 'needs_review' ||
    run.plan?.fit_review ||
    run.review?.verdict === 'gap' ||
    (run.plan?.status && run.plan.status !== 'ready')
      ? 'needs_review'
      : run.evidence.scope_status === 'unlinked' || run.replay || run.report.origin === 'replay'
        ? 'unlinked'
        : undefined
  if (status) return { ...run, evidence: limited(run.evidence, status) }
  // Agreement can still be wrong. A measured candidate for a custom report
  // stays out of the result, history and exports until its scope is confirmed.
  // The preset examples have been reviewed. Their edited copies start fresh.
  if (
    run.plan &&
    run.evidence.decision.candidate &&
    run.approval !== 'confirmed' &&
    run.approval !== 'curated'
  )
    return { ...run, approval: 'pending', evidence: limited(run.evidence, 'needs_review') }
  return run
}

export function draftFor(run: Investigation) {
  const question = disputed(run) && fitQuestion(run.plan?.fit_review)
  if (question)
    return (
      'I need to confirm that these checks cover the reported behavior before suggesting an upgrade. ' +
      question
    )
  return scopedRun(run).evidence.draft
}

export function markdown(run: Investigation) {
  const { evidence: e, report } = scopedRun(run)
  const m = e.matrix,
    d = e.decision
  // Never turn a line of pasted prose into a shareable heading.
  const title = m.package + ' · ' + testLabel(run)
  const rows = m.releases.map(
    (r) =>
      `| ${r.version} | ${r.status} | ${r.checks.filter((c) => c.status === 'pass').length}/${r.checks.length} | ${r.yanked ? 'Yanked' : (r.requires_python ?? 'Unspecified')} | [PyPI](${r.url}) |`,
  )
  const checks = m.releases.flatMap((r) =>
    r.checks
      .filter((c) => c.status !== 'pass')
      .map((c) => `- ${r.version} · ${c.label} · expected \`${c.expected}\`, observed \`${c.observed}\``),
  )
  return (
    [
      '# ' + title.replace(/[\r\n<>\[\]]/g, ' '),
      report.origin === 'benchmark'
        ? 'Study example. This run is excluded from the review log.'
        : report.url
          ? (report.edited
              ? 'Based on an edited report from '
              : run.example
                ? 'Public example from '
                : 'Report from ') + report.url
          : '',
      run.plan?.fit_review
        ? '**Planner disagreement.** The two proposals did not agree on what to test.'
        : '',
      '## ' + d.heading,
      e.scope,
      d.detail,
      d.action,
      `${m.package} · ${testLabel(run)} · Python ${m.python} · ${m.repeats} runs per check`,
      [
        '| Release | Result | Passed | Python / status | Source |',
        '| --- | --- | --- | --- | --- |',
        ...rows,
      ].join('\n'),
      ...d.warnings.map((w) => '- ' + w.message),
      ...(checks.length ? ['## Unexpected results', checks.join('\n')] : []),
      '## Reproduction',
      `Test \`${m.probe_id}\` · Reported release ${d.reported ?? 'unspecified'} · Python metadata target ${d.target_python}`,
      'Run from the Still Broken project directory with its verified wheels.',
      [
        '```sh',
        'PYTHON="$(sh \'./Launch Still Broken.command\' --python)"',
        [
          '"$PYTHON" -EsBS -m stillbroken run',
          m.probe_id,
          '--params',
          "'" + JSON.stringify(m.params).replaceAll("'", "'\\''") + "'",
          '--versions',
          ...m.releases.map((r) => r.version),
          ...(d.reported ? ['--reported', d.reported] : []),
          '--target-python',
          d.target_python,
          ...(e.scope_status ? ['--measurements-only'] : []),
        ].join(' '),
        '```',
      ].join('\n'),
      `Recorded on ${e.created_at} · matrix fingerprint ${e.fingerprint}`,
      'Generated locally with Still Broken? Only the selected versions and inputs were tested.',
    ]
      .filter(Boolean)
      .join('\n\n') + '\n'
  )
}
