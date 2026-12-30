export type PackageName = 'click' | 'pydash' | 'jsonpath-ng'
export type Params = Record<string, string | number | boolean>
export type Mode = 'local' | 'rules' | 'llm' | 'device' | 'guard' | 'claim'
export type RouteStatus = 'ready' | 'clarify' | 'unsupported'
export type CheckStatus = 'pass' | 'fail' | 'error'
export type ReleaseStatus = CheckStatus | 'partial'

export interface Report {
  origin?: 'example' | 'benchmark' | 'replay' | 'github'
  edited?: boolean
  title: string
  body: string
  url?: string
  repository?: string
  number?: number
  kind?: 'pull'
  linked?: Report[]
  links?: { number: number; url: string }[]
  package?: PackageName | null
}
export interface Example extends Report {
  id: string
  short: string
  package: PackageName
}
export interface ParamSpec {
  type: 'string' | 'integer' | 'boolean'
  default: string | number | boolean
  minimum?: number
  maximum?: number
  pattern?: string
  maxLength?: number
  enum?: string[]
  description: string
}
export interface Probe {
  id: string
  package: PackageName
  label: string
  description: string
  parameters: { properties: Record<string, ParamSpec> }
  defaults: Params
  releases: string[]
}
export interface ModelInfo {
  id: Mode
  label: string
  available: boolean
  remote: boolean
  engine: string
  description: string
}
export interface ReleaseInfo {
  archive?: boolean
  python_311_only?: boolean
  version: string
  requires_python: string | null
  compatible: boolean
  yanked: boolean
  yanked_reason: string | null
  published_at: string
  url: string
  sha256: string
}
export interface Studio {
  repository?: import('./repoApi').RepositoryConfig
  project?: { tests: number; files: number; skipped: number }
  version: string
  python: string
  targets: string[]
  packages: Record<PackageName, ReleaseInfo[]>
  catalog: Probe[]
  examples: Example[]
  planner: {
    default: Mode
    modes: ModelInfo[]
    local: { examples: number; classes: number; version: string }
  }
}
export interface Plan {
  fit_review?: Plan
  claim?: {
    probe_id: string
    measures: string
    excludes: string
    question: string
    finding: string
    excerpt?: string
    cues?: string[]
    margin?: number
  }
  mode: Mode
  status: RouteStatus
  model: string
  engine: string
  probe_id: string | null
  package: PackageName | null
  params: Params
  reported_version: string | null
  reported_version_source: string | null
  evidence: string[]
  explanation: string
  question: string | null
  alternatives: { probe_id: string; label: string; confidence: number }[]
  confidence: number
  signals: { name: string; value: string }[]
  parameter_sources: Record<string, string>
  defaults_used: string[]
  usage: { input_tokens: number | null; output_tokens: number | null }
  duration_ms: number
  error_code?: string
}
export interface Review {
  verdict: 'covered' | 'gap' | 'unclear'
  summary: string
  excerpt: string
  engine: string
  duration_ms: number
  question: string
  missing: string[]
}
export interface Selection {
  probe_id: string
  params: Params
  versions: string[]
  reported: string | null
  target_python: string
}
export interface Preview {
  id: string
  label: string
  kind: 'symptom' | 'control'
  expected: string
  code: string
}
export interface Check extends Preview {
  observed: string
  status: CheckStatus
}
export interface Release extends ReleaseInfo {
  checks: Check[]
  status: ReleaseStatus
  error: string | null
  duration_ms: number
}
export interface Matrix {
  probe_id: string
  package: PackageName
  label: string
  params: Params
  python: string
  duration_ms: number
  repeats: number
  releases: Release[]
}
export interface Decision {
  code: 'verified' | 'partial' | 'reproduced' | 'not_reproduced' | 'limited' | 'inconclusive'
  candidate: string | null
  heading: string
  detail: string
  action: string
  reported: string | null
  target_python: string
  latest: string
  last_failure: string | null
  warnings: { version: string | null; kind: string; message: string }[]
  versions: {
    version: string
    eligible: boolean
    status: ReleaseStatus
    passed: string[]
    failed: string[]
  }[]
  transitions: {
    id: string
    label: string
    before: string
    after: string
    from_status: string
    to_status: string
  }[]
}
export interface Evidence {
  scope_status?: 'needs_review' | 'unlinked'
  schema: 1
  created_at: string
  fingerprint: string
  matrix: Matrix
  decision: Decision
  scope?: string
  draft: string
  test: string
}
export interface Investigation {
  id: string
  report: Report
  plan?: Plan
  review?: Review
  evidence: Evidence
  example?: string
  replay?: { matches: boolean; original: string }
  approval?: 'pending' | 'confirmed' | 'curated'
  followup?: string
  reply?: string
  feedback?: 'accepted' | 'needs-work'
  reason?: 'operation' | 'inputs' | 'scope' | 'decision' | 'reply' | 'other'
  resultsAt?: number
  reviewMs?: number
}
export type EditRun = (
  patch: Partial<
    Pick<Investigation, 'review' | 'approval' | 'reply' | 'followup' | 'feedback' | 'reason' | 'reviewMs'>
  >,
) => void
export type Cohort = 'eval' | 'dev' | 'variants'
export type BenchMode = 'local' | 'rules' | 'device' | 'guard'
export interface Metrics {
  route_correct: number
  strict_correct: number
  supported_correct: number
  abstained_correctly: number
  false_ready: number
  ready: number
  params_correct: number
  version_correct: number
  errors: number
  balanced_accuracy: number | null
  ready_precision: number | null
  exact_plans?: number
  plan_precision?: number | null
  coverage?: number
  supported_coverage?: number
  exact_recall?: number
}
export interface Group {
  total: number
  supported: number
  should_abstain: number
  from_github: number
  synthetic: number
  modes: Record<BenchMode, Metrics>
  pairs?: { total: number; modes: Record<BenchMode, { route_correct: number; strict_correct: number }> }
}
export interface Outcome {
  status: RouteStatus | 'error'
  probe_id: string | null
  params: Params
  reported_version: string | null
  route_correct: boolean
  strict_correct: boolean
  errors: string[]
}
export interface BenchCase {
  id: string
  family: string
  pair?: string | null
  split: Cohort
  origin: 'github' | 'synthetic'
  package: PackageName
  title: string
  text: string
  url: string | null
  reason: string
  challenge: string
  expected: Pick<Outcome, 'status' | 'probe_id' | 'params' | 'reported_version'>
  results: Record<BenchMode, Outcome>
}
export interface Benchmark {
  dataset_sha256: string
  catalog_sha256: string
  description: string
  splits: Record<Cohort, Group>
  cases: BenchCase[]
  device_info?: string
  device_warning?: string
  selection?: {
    mode: BenchMode
    review_only: boolean
    minimum_supported: number
    minimum_exact: number
    maximum_false_ready: number
  }
  local_model?: { version: string; examples: number }
}
export type Arm = 'report' | 'evidence' | 'policy'
export interface Advice {
  code: Decision['code'] | 'uncertain' | 'error'
  candidate: string | null
}
export interface AdviceCase {
  probe_id: string
  reference: Advice
  results: Record<Arm, Advice & { correct: boolean; error: string | null }>
  observations: Record<string, { status: ReleaseStatus; checks: Record<string, [CheckStatus, string]> }>
}
export interface AdviceStudy {
  dataset_sha256: string
  total: number
  cases: Record<string, AdviceCase>
  reference_upgrades: number
  release_rows: number
  symptoms: number
  controls: number
  changed: number
  device_meta: { system: string; engine: string; python: string; completed_utc: string }
  modes: Record<
    Arm,
    {
      exact: number
      decisive: number
      upgrades: number
      incorrect_upgrades: number
      missed_upgrades: number
      errors: number
      distribution: Record<string, number>
    }
  >
}

