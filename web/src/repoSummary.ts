import type { Guidance, RepositoryConfig, Result, Side, Verdict } from './repoApi'
import { scopeText, sourceText, type Origin } from './repoOrigin.ts'

const conclusions: Record<Verdict, string> = {
  changed_to_expected: 'Only the target matched the expectation for this input.',
  changed_away: 'Only the base matched the expectation for this input.',
  different: 'The outcomes differ for this input. Check which behavior is intended.',
  matched: 'The expectation held for this input on every checked snapshot.',
  missed: 'The expectation failed for this input on every checked snapshot.',
  observed: 'The observation repeated for this input. Confirm the intended outcome.',
  unchanged: 'Both snapshots produced the same outcome for this input.',
  inconclusive: 'The evidence is incomplete for this input.',
}
const issues: Record<Guidance['issues'][number]['kind'], [reason: string, action: string]> = {
  import: ['could not import the package', 'Check the package root and required dependencies.'],
  unsupported: ['unsupported return value', 'Try observing a single public attribute or the return type.'],
  signature: ['call unavailable or incompatible', 'Check the call signature in each snapshot.'],
  unstable: ['attempts disagreed', 'Check for randomness, time dependence or shared state.'],
  runtime: ['worker could not execute the call', 'Check the runner setup and simplify the call.'],
  replay: ['independent test inconclusive', 'Compare the generated test with the measured outcome.'],
  other: ['no reliable observation', 'Inspect the worker evidence before relying on this result.'],
}

