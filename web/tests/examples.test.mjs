import assert from 'node:assert/strict'
import test from 'node:test'
import { copyDiff, readoutDiff, shortDiff, suggestedPair } from '../src/readoutDiff.ts'
import { exampleMarkdown, groups, headline, finding } from '../src/examplesApi.ts'

const rows = (readings) => {
  const valid = readings.filter((x) => x != null)
  const distinct = new Set(valid).size
  return {
    observed: valid.length,
    distinct,
    distinct_without_paths: distinct,
    releases: readings.map((observation_id, i) => ({
      version: '1.0.' + i,
      result: observation_id ? { value: 1 } : null,
      error: observation_id ? null : 'error',
      observation_id,
      exact_json: observation_id ? '{"value":' + observation_id + '}' : null,
      sha256: '00',
    })),
    spec: { path: 'sample', data: { descriptive: 'a\n\n### heading' } },
    digest: 'abc',
    package: 'pydash',
    python: '3.12.14',
    repeats: 3,
  }
}
test('groups compare typed evidence and retain nonmonotonic changes', () => {
  const result = rows(['1', '1', '1.0', '1'])
  assert.deepEqual(
    groups(result).map((g) => g.length),
    [2, 1, 1],
  )
  assert.equal(finding(result), 'First observed change at 1.0.2')
  assert.match(exampleMarkdown(result), /\{"value":1\.0\}/)
  assert.doesNotMatch(exampleMarkdown(result), /^### heading/m)
})
test('missing rows do not imply a precise boundary and path-only changes stay separate', () => {
  assert.equal(finding(rows([null, null])), 'No release returned a reliable observation')
  assert.equal(finding(rows(['1', null, '1.0'])), '2 distinct observations')
  assert.equal(
    finding({ ...rows(['1', '1.0']), distinct_without_paths: 1 }),
    'Only the rendered paths differ',
  )
  assert.equal(finding(rows(['1', null])), 'One release measured')
})
test('observations distinguish faults, failed attempts, empty matches and two parsers', () => {
  assert.equal(headline({ exception: 'KeyError' }), 'KeyError')
  assert.equal(headline(null), 'No reliable observation')
  assert.equal(headline({ value: { core: { matches: [] } } }), '0 matches')
  assert.equal(
    headline({ value: { core: { exception: 'TypeError' }, extended: { matches: [1] } } }),
    'Core · TypeError  /  Extended · 1 match',
  )
  assert.equal(headline({ value: { stderr: '' } }), 'Separate stderr available')
})

test('exports preserve input ordering, number types and the user expectation', () => {
  const report = exampleMarkdown(
    {
      ...rows(['1', '1.0']),
      spec: { data: { 2: 2, 10: 1 } },
      exact_inputs: { data: '{"10":1.0,"2":2}' },
      matching: ['1.0.1'],
    },
    { value: 1, literal_json: '1.0', evidence: 'unrelated-source-text' },
  )
  assert.ok(report.includes('{"10":1.0,"2":2}'))
  assert.ok(report.includes('    1.0\n'))
  assert.match(report, /Exact typed matches on 1\.0\.1/)
  assert.doesNotMatch(report, /unrelated-source-text/)
})

test('mapping keys cannot be mistaken for an exception, parser result or exit code', () => {
  const obj = { value: { exception: 'TypeError', exit_code: 4, core: { matches: [] } } }
  assert.equal(headline(obj, 'pydash'), 'Returned object')
  assert.equal(headline({ value: { shared: true } }, 'pydash'), 'Returned object')
  assert.equal(headline({ value: true }, 'pydash'), 'true')
  assert.equal(
    headline({ value: false }, 'pydash', { observe: { shared_key: 'a' } }),
    'Nested value independent',
  )
  assert.equal(headline({ exception: 'ValueError' }, 'pydash'), 'ValueError')
  assert.equal(
    headline({ value: { stderr_accessible: true, exit_code: 0 } }, 'click'),
    'Separate stderr available',
  )
})

test('headlines describe only the requested observer and avoid leaking rendered code', () => {
  const show = (value, pkg, spec) => headline({ value }, pkg, spec)
  assert.equal(
    show({ sampler: 'uniform', lower: 0, upper: 0.5 }, 'pydash', { observe: 'bounds' }),
    'uniform · 0 to 0.5',
  )
  assert.equal(show([], 'pydash', { observe: 'attempts' }), 'No callback calls')
  assert.equal(show({ occurrence: null }, 'python-dateutil', {}), 'No occurrence')
  assert.equal(
    show({ cases: [{ value: { iso: '2025' } }, { exception: 'ValueError' }] }, 'python-dateutil', {}),
    '2 inputs · 1 exception',
  )
  assert.equal(show({ formatted: '2025-03-04' }, 'python-dateutil', {}), 'Formatted · 2025-03-04')
  assert.equal(
    show({ display_exception: 'ValueError' }, 'python-dateutil', {}),
    'Parsed · display raised ValueError',
  )
  assert.equal(show({ constructed: true }, 'python-dateutil', { operation: 'rrulestr' }), 'Rule accepted')
  assert.equal(
    show({ paced: { exception: 'ZeroDivisionError' } }, 'click', { function: 'progress_trace' }),
    'Paced · ZeroDivisionError',
  )
  assert.equal(
    show({ is_command: true, name: 'build' }, 'click', { operation: 'command_name' }),
    'Command · build',
  )
  assert.equal(
    show(
      { bound_before_invoke: { captured_output: '' }, bound_during_invoke: { captured_output: 'text' } },
      'click',
      { function: 'runner_stream' },
    ),
    'Only new binding captured',
  )
  assert.equal(show({ occurrences: ['2016-01-30'] }, 'python-dateutil', {}), '1 occurrence')
  assert.equal(
    show({ observed: 0, iso: '2016-01-30' }, 'python-dateutil', { observe: 'utcoffset' }),
    'utcoffset · 0 s',
  )
  assert.equal(
    show({ type: 'Choice', constructed: true }, 'click', { action: 'public_api' }),
    'Choice created',
  )
  assert.equal(show({ constructed: true }, 'click', { action: 'runner' }), 'Runner created')
  assert.equal(show({ text: '<svg>hello</svg>' }, 'click', { action: 'public_api' }), 'Text returned')
  assert.equal(show({ text: '<foo>' }, 'pydash', {}), 'Returned object')
})

test('comparison defaults to a measured reported release or the first observed change', () => {
  const data = rows([null, '1', '1', '1.0', '1.0']).releases
  const pair = (ver) => suggestedPair(data, ver).map((r) => r.version)
  assert.deepEqual(pair(), ['1.0.2', '1.0.3'])
  assert.deepEqual(pair('1.0.1'), ['1.0.1', '1.0.4'])
  assert.deepEqual(pair('1.0.4'), ['1.0.3', '1.0.4'])
  assert.deepEqual(pair('1.0.0'), ['1.0.2', '1.0.3'])
  assert.equal(suggestedPair(data.slice(0, 2)), null)
  assert.match(copyDiff(data[1], data[3], 'abc'), /\+ \{"value":1\.0\}/)
  assert.match(copyDiff(data[1], data[2], 'abc'), /same typed observation/)
})

test('line changes preserve exact types, order, empty lines and escaped values', () => {
  for (const [a, b] of [
    ['{\n  "x":1\n}', '{\n  "x":1.0\n}'],
    ['a\na\nb\n', 'b\na\n\nb\n'],
    ['hello\n', 'hello'],
    ['a\nb\nb\nc\n', 'a\nb\nd\n'],
    ['3\n2\n1', '1\n2\n3'],
    ['same', 'same'],
    ['a\n'.repeat(920), 'b\n'.repeat(700)],
  ]) {
    const parts = readoutDiff(a, b)
    const omit = (k) =>
      parts
        .filter((p) => p.kind !== k)
        .map((p) => p.text)
        .join('\n')
    assert.equal(omit('add'), a)
    assert.equal(omit('remove'), b)
  }
  const deltas = shortDiff(readoutDiff('top\none\ntwo\nthree\nend', 'top\none\ntwo\nfour\nend'))
  assert.equal(deltas[0].kind, 'gap')
  assert.deepEqual(
    deltas.filter((p) => p.kind === 'add').map((p) => p.text),
    ['four'],
  )
})