export type FieldMode = Exclude<BenchMode, 'device'>
export type FieldGroup = 'all' | 'prior_issue_ids' | 'other_issue_ids'
export interface FieldReport {
  number: number
  status: RouteStatus
  probe_id: string | null
  reason: string
  text_sha256: string
}
export interface FieldStudyData {
  request: { fetched_at: string }
  labels: FieldReport[]
  predictions: Record<string, Record<FieldMode, string>>
  overlap: Record<string, number[]>
  summary: Record<
    FieldGroup,
    {
      reports: number
      scope: { ready: number; unsupported: number; clarify: number }
      routes: Record<
        FieldMode,
        { matched: number; false_positive: number; proposed: number; abstained: number }
      >
    }
  >
}

export interface ComposerSeed {
  fromStudy?: boolean
  studyDigest?: string
  startExample?: Example
  initialMode?: Mode
  githubUrl?: string
  report?: Report
  plan?: Plan
  review?: Review
  selection?: Selection
  probe?: Probe
  example?: string
}

export interface ReplayStudy {
  total: number
  distinct_plans: number
  release_rows: number
  modes: Record<
    FieldMode,
    {
      ready: number
      upgrades: number
      exact_upgrades: number
      unsupported_upgrades: number
      clarify_upgrades: number
      altered_upgrades: number
    }
  >
  cases: Record<
    string,
    Partial<
      Record<
        FieldMode,
        {
          plan: number
          match: 'exact' | 'unsupported' | 'clarify' | 'altered'
          action_matches: boolean | null
        }
      >
    >
  >
  plans: {
    probe_id: string
    reported: string | null
    params: Params
    code: Decision['code']
    candidate: string | null
  }[]
}

export type PilotTask = { id: string; body: string; arm: 'assisted' | 'manual' }
export interface PilotPacket {
  schema: 1
  schedule: string
  study_id: string
  tasks: PilotTask[]
}
export type PilotAnswer = Pick<PilotTask, 'id' | 'arm'> & {
  choice: string
  action: Decision['code'] | 'skip' | 'clarify' | 'unsupported'
  candidate: string | null
  runs: number
  elapsed_ms: number
  hidden_ms: number
}
