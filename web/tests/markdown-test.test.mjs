import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import test from 'node:test'
import { markdownTest } from '../src/markdownTest.ts'

const expected = '<p>Reported text</p>'
const output = {
  package: 'markdown',
  digest: 'af'.repeat(32),
  spec: { operation: 'render', source: 'Reported text', extensions: [] },
  releases: [
    { version: '3.11.4', result: { value: { html: expected } } },
    { version: '3.11.3', result: { exception: 'TypeError' } },
  ],
}

test('tests identify the receipt and distinguish a measured expectation from a manual one', () => {
  const check = markdownTest(output, expected, '3.11.4')
  assert.equal(check.name, 'test_markdown_afafafafafaf.py')
  assert.ok(check.code.includes(output.digest))
  assert.match(check.code, /Expected HTML from Python-Markdown 3\.11\.4\n/)
  assert.match(check.code, /actual = markdown\.markdown\(\s+source,\s+extensions=\[\],\s+\)/)
  assert.match(check.code, /self\.assertEqual\(actual, expected\)/)
  assert.match(markdownTest(output, '').code, /expected = ""\n/)
  assert.match(markdownTest(output, expected).code, /supplied by the reviewer/)
  assert.equal(markdownTest(output, '', '3.11.4'), null)
  assert.equal(markdownTest(output, expected, '3.11.3'), null)
  assert.equal(markdownTest(output, expected, '3.11.4\nraise Error'), null)
})

test('only built-in Markdown render and conversion settings can form a test', () => {
  for (const bad of [
    { operation: 'slugify' },
    { source: '' },
    { unsupported: 'not covered' },
    { extensions: ['external.module'] },
    { extensions: ['toc', 'toc'] },
    { options: { extensions: ['other'] } },
    { options: { extension_configs: { toc: {} } } },
    { extensions: ['toc'], options: { extension_configs: { toc: { title: ['a'] } } } },
    { prior: 'word' },
  ])
    assert.equal(markdownTest({ ...output, spec: { ...output.spec, ...bad } }, expected), null)
  assert.equal(markdownTest({ ...output, package: 'click' }, expected), null)
  assert.equal(markdownTest({ ...output, digest: output.digest + '\n' }, expected), null)
  assert.equal(markdownTest(output, 'x'.repeat(64_001)), null)
  assert.ok(markdownTest(output, 'x'.repeat(64_000)))
})

test('Python reads every input as a literal, preserving Unicode, controls, options and a prior conversion', () => {
  const inputs = [
    '강조한 **단어** 🌘',
    '"""\nraise RuntimeError("not code")\n#\\',
    'literal \\n and \x00\x1f\r\n\t\b\f\u007f\u0085\u2028\u2029\u202e\u{e0001}',
    "braces {a!r} and \\N{SOFT HYPHEN} and '''\n",
  ]
  const options = {
    tab_length: 2,
    output_format: 'html',
    extension_configs: { toc: { title: '" in a title', permalink: true, anchorlink: false, baselevel: 2 } },
  }
  const fixtures = inputs.map((source, i) => {
    const prior = inputs[(i + 1) % inputs.length]
    const html = inputs[(i + 2) % inputs.length]
    const spec = { source, prior, operation: 'convert', extensions: ['toc', 'attr_list'], options }
    const { code } = markdownTest({ ...output, spec }, html)
    assert.doesNotMatch(code, /[\u2028\u2029\u202e\u{e0001}]/u)
    return { code, spec, html }
  })
  // Compare trees. No issue code is run.
  execFileSync(
    process.env.PYTHON || 'python3',
    [
      '-IBS',
      '-c',
      String.raw`
import ast, json, sys
for x in json.load(sys.stdin.buffer):
    mod = ast.parse(x['code'])
    assert len(mod.body) == 5
    body = mod.body[3].body[0].body
    assert len(body) == 6
    assert ast.literal_eval(body[0].value) == x['spec']['source']
    assert ast.literal_eval(body[1].value) == x['html']
    assert ast.unparse(body[2].value.func) == 'markdown.Markdown'
    settings = {k.arg:ast.literal_eval(k.value) for k in body[2].value.keywords}
    assert settings == dict(extensions=['toc','attr_list'], **x['spec']['options'])
    assert ast.unparse(body[3].value.func) == 'converter.convert'
    assert ast.literal_eval(body[3].value.args[0]) == x['spec']['prior']
    assert ast.unparse(body[4].value) == 'converter.convert(source)'
    assert ast.unparse(body[5]) == 'self.assertEqual(actual, expected)'
`,
    ],
    { input: JSON.stringify(fixtures) },
  )
})
