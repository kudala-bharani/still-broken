import type { Report } from './types'

type Snapshot = {
  name: string
  digest: string
  symbols: number
  tests: number
  files: number
  test_files: number
  bytes: number
  skipped: Record<string, number>
  truncated: boolean
}

export type PredictionEntry = {
  id: string
  repo: string
  number: number
  title: string
  available: boolean
  phase: 'development' | 'secondary' | 'unseen'
  scope: 'value' | 'exception' | 'display' | 'list' | 'property' | 'non-null' | 'terminal'
}
export type AssistedEntry = Pick<PredictionEntry, 'id' | 'repo' | 'number' | 'available' | 'title'> & {
  summary: string
  base: string
  merge: string
}
export type CaseEntry = {
  id: string
  repo: string
  number: number
  summary: string
  available: boolean
  paired: boolean
  source: 'proposal' | 'characterization'
}
export type Setup = {
  caveated: boolean
  mode: 'strict' | 'version_files' | 'distribution_metadata' | 'literal_tables' | 'rendered_tables'
  literal_digest?: string
  derived?: { path: string; bytes: number; sha256: string }[]
  tables?: { path: string; bytes: number; sha256: string }[]
  distribution?: string
  version?: string
  metadata_sha256?: string
  wheels?: {
    filename: string
    sha256: string
    files: number
    bytes: number
    modules_only?: boolean
    omitted?: number
    omissions?: Record<'authors' | 'entry_points' | 'package_main' | 'script', number> & {
      documentation?: number
      legacy_command?: number
    }
  }[]
  added: string[]
  diagnostics: string[]
  digest: string
  original_digest: string
}
export type OriginalCase = {
  id: string
  repo: string
  number: number
  title: string
  available: boolean
  limited: boolean
}
export type RepositoryConfig = {
  starting_issue?: { id: string; title: string; body: string; url: string; reference: string | null }
  cases?: CaseEntry[]
  scope?: string
  support?: { base: Setup; target?: Setup } | null
  name: string
  token: string
  example: boolean
  base: Snapshot
  target: Snapshot | null
  base_label: string
  target_label: string | null
  runner: { available: boolean; backend: string; detail: string }
  model: string | null
  revision: string | null
  planner: string
  replay?: {
    id: string
    url: string
    summary: string
    source: 'proposal' | 'characterization' | 'assisted'
    phase?: 'development' | 'secondary' | 'unseen'
    exercise?: Report | null
    draft: Draft
    receipt: string
  } | null
  examples: (Report & { name: string })[]
}

export interface Location {
  path: string
  line: number
  end: number
}
export type SourceHit = Location & {
  name: string
  owner?: string
  module?: string
  kind?: string
  signature?: string
  aliases?: string[]
  doc?: string
  examples?: string[]
  calls?: string[]
  signals?: { file: boolean; line: boolean; reference: number; linked_symbol?: string; linked_test?: string }
}
export type Hits = { symbols: SourceHit[]; tests: SourceHit[] }
export type Section = { name: string; path: string; line: number; source: string; clipped: boolean }
export type DiffLine = ['+' | '-' | ' ', number | null, number | null, string]
export type Comparison = { base: Section; target: Section | null; diff: DiffLine[] | null }
export type Expected = { status: 'ok'; value: unknown } | { status: 'exception'; exception: string }
export type Plan = {
  call: string
  expected: Expected | null
  origin: string
  line: number
  evidence: string
  basis: string
  mapping?: string
  result_source?: {
    line: number
    end: number
    label: number
    method: string
    observation: 'same' | 'sql' | 'non_none' | 'lines' | 'text'
  }
  symbol: Location & { name: string; signature: string }
}
export type Artifact = { filename: string; sha256: string; source: string }
export type Input = { call: string; kind: 'value' | 'exception' | 'observe'; literal: string }
export type Draft = Input & {
  test: Artifact | null
  at: SourceHit & { signature: string; signature_known: boolean }
}
export type Prepared = Draft & { ticket: string; replay: string | null }
export type Event = { stage: string; detail: string; elapsed_ms?: number }
export type Usage = {
  calls: number
  input_tokens: number
  output_tokens: number
  model_ms: number
  errors: number
  rejections: number
  dropped_expectations: number
  api_fee_usd: number
}
export type ExpectationSuggestion = {
  call: string
  conflict: boolean
  elapsed_ms: number
  route: 'model' | 'rules'
} & (
  | {
      state: 'evidence'
      citation: { line: number; end: number; quote: string; before?: string; after?: string }
    }
  | { state: 'unclear' | 'unavailable' }
)
export type Analysis = Hits & {
  plan: Plan | null
  report: Report
  draft?: Draft
  suggestion?: ExpectationSuggestion
  count_hint?: {
    call: string
    literal: string
    line: number
    end: number
    goal_line: number
    evidence: string
    goal: string
  }
  question: string | null
  alternatives: (Plan & Input)[]
  route: string
  events: Event[]
  usage: Usage
  elapsed_ms: number
  model: string | null
}
export type Attempt = {
  status: string
  duration_ms: number
  backend: string
  detail?: string
  exception?: string
  value?: unknown
}
export type Side = {
  stable: boolean
  outcome: Expected | null
  detail: string
  matches: boolean | null
  attempts: Attempt[]
}
export type Verdict =
  | 'changed_to_expected'
  | 'changed_away'
  | 'observed'
  | 'different'
  | 'matched'
  | 'missed'
  | 'unchanged'
  | 'inconclusive'
