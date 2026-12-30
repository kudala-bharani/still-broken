import assert from 'node:assert/strict'
import test from 'node:test'
import { repoSummary } from '../src/repoSummary.ts'

// Synthetic evidence. The note must read only the approved call, typed result and selected metadata.
function sample() {
  const config = {
    base: { digest: '1'.repeat(64) },
    runner: { backend: 'macos', detail: 'omit runner diagnostics' },
    token: 'omit token',
    base_label: 'omit local label',
  }
  const result = {
    verdict: 'observed',
    receipt: { sha256: 'a'.repeat(64) },
    receipt_text: 'omit raw receipt',
    draft: {
      call: "tools.name('sample')",
      kind: 'observe',
      literal: '',
      at: { path: 'omit file', doc: 'omit docs' },
    },
    base: {
      stable: true,
      outcome: { status: 'ok', value: 'sample' },
      detail: "'sample'",
      attempts: [{ detail: 'omit log' }, { detail: 'omit log' }],
    },
    target: null,
  }
  return { config, result }
}

test('summaries distinguish observation from a passing test and omit unrelated context', () => {
  const { config, result } = sample()
  const note = repoSummary(config, result)
  assert.match(note, /Expected\s+observation only/)
  assert.match(note, /Base\s+'sample' · 2\/2 agree · test not run/)
  assert.match(note, /same snapshot and macOS sandbox/)
  assert.ok(note.includes(result.receipt.sha256))
  assert.doesNotMatch(note, /Target|test passed|omit|fixed/i)
})

test('literal punctuation stays inside one code block without mentions, tags or directional controls', () => {
  const { config, result } = sample()
  const value = '@team <sample> & ```\n### other heading\r~~~\u202e\u2028'
  result.draft.call = "tools.name('" + value + "')"
  result.draft.kind = 'value'
  result.draft.literal = value
  result.base.detail = value
  const note = repoSummary(config, result)
  assert.equal(note.match(/```/g).length, 2)
  assert.equal(note.match(/^###/gm).length, 1)
  assert.doesNotMatch(note, /[@<>&~\r\u202e\u2028]/)
  assert.ok(note.includes('\\x40team'))
  assert.ok(note.includes('\\x60\\x60\\x60\\x0a'))
})

test('comparison operators remain executable and quoted angle brackets stay escaped', () => {
  const { config, result } = sample()
  for (const op of ['<', '<=', '>', '>=']) {
    const call = "shiftlog.elapsed_minutes('23:45', '00:15') " + op + ' 0'
    result.draft.call = call
    const note = repoSummary(config, result)
    assert.ok(note.includes('Call      ' + call + '\n'))
    result.draft.call = "tools.name('😄 can\\'t < hide >') " + op + ' "a > b < c"'
    const line = repoSummary(config, result)
      .split('\n')
      .find((line) => line.startsWith('Call '))
    assert.equal(line, "Call      tools.name('😄 can\\'t \\x3c hide \\x3e') " + op + ' "a \\x3e b \\x3c c"')
  }
})

test('sensitive paths and recognizable credentials are omitted even inside approved literals', () => {
  const { config, result } = sample()
  result.draft.call = "tools.name('/Users/someone/report')"
  result.draft.kind = 'value'
  result.draft.literal = "'C:\\\\Users\\\\someone\\\\report'"
  result.base.detail = "{'token': 'example-only'}"
  const note = repoSummary(config, result)
  assert.equal(note.match(/\[private value omitted\]/g).length, 3)
  assert.doesNotMatch(note, /someone|example-only|report/)
})

test('large values are visibly shortened and never crowd out the receipt', () => {
  const { config, result } = sample()
  result.draft.call = "tools.name('" + 'a'.repeat(32000) + "')"
  result.draft.kind = 'value'
  result.draft.literal = '😀'.repeat(2000)
  result.base.detail = '\\'.repeat(32000)
  const note = repoSummary(config, result)
  assert.ok(note.length < 1500)
  assert.ok(note.includes('[shortened]'))
  assert.ok(note.includes(result.receipt.sha256))
})

test('preserves exception types and distinguishes test evidence from a saved receipt comparison', () => {
  const { config, result } = sample()
  result.draft.kind = 'exception'
  result.draft.literal = 'ValueError'
  result.base.outcome = { status: 'exception', exception: 'ValueError' }
  result.base.detail = 'omit exception text'
  result.test = { source: 'omit source', replays: { base: { result: 'pass' } } }
  result.verdict = 'matched'
  result.replayed = false
  result.replay_sha256 = 'd'.repeat(64)
  config.replay = { source: 'characterization', draft: result.draft }
  config.support = {
    base: { caveated: true, added: ['omit path'], wheels: [{ filename: 'omit wheel' }] },
  }
  const note = repoSummary(config, result)
  assert.equal(note.match(/raises ValueError/g).length, 2)
  assert.match(note, /test passed/)
  assert.match(note, /Could not confirm the saved receipt `d{12}`/)
  assert.match(note, /Exploratory run.*generated version files and local dependency wheels/)
  assert.match(note, /saved example whose expected result was measured on the target/)
  assert.doesNotMatch(note, /omit/)
})

test('matching a saved check never attributes a manually entered answer to the target', () => {
  const { config, result } = sample()
  result.draft.kind = 'value'
  result.draft.literal = "'sıfır'"
  result.draft.call = "num2words.num2words(0, lang='tr')"
  config.replay = { source: 'characterization', draft: { ...result.draft } }
  const note = repoSummary(config, result)
  assert.match(note, /matches a saved example whose expected result was measured on the target/)
  assert.doesNotMatch(note, /The expectation came from the target/i)
  result.draft.literal = "'zero'"
  assert.doesNotMatch(repoSummary(config, result), /measured on the target/)
})

test('failed observations use a fixed explanation and omit worker diagnostics', () => {
  const { config, result } = sample()
  result.verdict = 'inconclusive'
  result.base.stable = false
  result.base.outcome = null
  result.base.detail = 'omit debug output'
  result.guidance = { issues: [{ side: 'base', kind: 'import', imports: [{ path: 'omit source' }] }] }
  const note = repoSummary(config, result)
  assert.match(note, /could not import the package · 2 attempts, no stable result · test not run/)
  assert.match(note, /Check the package root and required dependencies/)
  assert.doesNotMatch(note, /omit|test passed|2\/2 agree/)
})
