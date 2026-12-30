import { request } from './api.ts'
import type { PackageName, ReleaseInfo, Report } from './types.ts'

export type ReplayPackage = PackageName | 'markdown' | 'python-dateutil'
export type ExampleReport = Omit<Report, 'package'> & { package?: ReplayPackage | null }

export interface Proposal {
  id: string
  summary: string
  evidence: string[]
  limit: string
  spec: Record<string, unknown>
  exact_inputs?: Record<string, string>
  expected?: { value: unknown; evidence: string; literal_json?: string }
}
export interface Draft {
  package: ReplayPackage | null
  candidates: Proposal[]
  reported: null | { status: 'clear' | 'none' | 'ambiguous'; version: string | null }
  releases: ReleaseInfo[]
  hint: string
  request?: string
  withheld?: boolean
}
export type Reading = { value: unknown } | { exception: string }
export interface Measurement extends ReleaseInfo {
  result: Reading | null
  observation_id: string | null
  exact_json: string | null
  error: string | null
  duration_ms: number
}
export interface Outcome {
  package: ReplayPackage
  spec: Proposal['spec']
  exact_inputs?: Record<string, string>
  python: string
  repeats: number
  processes: number
  releases: Measurement[]
  observed: number
  distinct: number
  distinct_without_paths: number
  duration_ms: number
  digest: string
  receipt: string
  matching?: string[]
  comparison?: { matches: boolean; changed_or_failed: string[]; saved_python: string; saved_digest: string }
}
export interface SavedExample {
  package: ReplayPackage
  spec: Proposal['spec']
  exact_inputs?: Record<string, string>
  python: string
  digest: string
  versions: string[]
  raw: string
}
export type ReplaySeed = { report: ExampleReport } | { saved: SavedExample }

export const exampleApi = {
  plan: (report: ExampleReport, signal?: AbortSignal) => request<Draft>('examples/plan', { report }, signal),
  run: (report: ExampleReport, id: string, versions: string[]) =>
    request<Outcome>('examples/run', { report, id, versions, confirmed: true }),
  inspect: async (raw: string): Promise<SavedExample> => ({
    ...(await request<Omit<SavedExample, 'raw'>>('examples/inspect', { receipt: raw })),
    raw,
  }),
  replay: (receipt: string) => request<Outcome>('examples/replay', { receipt, confirmed: true }),
}

const object = (x: unknown): x is Record<string, unknown> =>
  typeof x === 'object' && x !== null && !Array.isArray(x)
