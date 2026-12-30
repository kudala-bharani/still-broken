import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { gzipSync } from 'node:zlib'

const root = new URL('../../', import.meta.url)
const source = readFileSync(new URL('web/tour/search.js', root), 'utf8')

function reference(reports) {
  const script = `
import gzip, json, sys
from scripts.export_search import export_search
from stillbroken.related import related

rows = [
    related({"package": package, "report": {"title": title, "body": body}})
    for package, title, body in json.loads(gzip.decompress(sys.stdin.buffer.read()))
]
json.dump([export_search(), rows], sys.stdout, separators=(",", ":"), allow_nan=False)
`
  const child = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c', script], {
    cwd: fileURLToPath(root),
    encoding: 'utf8',
    // Keep the repeated 32,000-character boundary fixtures within one pipe buffer.
    input: gzipSync(JSON.stringify(reports)),
    maxBuffer: 8 * 1024 * 1024,
    timeout: 30000,
  })
  if (child.error) throw child.error
  assert.equal(child.status, 0, child.stderr)
  return JSON.parse(child.stdout)
}

// Original prompts and synthetic inputs, independent of the retrieval study.
const examples = {
  click: [
    [
      'Hidden commands show in shell completions',
      'Autocompleting a subcommand in fish gives hidden choices.',
    ],
    ['Prompt ignores EnvironmentVariable', 'Set an environment variable, invoke --name and read stdin.'],
    ['Colour wrapping in --help', 'Long option aliases are formatted at different terminal widths.'],
    ['CliRunner raises an exception', 'The command line writes both stderr and stdout to one stream.'],
    ['ParameterSource conversion', 'Arguments parsed as bool instead of the default integer value.'],
    ['--verbose', 'A repeated flag with a missing value loses its count.'],
    ['Path conversion error', 'Allow files only when the path exists.'],
    ['Prompt', 'Output '.repeat(60) + ' bytes interrupted while reading a hidden password.'],
    ['', 'test_deprecated_empty_help_no_leading_space'],
    ['tests/test_arguments.py::test_nargs_envvar', ''],
    ['test_nargs_envvar', 'Hidden shell completion'],
  ],
  'jsonpath-ng': [
    ['Update a named field', 'Filter and update arrays containing null and non-mapping values.'],
    ['Multiple nested lists', 'Slice with negative indices and descending steps returns an empty match.'],
    ['Wildcard parser', 'Parsing an escaped dot in a key loses a child value.'],
    ['Lexer exceptions', 'JsonPathParser rejects the quoted path before the operator.'],
    ['Logical OR', 'Combine predicates with regex matching and arithmetic expressions.'],
    ['Deserializing JSON files', 'The command reads stdin but writes nothing to stdout.'],
    ['DeprecationWarning', 'An ext filter emits a warning for an old syntax.'],
    ['No matches', 'An empty array fails a comparison against a root expression.'],
    ['test_serialization', ''],
    ['', ' tests/jsonpath/test_child.py::test_serialization\n'],
    ['test_find', 'Compare negative array indices'],
  ],
  pydash: [
    ['Rounding negative decimals', 'Round to two digits after the decimal point.'],
    ['Object paths', 'Set a nested attribute using a dot in the key.'],
    ['Unique values', 'Remove duplicate objects in an array using a comparator.'],
    ['Chaining', 'Map the collection then find the last item with a predicate.'],
    ['String helpers', 'Changing camelCase to snake_case drops digits.'],
    ['sampleSize', 'Randomly sample zero elements from a list.'],
    ['Function arguments', 'Passing a custom iteratee to sortBy raises an exception.'],
    ['Filter', 'An empty mapping should match a nested dictionary.'],
    ['', 'test_to_list'],
    ['', 'tests/test_objects.py::test_to_list'],
    ['test_chunk', 'Filter the collection before counting'],
  ],
}

const stress = [
  ['', 'quokka'],
  ['The issue', 'v1.2.3 #4321 https://example.invalid/option tests/test_help.py test_shell_completion'],
  [
    'Only hints',
    String.raw`tests\test_path.py::test_bad tests/bin/test_jsonpath.py test_values::test_options`,
  ],
  ['constructor __proto__ prototype', 'toString hasOwnProperty valueOf constructor'],
  ['Acronym boundaries', 'HTTPServerError JSONPathLexer FooBar4 environment_variables command-line'],
  ['   Ｐｙｔｈｏｎ 🧰 café  ', '\x85command\toption\u2028style colour width\u001d'],
  ['Style and values', 'style styled styling colours color arguments argument prompt prompt alias alias'],
  ['Unseen subwords', 'deserializing HTTPResponseOptions ' + 'd'.repeat(127)],
  ['A URL in a traceback', 'privateXYZ https://example.invalid/file?keys=option#432\nfile not found'],
  ['match '.repeat(60) + 'option filter sample', 'Use the default argument.'],
  ['Window for dense search', 'stuff '.repeat(140) + 'escaped path values and filters'],
  ['Window for lexical search', 'stuff '.repeat(1800) + 'escaped path values and filters'],
  ['', 'option' + ' '.repeat(31980) + 'filter'],
  ['', 'path '.repeat(6400)],
  ['🧪'.repeat(512), '😀'.repeat(31486)],
]
const reports = Object.entries(examples).flatMap(([pkg, prompts]) =>
  [...prompts, ...stress].map(([title, body]) => [pkg, title, body]),
)
const [payload, expected] = reference(reports)

