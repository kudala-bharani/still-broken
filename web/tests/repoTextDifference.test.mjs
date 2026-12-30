import assert from 'node:assert/strict'
import test from 'node:test'
import { textDifference } from '../src/repoTextDifference.ts'

const config = { base_label: 'Prior', target_label: 'Current' }
const side = (value) => ({ stable: true, outcome: { status: 'ok', value } })
const pair = (a, b) => ({ base: side(a), target: side(b), draft: { kind: 'observe' } })
const compare = (a, b) => textDifference(config, pair(a, b))

test('a space before a bracket is only marked extra if the entire suffix agrees', () => {
  const { index, rows } = compare('[x]', '[x ]')
  assert.equal(index, 2)
  assert.deepEqual(
    rows.map(({ label, name, code, extra }) => [label, name, code, extra]),
    [
      ['Prior', ']', 'U+005D', false],
      ['Current', 'Space', 'U+0020', true],
    ],
  )
  assert.equal(rows[1].before + rows[1].mark + rows[1].after, '[x␠]')
  assert.equal(compare('[x]', '[x }').rows[1].extra, false)
  assert.equal(compare('a  b', 'a b').rows[0].extra, true)
})

test('indices count Unicode code points without normalizing or discarding combining marks', () => {
  assert.equal(compare('🙂A', '🙂B').index, 1)
  const symbol = compare('🪴', '🪵')
  assert.equal(symbol.index, 0)
  assert.equal(symbol.rows[0].code, 'U+1FAB4')
  assert.equal(compare('é', 'e\u0301').index, 0)
  assert.equal(compare('e\u0301x', 'e\u0301y').index, 2)
  assert.equal(compare('e', 'e\u0301').rows[1].mark, '\\u{0301}')
})

test('empty strings, prefix differences and line endings preserve the exact boundary', () => {
  const empty = compare('', ' ')
  assert.equal(empty.index, 0)
  assert.equal(empty.rows[0].name, 'End of string')
  assert.equal(empty.rows[0].code, null)
  assert.equal(compare('end\n', 'end').rows[1].mark, '⟨end⟩')
  const { rows } = compare('a\t b\r\n', 'a\t b\n')
  assert.equal(rows[0].before, 'a\\t␠b')
  assert.equal(rows[0].mark, '\\r')
  assert.equal(rows[0].after, '\\n')
  assert.equal(rows[1].mark, '\\n')
  assert.equal(compare('a\u00a0', 'a ').rows[0].name, 'Non-breaking space')
})

test('context stays short without splitting escapes or exposing direction controls', () => {
  const prefix = '🪴'.repeat(5000) + '\\␠\u200b'
  const suffix = '\u2066'.repeat(100)
  const { rows } = textDifference(
    { ...config, base_label: 'A\u202eB' },
    pair(prefix + '\u202e' + suffix, prefix + 'x' + suffix),
  )
  assert.equal(rows[0].label, 'A\\u{202E}B')
  assert.equal(rows[0].mark, '\\u{202E}')
  assert.equal(rows[0].before, '…\\u{2420}\\u{200B}')
  assert.equal(rows[0].after, '\\u{2066}\\u{2066}…')
  assert.doesNotMatch(JSON.stringify(rows), /\p{Bidi_Control}/u)
})

test('a single observation uses the typed expectation and ignores Python display text', () => {
  const draft = { kind: 'value', literal: "'display only'", expected: { status: 'ok', value: 'a\n' } }
  const result = { base: side('a'), target: null, draft }
  const difference = textDifference(config, result)
  assert.equal(difference.rows[1].label, 'Expected')
  assert.equal(difference.rows[1].code, 'U+000A')
  assert.equal(textDifference(config, { ...result, base: side('a\n') }), null)
  for (const patch of [
    { expected: null },
    { kind: 'observe' },
    { kind: 'exception' },
    { expected: { status: 'ok', value: 5 } },
  ]) {
    assert.equal(textDifference(config, { ...result, draft: { ...draft, ...patch } }), null)
  }
})

test('equal strings, mixed types, exceptions and unstable runs add no comparison', () => {
  for (const value of ['same', null, [], 3, false, { $kind: 'bytes', hex: '6162' }]) {
    assert.equal(compare('same', value), null)
    assert.equal(compare(value, 'same'), null)
  }
  const result = pair('a', 'b')
  result.draft = { kind: 'value', expected: { status: 'ok', value: 'different' } }
  for (const target of [
    { ...side('b'), stable: false },
    { stable: true, outcome: { status: 'exception', exception: 'ValueError' } },
    { stable: false, outcome: null },
  ]) {
    assert.equal(textDifference(config, { ...result, target }), null)
    assert.equal(textDifference(config, { ...result, base: target }), null)
  }
})