export function headline(r: Reading | null, packageName?: ReplayPackage, spec?: Proposal['spec']) {
  if (!r) return 'No reliable observation'
  if ('exception' in r) return r.exception
  const x = r.value
  if (
    packageName === 'pydash' &&
    typeof x === 'boolean' &&
    object(spec?.observe) &&
    'shared_key' in spec.observe
  )
    return x ? 'Nested value shared' : 'Nested value independent'
  if (packageName === 'pydash' && spec?.observe === 'attempts' && Array.isArray(x))
    return x.length === 0 ? 'No callback calls' : 'Callback attempts · ' + x.join(', ')
  if (Array.isArray(x)) return 'List · ' + x.length + (x.length === 1 ? ' item' : ' items')
  if (!object(x)) return JSON.stringify(x)
  if (typeof x.$kind === 'string') return x.$kind
  // A mapping returned by pydash can itself include keys such as "exception"
  // and "exit_code". Only the adapter's outer envelope denotes an exception.
  if (packageName === 'pydash') {
    if (spec?.observe === 'bounds' && typeof x.sampler === 'string')
      return x.sampler + ' · ' + x.lower + ' to ' + x.upper
    return 'Returned object'
  }
  if (packageName === 'python-dateutil') {
    if (Array.isArray(x.cases)) {
      const n = x.cases.length
      const thrown = x.cases.filter((row) => object(row) && typeof row.exception === 'string').length
      return n + ' inputs · ' + thrown + (thrown === 1 ? ' exception' : ' exceptions')
    }
    if (typeof x.formatted === 'string') return 'Formatted · ' + x.formatted
    if (Array.isArray(x.transitions))
      return 'Transitions · ' + x.transitions.map((t) => String(t).slice(0, 10)).join(' / ')
    if (x.transitions === null) return 'No transitions'
    if (x.constructed === true) return spec?.operation === 'rrulestr' ? 'Rule accepted' : 'Time zone created'
    if (typeof x.occurrence === 'string') return x.occurrence.replace('T', ' ')
    if (x.occurrence === null) return 'No occurrence'
    if ('observed' in x && typeof spec?.observe === 'string') {
      const units = ['dst', 'utcoffset'].includes(spec.observe) && typeof x.observed === 'number' ? ' s' : ''
      return spec.observe + ' · ' + String(x.observed) + units
    }
    if (typeof x.display_exception === 'string') return 'Parsed · display raised ' + x.display_exception
    if (typeof x.iso === 'string') return x.iso.replace('T', ' ').replace(/:00\+00:00$/, ' UTC')
    if (typeof x.repr === 'string') return x.repr
    if (Array.isArray(x.occurrences))
      return x.occurrences.length + (x.occurrences.length === 1 ? ' occurrence' : ' occurrences')
    return 'Time zone returned'
  }
  if (packageName === 'markdown') {
    if (typeof x.slug === 'string') return 'Heading ID · ' + (x.slug || '(empty)')
    const first = Array.isArray(x.toc_tokens) && x.toc_tokens[0]
    if (object(first)) return 'First heading · ' + Object.keys(first).length + ' fields'
    return typeof x.toc === 'string' ? 'HTML and table of contents' : 'HTML returned'
  }
  if (typeof x.exception === 'string') return x.exception
  if (packageName === 'click') {
    if (spec?.function === 'progress_trace' && object(x.paced)) {
      if (typeof x.paced.exception === 'string') return 'Paced · ' + x.paced.exception
      if (object(x.immediate) && typeof x.immediate.exception === 'string')
        return 'Immediate · ' + x.immediate.exception
      if (object(x.redirected) && typeof x.redirected.exception === 'string')
        return 'Redirected · ' + x.redirected.exception
      if (object(x.redirected) && x.redirected.output_length === 0) return 'No redirected output'
      return x.paced.on_entry ? 'Visible on entry' : 'Hidden on entry'
    }
    if (
      spec?.function === 'runner_stream' &&
      object(x.bound_before_invoke) &&
      object(x.bound_during_invoke)
    ) {
      const before = !!x.bound_before_invoke.captured_output
      const during = !!x.bound_during_invoke.captured_output
      return before && during
        ? 'Both streams captured'
        : during
          ? 'Only new binding captured'
          : before
            ? 'Only earlier binding captured'
            : 'Neither stream captured'
    }
    if (spec?.function === 'runner_dispatch' && Array.isArray(x.runner))
      return 'Runner · ' + x.runner.join(' → ')
    if (spec?.function === 'help_format' && typeof x.text === 'string')
      return 'Help · ' + x.text.length + ' characters'
    if (spec?.operation === 'command_name')
      return x.is_command && typeof x.name === 'string' ? 'Command · ' + x.name : 'No command generated'
    if (spec?.operation === 'entry' && x.returned === true) return 'Normal return'
    if (typeof x.shows_address === 'boolean')
      return x.shows_address
        ? 'Address in help'
        : x.shows_dynamic
          ? 'Dynamic label in help'
          : 'No address in help'
    if (typeof x.accepted_empty === 'boolean')
      return x.accepted_empty ? 'Empty input accepted' : 'Empty input rejected'
    if (typeof x.present === 'boolean') return x.present ? 'Member present' : 'Member missing'
    if (Array.isArray(x.parameters)) return x.parameters.length + ' named parameters'
    if (typeof x.text === 'string' && spec?.action === 'public_api') return 'Text returned'
    if (typeof x.type === 'string' && x.constructed === true) return x.type + ' created'
    if (Array.isArray(x.positions)) return 'Final position · ' + x.position_on_exit
    if (Array.isArray(x.contexts)) return 'Output captured'
    if (Array.isArray(x.missing) && Array.isArray(x.unexpected))
      return x.missing.length || x.unexpected.length ? 'Callback arguments differ' : 'Callback names match'
    if (typeof x.output === 'string' && spec?.action === 'help') return 'Help text returned'
  }
  if (typeof x.stderr_accessible === 'boolean')
    return x.stderr_accessible ? 'Separate stderr available' : 'Separate stderr unavailable'
  if (typeof x.same_list === 'boolean') return x.same_list ? 'List shared' : 'Separate lists'
  if (Array.isArray(x.remaining) && object(x.params)) return 'Parsed arguments'
  if (typeof x.exit_code === 'number')
    return (
      'Exit ' +
      x.exit_code +
      (typeof x.conversions === 'number'
        ? ' · ' + x.conversions + (x.conversions === 1 ? ' conversion' : ' conversions')
        : '')
    )
  if (typeof x.type === 'string' && typeof x.value === 'string') return x.type + ' · ' + x.value
  if (typeof x.stderr === 'string') return x.stderr ? 'Separate stderr captured' : 'Separate stderr available'
  if (x.constructed === true) return 'Runner created'
  const branch = (key: string) => {
    const data = x[key]
    if (!object(data)) return ''
    if (typeof data.exception === 'string') return data.exception
    if (Array.isArray(data.matches))
      return data.matches.length + (data.matches.length === 1 ? ' match' : ' matches')
    if (data.accepted === true) return 'Path accepted'
    if (Array.isArray(data.nodes)) return data.nodes.join(' → ')
    if ('returned' in data) return 'Update returned'
    return ''
  }
  const core = branch('core'),
    ext = branch('extended')
  if (core && ext) return core === ext ? 'Both · ' + core : 'Core · ' + core + '  /  Extended · ' + ext
  return core || ext || 'Returned value'
}