// The server already checks credentials. Omit whole fields that resemble private
// paths, addresses or credentials, and keep the remaining literals inside one fence.
const privatePath =
  /(?:^|[\s"'(=,:{\[])(?:[a-z]:[\\/]|(?:~|\.\.?)?\/|\\\\)|https?:\/\/|[\w.+-]{1,80}@[\w.-]+\.[a-z]{2,}/i
const credential =
  /(?:password|secret|api[_-]?key|token|authorization|private[_-]?key)["']?\s*[:=]|bearer\s+|-----BEGIN |gh[pousr]_|github_pat_|sk-[\w-]{24,}|AKIA[A-Z0-9]{16}/i

function literal(value: string, limit = 160, expression = false) {
  if (privatePath.test(value) || credential.test(value)) return '[private value omitted]'
  let text = ''
  let quote = ''
  let escaped = false
  let index = 0
  for (const char of value) {
    // The server renders calls with repr() literals and space-delimited predicates.
    // Keep <, >, <= and >= as Python operators only outside a quoted value.
    const operator =
      expression &&
      !quote &&
      (char === '<' || char === '>') &&
      value[index - 1] === ' ' &&
      (value[index + 1] === ' ' || value.startsWith('= ', index + 1))
    if (expression) {
      if (escaped) escaped = false
      else if (quote && char === '\\') escaped = true
      else if (char === quote) quote = ''
      else if (!quote && (char === '"' || char === "'")) quote = char
    }
    index += char.length
    let next = char
    if (!operator && /[\x60@<>&~\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(char)) {
      // Python escapes preserve the value of pasted string literals.
      const code = char.codePointAt(0)!
      const width = code <= 255 ? 2 : code <= 65535 ? 4 : 8
      next = (width === 2 ? '\\x' : width === 4 ? '\\u' : '\\U') + code.toString(16).padStart(width, '0')
    }
    if (text.length + next.length > limit) return text + '… [shortened]'
    text += next
  }
  return text
}

function digest(value?: string, length = 64) {
  return value && /^[a-f0-9]{64}$/.test(value) ? value.slice(0, length) : 'unavailable'
}
function observation(result: Result, side: Side, key: 'base' | 'target', hash?: string) {
  const issue = result.guidance?.issues.find((row) => row.side === key)
  const count = side.attempts.length
  const stable = side.stable && side.outcome
  // Only stable outcomes have a canonical Python representation in detail.
  // Worker diagnostics and individual attempts never enter the handoff.
  const actual = stable
    ? stable.status === 'exception'
      ? 'raises ' + literal(stable.exception)
      : literal(side.detail)
    : issues[issue?.kind ?? 'other'][0]
  const repeats = stable ? count + '/' + count + ' agree' : count + ' attempts, no stable result'
  const test = result.test?.replays[key]?.result
  const status = test === 'pass' ? 'passed' : test === 'fail' ? 'failed' : test ? 'inconclusive' : 'not run'
  return [
    key === 'base' ? 'Base      ' + actual : 'Target    ' + actual,
    repeats,
    'test ' + status,
    'snapshot ' + digest(hash, 12),
  ].join(' · ')
}

/** A bounded, local Markdown note. Only the explicit clipboard action shares it. */
export function repoSummary(config: RepositoryConfig, result: Result, source: Origin = 'unknown'): string {
  const { draft, base, target } = result
  const expected =
    draft.kind === 'observe'
      ? 'observation only'
      : (draft.kind === 'exception' ? 'raises ' : '') + literal(draft.literal)
  const lines = [
    '### Reproduction check',
    '',
    conclusions[result.verdict],
    '',
    '```text',
    'Call      ' + literal(draft.call, 360, true),
    'Expected  ' + expected,
  ]
  if (draft.kind !== 'observe') {
    lines.push('Source    ' + sourceText(source))
    const scope = scopeText(source, draft)
    if (scope) lines.push('Scope     ' + scope)
  }
  lines.push(observation(result, base, 'base', config.base.digest))
  if (target) lines.push(observation(result, target, 'target', config.target?.digest))
  lines.push('```', '')

  if (result.verdict === 'inconclusive') {
    lines.push(issues[result.guidance?.issues[0]?.kind ?? 'other'][1])
  }
  if (config.replay?.source === 'assisted') {
    lines.push('This case uses a later assisted setup and does not count toward the first-attempt score.')
  }
  if (config.replay?.source === 'characterization') {
    const saved = config.replay.draft
    if (saved.call === draft.call && saved.kind === draft.kind && saved.literal === draft.literal) {
      lines.push(
        'This check matches a saved example whose expected result was measured on the target. Confirm it against the report.',
      )
    }
  }
  const setup = Object.values(config.support ?? {}).filter((side) => side?.caveated)
  if (setup.length) {
    const extras = []
    if (setup.some((side) => side.mode === 'distribution_metadata'))
      extras.push('synthetic distribution metadata')
    if (setup.some((side) => side.mode === 'rendered_tables')) extras.push('generated dictionary modules')
    if (setup.some((side) => side.mode === 'literal_tables')) extras.push('oversized literal dictionaries')
    // Older setup records lack a mode. Metadata can also sit on top of
    // version-file support, with one extra metadata file in the combined list.
    if (
      setup.some((side) =>
        side.mode === 'distribution_metadata'
          ? side.added.length > 1
          : (!side.mode || side.mode === 'version_files') && side.added.length,
      )
    )
      extras.push('generated version files')
    if (setup.some((side) => side.wheels?.length)) extras.push('local dependency wheels')
    lines.push('Exploratory run. Use the same ' + (extras.join(' and ') || 'checkout setup') + '.')
  }
  if (config.base.truncated || config.target?.truncated) lines.push('The source index was incomplete.')
  if (result.replayed !== undefined) {
    lines.push(
      (result.replayed ? 'Matched' : 'Could not confirm') +
        ' the saved receipt `' +
        digest(result.replay_sha256, 12) +
        '`.',
    )
  }
  const backend = config.runner.backend
  const runner =
    backend === 'macos'
      ? 'macOS sandbox'
      : backend === 'podman'
        ? 'Podman'
        : backend === 'docker'
          ? 'Docker'
          : 'isolation backend'
  lines.push(
    'Replay in Still Broken with the same ' + (target ? 'snapshots' : 'snapshot') + ' and ' + runner + '.',
    '',
    'Receipt SHA-256 `' + digest(result.receipt.sha256) + '`',
  )
  return lines.join('\n')
}
