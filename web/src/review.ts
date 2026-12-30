import { draftFor, scopedRun } from './api.ts'
import type { Investigation, Probe } from './types'

// State what an approved operation can actually establish, independently of
// the proposed label and heuristic confidence. This does not change predictions.
const limits: Record<string, string> = {
  'jsonpath-nonmapping':
    'Checks the returned one-item list or string against the original value. It cannot verify in-place changes, nested paths or wildcards.',
  'jsonpath-negative-index':
    'An integer lookup in a flat array. It cannot characterize slices, string indexing or nested lookups.',
  'jsonpath-full-path':
    'Checks dictionary insertion with wildcard paths. It excludes lookup after a second parse, serialization and dotted literal keys.',
  'click-typed-flag':
    'Printed output for one switch. The callback’s Python type, prompts, help output and shared options are outside this check.',
  'click-optional-value':
    'A single named option with representative integer or string values. It excludes positional arguments and groups of flags.',
  'click-float-clamp':
    'The return type and value at integer range boundaries. It does not assess display rounding or decimal arithmetic.',
  'click-exit-stderr':
    'Checks that one stderr line is present. Line endings, ordering and terminal rendering are outside this test.',
  'click-parameter-source':
    'Identifies the source during conversion. The number of converter calls and forwarding between contexts are outside this test.',
  'pydash-sample-size':
    'The number of items returned. Sampling bias, randomness and item identity are outside this check.',
  'pydash-range-index':
    'The position of a target in a finite range. Performance, reverse search and very large ranges are outside this check.',
}

export const scopeFor = (probe: Probe) => limits[probe.id] ?? probe.description
export const feedbackReasons = {
  operation: 'Wrong test',
  inputs: 'Wrong inputs',
  scope: 'Missing context',
  decision: 'Release advice',
  reply: 'Draft wording',
  other: 'Another issue',
}

export function inputEdits(run: Investigation) {
  const {
    plan,
    evidence: { matrix, decision },
  } = run
  if (!plan || plan.status !== 'ready') return null
  return {
    test: plan.probe_id !== matrix.probe_id,
    inputs:
      plan.probe_id === matrix.probe_id
        ? Object.keys(matrix.params).some((k) => matrix.params[k] !== plan.params[k])
        : null,
    reported_version: plan.reported_version !== decision.reported,
  }
}

export function excludedFromLog(r: Investigation) {
  return Boolean(
    r.example ||
    r.replay ||
    ['benchmark', 'replay', 'example'].includes(r.report.origin ?? '') ||
    // Previously saved editable examples retained their catalog id even when edited.
    ('id' in r.report && 'short' in r.report),
  )
}

// Allowlist categorical fields. Never spread the investigation, proposal, source
// text, extracted parameters, model ID, URLs or draft into a review export.
export function reviewLog(history: Investigation[]) {
  const entries = history
    .filter((r) => r.feedback && !excludedFromLog(r))
    .map((r) => scopedRun(r))
    .map((r) => ({
      package: r.evidence.matrix.package,
      source: !r.plan
        ? 'manual'
        : r.report.edited && r.report.url
          ? 'edited-github'
          : r.report.url
            ? 'github'
            : 'paste',
      planner: r.plan?.mode ?? null,
      proposed_status: r.plan?.status ?? null,
      selected_test: r.evidence.matrix.probe_id,
      changes: inputEdits(r),
      decision: r.evidence.decision.code,
      planner_ms: r.plan?.duration_ms ?? null,
      runner_ms: r.evidence.matrix.duration_ms,
      result_to_first_rating_ms: r.reviewMs ?? null,
      rating: r.feedback === 'accepted' ? 'useful' : 'needs-work',
      reason: r.feedback === 'needs-work' ? (r.reason ?? null) : null,
      edited_reply: [r.reply, r.followup].some((value) => value !== undefined && value !== draftFor(r)),
      ...(r.approval === 'confirmed' || r.approval === 'pending' ? { match_review: r.approval } : {}),
      cross_check: r.review?.verdict ?? null,
    }))
  return { schema: 1, entries }
}

export function median(values: number[]) {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const center = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 1 ? sorted[center] : (sorted[center - 1] + sorted[center]) / 2
}

// Ask about behavior that a related test can miss. Keep identifiers from the
// source out of copyable text. A maintainer can still edit the plan instead.
const questions: Record<string, string> = {
  'jsonpath-nonmapping':
    'Which method fails, update or filter? Does it happen when the list contains the field name or the string matches it? Please include the smallest input and expected result.',
  'jsonpath-negative-index':
    'How many elements are in the array, which negative index fails and what result did you expect?',
  'jsonpath-full-path':
    'Does this also fail with a simple field name? Do you see the error while using the matched path as a dictionary key, printing the path or changing a value?',
  'click-typed-flag':
    'What value does the command receive when the flag is passed? Please include the option declaration and tell us if the symptom is in the prompt or help text.',
  'click-optional-value':
    'What should happen when the option appears by itself, with a value and when omitted? Could you share the exact option declaration?',
  'click-float-clamp':
    'What are the range bounds and input value? Are you seeing the wrong number, the wrong Python type or an issue with how it is displayed?',
  'click-exit-stderr':
    'What did the command write to each stream, which exit code did it return and what did you see in the captured output?',
  'click-parameter-source':
    'When is the parameter source missing? Please include where you read it during conversion or in the callback, and how the value was supplied.',
  'pydash-sample-size':
    'Is the result length wrong, or is the issue which items appear? What collection size, sample count and output did you expect?',
  'pydash-range-index':
    'What range, target and starting index did you use? Does converting the range to a list change the result?',
}
export const scopeQuestion = (probe: Probe) =>
  questions[probe.id] ?? 'Could you share the smallest failing input, expected output and actual result?'