export function groups(outcome: Outcome) {
  const keys = outcome.releases.map((row) => row.observation_id ?? row.error)
  // Group on the runner's typed JSON fingerprint, even for 1 versus 1.0.
  const split = new Set(keys.filter((_, i) => !!outcome.releases[i].result)).size !== outcome.distinct
  const segments: Measurement[][] = []
  outcome.releases.forEach((row, i) => {
    if (i === 0 || split || keys[i] !== keys[i - 1]) segments.push([])
    segments[segments.length - 1].push(row)
  })
  return segments
}

export function finding(result: Outcome) {
  if (result.observed === 0) return 'No release returned a reliable observation'
  if (result.observed === 1) return 'One release measured'
  if (result.distinct === 1) return 'Same observation across measured releases'
  if (result.distinct_without_paths === 1) return 'Only the rendered paths differ'
  const change = result.releases.find(
    (row, i, rows) =>
      i > 0 && row.result && rows[i - 1].result && row.observation_id !== rows[i - 1].observation_id,
  )
  return change && result.observed === result.releases.length
    ? 'First observed change at ' + change.version
    : result.distinct + ' distinct observations'
}

export function exampleMarkdown(result: Outcome, expected?: Proposal['expected']) {
  const entries = result.exact_inputs
  const exact = entries
    ? '{\n' +
      Object.entries(entries)
        .map(([k, literal]) => '  ' + JSON.stringify(k) + ': ' + literal)
        .join(',\n') +
      '\n}'
    : null
  const indent = (value: unknown, exact?: string | null) =>
    (exact ?? JSON.stringify(value, null, 2))
      .split('\n')
      .map((line) => '    ' + line)
      .join('\n')
  return (
    [
      '# ' + result.package + ' example replay',
      finding(result) + '.',
      'Compared ' +
        result.observed +
        ' of ' +
        result.releases.length +
        ' selected releases on Python ' +
        result.python +
        ' with ' +
        result.repeats +
        ' repeats' +
        (result.processes ? ' across ' + result.processes + ' processes per release' : '') +
        ' and control checks. The result describes this operation only. It does not establish a fix or an upgrade.',
      '## Inputs',
      indent(result.spec, exact),
      ...(expected && result.matching
        ? [
            '## Expected literal from the report',
            indent(expected.value, expected.literal_json),
            result.matching.length
              ? 'Exact typed matches on ' + result.matching.join(', ') + '.'
              : result.observed
                ? 'No measured release returned that exact literal.'
                : 'No reliable measurements.',
            'This comparison preserves number types and key order. The receipt covers observations only.',
          ]
        : []),
      '## Observations',
      ...groups(result).flatMap((segment) => [
        segment.map((row) => '`' + row.version + '`' + (row.yanked ? ' (yanked)' : '')).join(', '),
        indent(segment[0].result ?? { unmeasured: segment[0].error }, segment[0].exact_json),
      ]),
      '## Integrity',
      'Receipt SHA-256 `' + result.digest + '`. Save the JSON receipt for local replay.',
      ...result.releases.map((row) => row.version + '  `' + row.sha256 + '`'),
    ].join('\n\n') + '\n'
  )
}