export type Verification = Artifact & {
  verified: boolean
  replays: Record<string, { result: 'pass' | 'fail' | 'inconclusive'; attempt: Attempt }>
}
export type Guidance = {
  setup?: string[]
  issues: {
    side: 'base' | 'target'
    kind: 'import' | 'unsupported' | 'signature' | 'unstable' | 'replay' | 'runtime' | 'other'
    imports: { module: string; path: string; line: number }[]
  }[]
  views: { label: string; call: string; detail: string }[]
}

export type Result = {
  guidance?: Guidance
  changed_line?: { input: Input; start: number; end: number; number: number }
  base: Side
  target: Side | null
  verdict: Verdict
  draft: Draft
  test: Verification | null
  elapsed_ms: number
  probes: number
  receipt: { sha256: string }
  receipt_text: string
  replayed?: boolean
  replay_sha256?: string
}
export type Task = {
  id: string
  kind: 'investigate' | 'check'
  state: 'queued' | 'running' | 'stopping' | 'failed' | 'done' | 'cancelled'
  label: string
  error: string | null
  completed: number
  total: number
  queued_ms: number
  run_ms: number
  age_ms: number
  result?: Result | Analysis | null
}
export type Activity = {
  workers: number
  capacity: number
  active: number
  queued: number
  recent: Task[]
  ttl: number
  totals: Record<string, number>
  latency_ms: { p50: number | null; p95: number | null; n: number }
  api_fee_usd: number
}

export const emptyInput: Input = { call: '', kind: 'observe', literal: '' }
export function inputFrom({ call, kind, literal }: Input): Input {
  return { call, kind, literal }
}
export function sameInput(a: Input, b: Input) {
  return a.call === b.call && a.kind === b.kind && (a.kind === 'observe' || a.literal === b.literal)
}
export function pending(task: Task) {
  return task.state === 'running' || task.state === 'queued' || task.state === 'stopping'
}
export function modelName(name: string | null) {
  return (
    name?.split('/').at(-1)?.replace('-Instruct-2507-4bit', '').replace('Qwen3-', 'Qwen3 ') ??
    'Literal examples'
  )
}
export function runnerName(name: string) {
  return (
    ({ macos: 'macOS sandbox', docker: 'Docker', podman: 'Podman' } as Record<string, string>)[name] ??
    'Unavailable'
  )
}
export const runScript = `"$(sh './Launch Still Broken.command' --python)" -IBS scripts/`
export function pathArg(value: string) {
  return "'" + value.replaceAll("'", "'\\''") + "'"
}
export function command(project: string, base: string) {
  return `sh './Launch Still Broken.command' --project ${pathArg(project)}${base ? ' --base-ref ' + base : ''}`
}

export type Send = <T>(op: string, data?: Record<string, unknown>, signal?: AbortSignal) => Promise<T>
export function connect(token: string, scope?: string): Send {
  return async <T>(op: string, data: Record<string, unknown> = {}, signal?: AbortSignal): Promise<T> => {
    const response = await fetch('/api/repository', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Workbench': token },
      body: JSON.stringify({ ...data, op, ...(scope ? { scope } : {}) }),
      signal,
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || 'The local request failed.')
    return result as T
  }
}
