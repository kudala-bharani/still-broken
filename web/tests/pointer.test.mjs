import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { featureNames, features, pointTo } from '../src/pointer.ts'

const dataset = (file) =>
  JSON.parse(readFileSync(new URL('../../benchmarks/' + file, import.meta.url), 'utf8'))
const trained = dataset('coverage-ranking-model.json')
const query = { title: 'CliRunner missing stdin attributes', body: 'When using stdin, no name is visible.' }
const stream = {
  name: 'test_file_stdin_attrs',
  node: 'tests/io.py::test_file_stdin_attrs',
  matches: ['stdin', 'name'],
  keyword_rank: 2,
  dense_rank: 1,
}
const args = {
  name: 'test_option_value',
  node: 'tests/opts.py::test_option_value',
  matches: ['option'],
  keyword_rank: 1,
  dense_rank: 4,
}
const tied = { bias: 0, weights: featureNames.map(() => 0), threshold: 0.5 }

test('no highlights for empty lists, incompatible feature counts or scores below threshold', () => {
  const leaders = { keyword: [], dense: [stream], hybrid: [] }
  assert.equal(pointTo(query, { keyword: [], dense: [], hybrid: [] }, trained.model), undefined)
  assert.equal(pointTo(query, leaders, { ...tied, weights: [1] }), undefined)
  assert.equal(pointTo(query, leaders, { ...tied, threshold: 0.500001 }), undefined)
  assert.equal(pointTo(query, leaders, tied).method, 'dense')
})

test('one candidate per distinct leading test, stable order for ties and bounded features', () => {
  const leaders = { keyword: [args, stream], dense: [stream], hybrid: [stream] }
  assert.deepEqual(featureNames, trained.names)
  const rows = features(query, leaders)
  assert.deepEqual(
    rows.map((r) => r.method),
    ['keyword', 'dense'],
  )
  assert.deepEqual(
    rows.map((r) => r.values[featureNames.indexOf('rank agreement')]),
    [0, 0.5],
  )
  assert.equal(pointTo(query, leaders, tied).hit.node, args.node)
  for (const row of rows) {
    assert.equal(row.values.length, featureNames.length)
    assert.ok(row.values.every((x) => Number.isFinite(x) && Math.abs(x) <= 1))
  }
  const sparse = features(
    { title: '', body: '' },
    { keyword: [{ ...args, name: 'test', matches: [] }], dense: [], hybrid: [] },
  )
  assert.ok(sparse[0].values.every(Number.isFinite))
})

test('issue numbers, file paths in links and arbitrary test IDs do not change feature values', () => {
  const vector = (id, node) =>
    features(
      { ...query, body: query.body + ' See #' + id + ' https://github.com/org/name/issues/' + id },
      { keyword: [], dense: [{ ...stream, node }], hybrid: [] },
    )[0].values
  assert.deepEqual(vector(231, 'stream'), vector(123, 'other'))
  assert.equal(vector(231, 'id')[featureNames.indexOf('code in report')], 0)
  assert.equal(
    features({ ...query, body: '>>> value' }, { keyword: [stream], dense: [], hybrid: [] })[0].values[
      featureNames.indexOf('code in report')
    ],
    1,
  )
})

test('recompute all fresh Click highlight decisions from the released numeric data', () => {
  const { leads, search } = dataset('coverage-routing.json')
  const { weights, bias, threshold } = trained.model
  let offered = 0
  let pairs = 0
  assert.equal(leads.length, 168)
  for (const row of leads) {
    let best = null
    let top = -1
    for (const key of new Set(['keyword', 'dense', 'hybrid'].map((m) => row.first[m]))) {
      if (key == null) continue
      const x = row.values[key]
      assert.equal(x.length, weights.length)
      pairs++
      const z = x.reduce((s, v, i) => s + v * weights[i], bias)
      const score = Number((1 / (1 + Math.exp(-z))).toFixed(6))
      if (score >= threshold && score > top) {
        top = score
        best = key
      }
    }
    assert.equal(best, row.highlight)
    if (best != null) offered++
  }
  assert.equal(pairs, 378)
  assert.equal(offered, 76)
  assert.equal(offered, search.methods.highlight.offered)
})
