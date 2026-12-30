import { sameInput, type Analysis, type Input, type Plan } from './repoApi.ts'
import type { Report } from './types'

// A choice belongs to this editor session. Identical test bytes can result from
// a report, manual entry or a measured output, so never infer it from a receipt.
export type MeasuredSide = 'base' | 'target'
export type EditorReport = Pick<Report, 'title' | 'body'> & { issueUrl?: string }
type OtherSource = MeasuredSide | 'count' | 'manual' | 'saved' | 'reused' | 'unknown' | 'unlinked'
export type Choice = Plan | OtherSource
export type Origin =
  OtherSource | { line: number; end: number; observation?: NonNullable<Plan['result_source']>['observation'] }

export function importedIssue(report: Report, requested: string) {
  const url = report.url
  if (
    !url ||
    !/^https:\/\/github\.com\/[a-zA-Z0-9-]{1,39}\/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}\/issues\/[1-9][0-9]{0,9}$/.test(
      url,
    ) ||
    url !== 'https://github.com/' + report.repository + '/issues/' + report.number ||
    requested.split(/[?#]/, 1)[0].replace(/\/$/, '') !== url
  )
    return undefined
  return url
}

export function selectedPlan(choice: Choice, analysis: Analysis | undefined, input: Input) {
  if (typeof choice === 'string' || !analysis) return
  if (choice === analysis.plan && analysis.draft && sameInput(input, analysis.draft)) return choice
  return analysis.alternatives.find((alt) => alt === choice && sameInput(input, alt))
}

export function reportLines(report: Report) {
  return [report.title, report.body]
    .map((field) => field.trim())
    .filter(Boolean)
    .join('\n\n')
    .replace(/\r\n?/g, '\n')
    .split('\n')
}

// Only coordinates and a fixed observation type go into the handoff. Verify
// them against the same normalized title and body that the planner saw.
export function expectationOrigin(choice: Choice, analysis: Analysis | undefined, input: Input): Origin {
  if (typeof choice === 'string') return choice
  const plan = selectedPlan(choice, analysis, input)
  if (!analysis || !plan?.expected) return 'unknown'
  const ref = plan.result_source
  if (!plan.basis?.trim()) return 'unlinked'
  const lines = reportLines(analysis.report)
  let line = ref?.line ?? plan.line
  let end = ref?.end ?? line + plan.basis.split('\n').length - 1
  if (!ref && plan.basis !== plan.evidence) {
    const text = lines.join('\n')
    const at = text.indexOf(plan.basis)
    if (at < 0 || at !== text.lastIndexOf(plan.basis)) return 'unlinked'
    line = text.slice(0, at).split('\n').length
    end = line + plan.basis.split('\n').length - 1
  }
  if (
    !Number.isSafeInteger(line) ||
    !Number.isSafeInteger(end) ||
    line < 1 ||
    end < line ||
    end > lines.length
  )
    return 'unlinked'
  const excerpt = lines.slice(line - 1, end).join('\n')
  if (ref ? excerpt !== plan.basis : !excerpt.includes(plan.basis)) return 'unlinked'
  return { line, end, observation: ref?.observation }
}

export function sourceText(source: Origin) {
  switch (source) {
    case 'count':
      return 'You chose the report’s stated count. This checks only how many items the call yields.'
    case 'manual':
      return 'Entered manually.'
    case 'base':
      return 'Copied from the measured base result. Confirm the intended behavior.'
    case 'target':
      return 'Copied from the measured target result. Confirm the intended behavior.'
    case 'saved':
      return 'From the saved case.'
    case 'reused':
      return 'Copied from a receipt as a new draft. Original source unknown.'
    case 'unknown':
      return 'Original source unknown. Saved runs don’t record how the expectation was chosen.'
    case 'unlinked':
      return 'Planner suggestion without a verified report citation.'
    default: {
      if (!Number.isSafeInteger(source.line) || !Number.isSafeInteger(source.end))
        return 'Planner suggestion without a verified report citation.'
      return source.line === source.end
        ? 'Proposed from report line ' + source.line + '.'
        : 'Proposed from report lines ' + source.line + '–' + source.end + '.'
    }
  }
}

export function scopeText(source: Origin, draft: Input) {
  if (draft.kind === 'exception') return 'Checks the exception class name only.'
  const mode = typeof source === 'object' ? source.observation : undefined
  const call = draft.call
  const slice = /\[(\d+):(\d+)\]$/.exec(call)
  if (slice)
    return `Checks only the slice [${slice[1]}:${slice[2]}]. Positions start at 0 and exclude the end index.`
  if (mode === 'lines' || (call.startsWith('str(') && call.endsWith(').splitlines()')))
    return 'Compares displayed lines only. Line endings and one final line break are ignored.'
  if (mode === 'non_none' || call.endsWith(' is not None'))
    return 'Checks only whether the call returns a value other than None.'
  if (mode === 'text' || (call.startsWith('str(') && call.endsWith(')') && !call.includes(') ')))
    return 'Compares displayed text only. The return type is unchecked.'
  if (mode === 'sql') return 'Compares the SQL text returned by the final method.'
  if (call.startsWith('type(') && call.endsWith(').__name__')) return 'Checks the class name only.'
  if (call.startsWith('len(') && call.endsWith(')') && !call.includes(') ')) return 'Checks the length only.'
}
