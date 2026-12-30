// Word-level longest common subsequence for the short, bundled report pairs.
// Retain original whitespace so the highlighted excerpts can be copied as-is.
function tokens(text: string) {
  return text.match(/\S+\s*|^\s+/gu) ?? []
}

export function diffReports(clear: string, ambiguous: string) {
  const left = tokens(clear),
    right = tokens(ambiguous)
  const leftEdits = new Set(left.keys()),
    rightEdits = new Set(right.keys())
  if (left.length <= 256 && right.length <= 256) {
    const scores = Array.from({ length: left.length + 1 }, () => new Uint16Array(right.length + 1))
    for (let i = left.length - 1; i >= 0; --i)
      for (let j = right.length - 1; j >= 0; --j)
        scores[i][j] =
          left[i].trim() === right[j].trim()
            ? 1 + scores[i + 1][j + 1]
            : Math.max(scores[i + 1][j], scores[i][j + 1])
    let a = 0,
      b = 0
    while (a < left.length && b < right.length) {
      if (left[a].trim() === right[b].trim()) {
        leftEdits.delete(a++)
        rightEdits.delete(b++)
      } else if (scores[a + 1][b] >= scores[a][b + 1]) ++a
      else ++b
    }
  }
  function group(words: string[], edits: Set<number>) {
    const spans: { text: string; changed: boolean }[] = []
    words.forEach((word, index) => {
      // Large rewrites are easier to read without a paragraph-sized highlight.
      const changed = edits.size <= words.length * 0.6 && edits.has(index)
      const last = spans.at(-1)
      if (last && last.changed === changed) last.text += word
      else spans.push({ text: word, changed })
    })
    return spans
  }
  return { clear: group(left, leftEdits), ambiguous: group(right, rightEdits) }
}
