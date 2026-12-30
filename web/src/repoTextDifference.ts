import type { Expected, RepositoryConfig, Result, Side } from './repoApi'

// The service keeps the typed expectation alongside its Python display literal.
// If it isn't present, never guess its value from quotes or escape sequences.
type Comparison = Pick<Result, 'base' | 'target'> & {
  draft: { kind: Result['draft']['kind']; expected?: Expected | null }
}

function returned(side: Side) {
  return side.stable && side.outcome?.status === 'ok' ? side.outcome.value : undefined
}

const names: Record<string, string> = {
  ' ': 'Space',
  '\n': 'Line feed',
  '\r': 'Carriage return',
  '\t': 'Tab',
  '\u00a0': 'Non-breaking space',
  '\u200b': 'Zero-width space',
  '\u200c': 'Zero-width non-joiner',
  '\u200d': 'Zero-width joiner',
  '\u202f': 'Narrow non-breaking space',
}
const hex = (char: string) => char.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')
const escapePoint = (char: string) => '\\u{' + hex(char) + '}'

// Reserve the space and clipping markers. Show literal backslashes, invisible
// characters, combining marks and direction controls as unambiguous text.
function visible(char: string) {
  if (char === ' ') return '␠'
  if (char === '\n') return '\\n'
  if (char === '\t') return '\\t'
  if (char === '\r') return '\\r'
  if (char === '\\') return '\\\\'
  if (/[␠…\p{C}\p{M}\p{Z}\p{Default_Ignorable_Code_Point}]/u.test(char)) return escapePoint(char)
  return char
}

function context(points: string[], index: number, step: -1 | 1) {
  let text = ''
  for (let i = index + step; i >= 0 && i < points.length; i += step) {
    const token = visible(points[i])
    if (text.length + token.length > 16) return step === 1 ? text + '…' : '…' + text
    text = step === 1 ? text + token : token + text
  }
  return text
}

function describe(label: string, points: string[], other: string[], index: number) {
  const char = points[index]
  // A longer string alone does not establish a single insertion. Check the entire suffix.
  const extra =
    points.length === other.length + 1 && points.slice(index + 1).join('') === other.slice(index).join('')
  return {
    label: label.replace(/\p{Bidi_Control}/gu, escapePoint),
    name: char === undefined ? 'End of string' : (names[char] ?? visible(char)),
    code: char === undefined ? null : 'U+' + hex(char),
    extra,
    before: context(points, index, -1),
    mark: char === undefined ? '⟨end⟩' : visible(char),
    after: context(points, index, 1),
  }
}

export function textDifference(
  config: Pick<RepositoryConfig, 'base_label' | 'target_label'>,
  result: Comparison,
) {
  const { draft, base, target } = result
  const expected =
    draft.kind === 'value' && draft.expected?.status === 'ok' ? draft.expected.value : undefined
  const first = returned(base)
  const second = target ? returned(target) : expected
  if (typeof first !== 'string' || typeof second !== 'string' || first === second) return null
  // Iterate code points, without normalizing, splitting surrogate pairs or grouping graphemes.
  const a = Array.from(first)
  const b = Array.from(second)
  let index = 0
  while (index < a.length && a[index] === b[index]) index++
  return {
    index,
    rows: [
      describe(config.base_label, a, b, index),
      describe(target ? (config.target_label ?? 'Target') : 'Expected', b, a, index),
    ],
  }
}
