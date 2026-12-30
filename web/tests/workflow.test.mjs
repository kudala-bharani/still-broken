import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { measure } from './workflow.mjs'
import { diffReports } from '../src/diffReports.ts'

test('local proposals through the editor, release workers and scope restrictions', (t) => {
  const actual = measure()
  const expected = JSON.parse(
    readFileSync(new URL('../../benchmarks/workflow-results.json', import.meta.url)),
  )
  assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected)
  t.diagnostic(
    `150 reports, ${actual.runs.length} plans, ${actual.release_rows} fresh release rows across three review policies.`,
  )
})

test('paired report highlights preserve every source character, including whitespace', () => {
  const pairs = JSON.parse(readFileSync(new URL('../../benchmarks/workflow-pairs.json', import.meta.url)))
  const extra = { clear: '   text\n💡 words   ', ambiguous: ' \ntext\n💡 and words\t' }
  for (const pair of [...pairs, extra]) {
    const result = diffReports(pair.clear, pair.ambiguous)
    for (const side of ['clear', 'ambiguous']) {
      assert.equal(result[side].map((s) => s.text).join(''), pair[side])
    }
    if (pair.id === 'p18') {
      assert.match(result.clear.find((s) => s.changed).text, /whole line/)
      assert.match(result.ambiguous.find((s) => s.changed).text, /final newline/)
    }
  }
})
