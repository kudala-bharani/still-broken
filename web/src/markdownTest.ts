import type { Outcome } from './examplesApi.ts'
import { htmlText } from './htmlCheck.ts'

// The worker already checked the whole operation. Keep this narrower import
// list at the separate boundary where data becomes a standalone Python file.
const builtins = new Set([
  'abbr',
  'admonition',
  'attr_list',
  'codehilite',
  'def_list',
  'extra',
  'fenced_code',
  'footnotes',
  'legacy_attrs',
  'legacy_em',
  'md_in_html',
  'meta',
  'nl2br',
  'sane_lists',
  'smarty',
  'tables',
  'toc',
  'wikilinks',
])
const object = (x: unknown): x is Record<string, unknown> => !!x && typeof x === 'object' && !Array.isArray(x)

// JSON and Python share these string escapes. Preserve visible Unicode, and
// make control characters, directional overrides and line separators explicit.
function quoted(s: string) {
  return JSON.stringify(s).replace(/[\p{C}\p{Zl}\p{Zp}]/gu, (char) => {
    const code = char.codePointAt(0)!
    return code <= 0xffff
      ? '\\u' + code.toString(16).padStart(4, '0')
      : '\\U' + code.toString(16).padStart(8, '0')
  })
}

function literal(x: unknown, depth = 0): string {
  if (typeof x === 'string') return quoted(x)
  if (typeof x === 'boolean') return x ? 'True' : 'False'
  if (typeof x === 'number' && Number.isSafeInteger(x)) return String(x)
  if (depth < 2 && object(x)) {
    return (
      '{' +
      Object.entries(x)
        .map(([k, v]) => quoted(k) + ': ' + literal(v, depth + 1))
        .join(', ') +
      '}'
    )
  }
  throw Error('Unsupported display option')
}

// Never copy issue code, titles, tracebacks or snippets into a test. Only a
// reviewed final-HTML comparison can produce this fixed unittest template.
export function markdownTest(result: Outcome, expected: string, version = '') {
  const { spec, digest } = result
  const { operation, source, prior, extensions, options = {} } = spec
  if (
    result.package !== 'markdown' ||
    !/^[a-f0-9]{64}$/.test(digest) ||
    (operation !== 'render' && operation !== 'convert') ||
    Object.keys(spec).some((k) => !['operation', 'source', 'extensions', 'prior', 'options'].includes(k)) ||
    typeof source !== 'string' ||
    !source.trim() ||
    source.length > 2560 ||
    (prior !== undefined && (operation !== 'convert' || typeof prior !== 'string')) ||
    typeof expected !== 'string' ||
    expected.length > 64_000 ||
    !Array.isArray(extensions) ||
    extensions.length > 10 ||
    extensions.some((x) => !builtins.has(x)) ||
    new Set(extensions).size !== extensions.length ||
    !object(options) ||
    Object.keys(options).some((k) => !['output_format', 'tab_length', 'extension_configs'].includes(k)) ||
    (version &&
      (!/^[0-9]+(?:\.[0-9]+){1,2}$/.test(version) ||
        !result.releases.some((row) => row.version === version && htmlText(row) === expected)))
  )
    return null
  const settings = ['extensions=[' + extensions.map(quoted).join(', ') + ']']
  if ('extension_configs' in options) {
    const config = options.extension_configs
    if (!object(config) || Object.keys(config).some((k) => !extensions.includes(k) || !object(config[k])))
      return null
  }
  try {
    for (const key of ['extension_configs', 'tab_length', 'output_format']) {
      if (Object.hasOwn(options, key)) settings.push(key + '=' + literal(options[key]))
    }
  } catch {
    return null
  }
  const call = (fn: string, args: string[]) =>
    args.length < 2
      ? fn + '(' + args.join('') + ')'
      : fn + '(\n            ' + args.join(',\n            ') + ',\n        )'
  const lines = [
    '"""Check the final HTML with the Python-Markdown installed in this environment."""',
    '# Measurement receipt SHA-256 ' + digest,
    version ? '# Expected HTML from Python-Markdown ' + version : '# Expected HTML supplied by the reviewer',
    '',
    'import unittest',
    '',
    'import markdown',
    '',
    '',
    'class MarkdownRegression(unittest.TestCase):',
    '    def test_rendered_html(self):',
    '        source = ' + quoted(source),
    '        expected = ' + quoted(expected),
  ]
  if (operation === 'render') {
    lines.push('        actual = ' + call('markdown.markdown', ['source', ...settings]))
  } else {
    lines.push('        converter = ' + call('markdown.Markdown', settings))
    if (typeof prior === 'string') lines.push('        converter.convert(' + quoted(prior) + ')')
    lines.push('        actual = converter.convert(source)')
  }
  lines.push(
    '        self.assertEqual(actual, expected)',
    '',
    '',
    'if __name__ == "__main__":',
    '    unittest.main()',
    '',
  )
  return { name: 'test_markdown_' + digest.slice(0, 12) + '.py', code: lines.join('\n') }
}
