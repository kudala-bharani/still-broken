import type { Measurement } from './examplesApi.ts'

export function suggestedPair(rows: Measurement[], reported?: string | null) {
  const measured = rows.filter((r) => r.result && r.exact_json)
  if (measured.length < 2) return null
  const last = measured[measured.length - 1]
  const named = measured.find((r) => r.version === reported)
  if (named) return named === last ? [measured[measured.length - 2], named] : [named, last]
  const index = measured.findIndex((r, i) => i > 0 && r.observation_id !== measured[i - 1].observation_id)
  return index > 0 ? [measured[index - 1], measured[index]] : [measured[0], last]
}

export type Line = { kind: 'same' | 'remove' | 'add'; text: string }

// Work on the runner's own JSON, preserving mapping order, 1 versus 1.0 and escapes.
// Keep worst-case memory bounded when an output contains many tiny values.
export function readoutDiff(before: string, after: string): Line[] {
  const a = before.split('\n')
  const b = after.split('\n')
  const lines: Line[] = []
  let i = 0,
    j = 0
  let n = a.length,
    m = b.length
  const same = () => {
    lines.push({ kind: 'same', text: a[i++] })
    j++
  }
  const remove = () => lines.push({ kind: 'remove', text: a[i++] })
  const add = () => lines.push({ kind: 'add', text: b[j++] })
  while (i < n && j < m && a[i] === b[j]) same()
  while (n > i && m > j && a[n - 1] === b[m - 1]) {
    n--
    m--
  }
  const height = n - i + 1,
    width = m - j + 1
  if (height * width <= 250000 && i < n && j < m) {
    const lengths = new Uint16Array(height * width)
    const slot = (x: number, y: number) => (x - heightOffset) * width + y - widthOffset
    const heightOffset = i,
      widthOffset = j
    for (let x = n - 1; x >= i; x--) {
      for (let y = m - 1; y >= j; y--) {
        lengths[slot(x, y)] =
          a[x] === b[y]
            ? 1 + lengths[slot(x + 1, y + 1)]
            : Math.max(lengths[slot(x + 1, y)], lengths[slot(x, y + 1)])
      }
    }
    while (i < n && j < m) {
      if (a[i] === b[j]) same()
      else if (lengths[slot(i + 1, j)] >= lengths[slot(i, j + 1)]) remove()
      else add()
    }
  }
  while (i < n) remove()
  while (j < m) add()
  while (i < a.length) same()
  return lines
}

export function shortDiff(lines: Line[]) {
  const kept: Array<Line | { kind: 'gap'; text: string }> = []
  let skipped = 0
  const ellipsis = () => {
    if (skipped)
      kept.push({ kind: 'gap', text: skipped + (skipped === 1 ? ' unchanged line' : ' unchanged lines') })
    skipped = 0
  }
  for (let i = 0; i < lines.length; i++) {
    if (
      lines[i].kind === 'same' &&
      (lines[i - 1]?.kind ?? 'same') === 'same' &&
      (lines[i + 1]?.kind ?? 'same') === 'same'
    )
      skipped++
    else {
      ellipsis()
      kept.push(lines[i])
    }
  }
  ellipsis()
  return kept
}

export function copyDiff(left: Measurement, right: Measurement, digest: string) {
  const equal = left.observation_id === right.observation_id
  const body = equal
    ? 'Both releases returned the same typed observation.'
    : readoutDiff(left.exact_json!, right.exact_json!)
        .map((l) => '    ' + (l.kind === 'remove' ? '- ' : l.kind === 'add' ? '+ ' : '  ') + l.text)
        .join('\n')
  return [
    'Compared `' + left.version + '` (−) with `' + right.version + '` (+).',
    body,
    'This comparison covers one example. It does not establish a fix.',
    'Receipt SHA-256 `' + digest + '`.',
  ].join('\n\n')
}