function engine() {
  // Strict script context, without the DOM, network, storage or dynamic code.
  const context = { atob, TextDecoder }
  runInNewContext(source, context, { contextCodeGeneration: { strings: false, wasm: false } })
  return context.StillBrokenSearch.search
}

test('offline search agrees with Python on all three modes, including ranks, labels and source links', (t) => {
  const search = engine()
  assert.deepEqual(Object.keys(payload.snapshots).sort(), Object.keys(examples).sort())
  let pointers = 0,
    extra = 0
  for (const [i, report] of reports.entries()) {
    const [pkg, title] = report
    const actual = structuredClone(search(payload, ...report))
    const where = pkg + ' report ' + (i + 1) + ' ' + title.slice(0, 60)
    assert.deepEqual(actual, expected[i], where)
    for (const hits of Object.values(actual.results)) {
      assert.ok(hits.length <= 3)
      assert.equal(new Set(hits.map((hit) => hit.path)).size, hits.length)
      pointers += hits.length
      for (const hit of hits) {
        const rest = hit.also ?? []
        extra += rest.length
        assert.ok(rest.length <= 2 && rest.every((e) => e.path === hit.path && !e.also))
        assert.equal(new Set([hit.node, ...rest.map((e) => e.node)]).size, rest.length + 1)
      }
    }
  }
  t.diagnostic(
    reports.length +
      ' reports × 3 methods. ' +
      pointers +
      ' leading and ' +
      extra +
      ' additional source pointers matched.',
  )
})

test('offline search abstains on literal hints and suppresses hybrid guesses without lexical evidence', () => {
  const search = engine()
  for (const pkg of Object.keys(examples)) {
    const hints = search(payload, pkg, 'The issue', 'https://example.invalid/filter #3123 tests/test_help.py')
    assert.ok(Object.values(hints.results).every((hits) => hits.length === 0))
    const { keyword, dense, hybrid } = search(payload, pkg, 'quokka').results
    assert.equal(keyword.length, 0)
    assert.ok(dense.length > 0)
    assert.equal(hybrid.length, 0)
    const privateText = search(payload, pkg, 'Filter options', 'privateXYZ https://example.invalid/private')
    assert.doesNotMatch(JSON.stringify(privateText), /privateXYZ|example\.invalid/)
  }
})

test('offline search validates package and report boundaries before loading the model', () => {
  const search = engine()
  const unloaded = { snapshots: payload.snapshots }
  for (const pkg of ['__proto__', 'constructor', 'project', 'other', 3, ['click']]) {
    assert.throws(() => search(unloaded, pkg, 'valid report'), /installed test index/)
  }
  for (const title of ['x'.repeat(513), '\ud800', 'bad\0input', null, 9]) {
    assert.throws(() => search(unloaded, 'click', title), /Title must be text/)
  }
  assert.throws(() => search(unloaded, 'click', '', 'x'.repeat(32001)), /Report must be text/)
  assert.throws(() => search(unloaded, 'click', 'title', 'x'.repeat(31994)), /Shorten the report/)
  assert.throws(() => search(unloaded, 'click', '  abc  '), /Describe the problem/)
})

test('standalone test IDs resolve before model loading or normalization', () => {
  const search = engine()
  const unloaded = { snapshots: payload.snapshots }
  for (const [pkg, idx] of Object.entries(payload.snapshots)) {
    const { name, file } = idx.docs[0]
    const node = idx.paths[file] + '::' + name
    for (const query of [node, name]) {
      const result = search(unloaded, pkg, '', query)
      for (const hits of Object.values(result.results)) {
        assert.equal(hits[0].node, node)
        assert.equal(hits[0].keyword_rank, null)
        assert.equal(hits[0].dense_rank, null)
      }
    }
    const zero = { snapshots: { [pkg]: { ...idx, avgSize: 0 } } }
    const result = search(zero, pkg, '', 'ordinary report')
    assert.ok(Object.values(result.results).every((hits) => hits.length === 0))
  }
})
