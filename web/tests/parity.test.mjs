import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'

const root = new URL('../../', import.meta.url)
const read = (path) => readFileSync(new URL(path, root), 'utf8')

function pythonReference(texts) {
  const script = `
import json, sys
from dataclasses import asdict
from scripts.export_ranker import export_ranker
from stillbroken.planner._ranker import model

rows = [[asdict(m) for m in model().rank(text)] for text in json.load(sys.stdin)]
json.dump([export_ranker(), rows], sys.stdout, allow_nan=False)
`
  const result = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c', script], {
    cwd: fileURLToPath(root),
    encoding: 'utf8',
    input: JSON.stringify(texts),
    maxBuffer: 8 * 1024 * 1024,
  })
  if (result.error) throw result.error
  assert.equal(result.status, 0, result.stderr)
  return JSON.parse(result.stdout)
}

test('offline ranker matches Python across 190 benchmark reports and edge cases', (t) => {
  const reports = ['cases', 'holdout', 'validation'].flatMap((suite) =>
    JSON.parse(read('benchmarks/' + suite + '.json')).map(({ id, text }) => [suite + '/' + id, text]),
  )
  assert.equal(reports.length, 190)
  reports.push(
    ['blank', ''],
    ['reordered tie', 'update mixes\nmixes update'],
    ['short', '   0\nflag  '],
    ['unknown', '💡 ξυζ １２３ 🙂'],
    ['inherited keys', 'constructor __proto__ prototype toString constructor'],
    ['only URL', 'https://example.org/flag-value-' + 'a'.repeat(250)],
    ['adjacent URL', 'v1.0.0https://example.org/path?flag=value#123 and sample'],
    ['normalization', 'ＦｌｏａｔRange(clamp=True) #１２３ v8.3.1+local\nzero 0 0.0 x0 １０'],
    ['line breaks', '  typed flag value\x85sample size returns zero\u2028  exit stderr\u001dindex update '],
    ['duplicates', 'Click option flag_value=True\r\n'.repeat(20) + 'get_parameter_source fails'],
    ['long window', '🧪'.repeat(215) + 'Negative indices failed. ' + '🔧'.repeat(140) + 'Sample size 0'],
    ['window limit', Array.from({ length: 40 }, (_, i) => 'option string ' + i).join('\n') + '\nflag_value'],
    ['4000 characters', 'stack frame '.repeat(330) + 'Sample size zero should return zero'.padEnd(40)],
  )

  // Load as a classic script with no DOM, network, or storage APIs.
  const context = {}
  runInNewContext(read('web/tour/ranker.js'), context)
  const [model, expected] = pythonReference(reports.map(([, text]) => text))
  assert.equal(model.labels.length, 12)
  assert.equal(expected.length, reports.length)
  let maxError = 0
  reports.forEach(([id, text], index) => {
    const actual = context.rankReport(model, text)
    const reference = expected[index]
    assert.equal(actual.length, 12, id)
    assert.equal(actual[0].probe_id, reference[0].probe_id, id + ' top match')
    reference.forEach((row, i) => {
      const where = id + ' rank ' + (i + 1)
      assert.equal(actual[i].probe_id, row.probe_id, where)
      assert.equal(actual[i].excerpt, row.excerpt, where)
      for (const field of ['score', 'nearest', 'classifier']) {
        const error = Math.abs(actual[i][field] - row[field])
        assert.ok(error <= 1e-12, where + ' ' + field + ' absolute error ' + error)
        maxError = Math.max(maxError, error)
      }
    })
  })
  t.diagnostic(reports.length + ' reports × 12 ranked labels. Maximum absolute error ' + maxError)
})
