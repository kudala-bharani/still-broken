// Classic browser script. Returns raw matches from the fitted model, before planner policy.
function rankReport(model, text) {
  const { labels, documents, features, inflect } = model
  const stopwords = new Set(model.stopwords)

  // Mirror Python's sum(). A rounding difference can break ties between verbatim excerpts.
  function sum(values) {
    let total = 0
    let correction = 0
    for (const value of values) {
      const next = total + value
      if (model.compensatedSum) {
        correction += Math.abs(total) >= Math.abs(value) ? total - next + value : value - next + total
      }
      total = next
    }
    return total + correction
  }

  function tokens(report) {
    // One pass preserves Python's left-to-right matching when a version touches a URL.
    const addressOrVersion =
      /https?:\/\/[^\p{White_Space}\x1c-\x1f<>]+|#\p{Nd}+|(?<![\p{L}\p{N}_])[vV]?\p{Nd}+(?:\.\p{Nd}+){2,}[-+.\p{L}\p{N}_]*/gu
    const normalized = report
      .normalize('NFKC')
      .replace(addressOrVersion, ' ')
      .replace(/(?<=[a-z])(?=[A-Z])/g, ' ')
      .toLowerCase()
    const words = normalized.match(/[a-z]{2,36}|(?<![a-z.\p{Nd}])0(?![a-z.\p{Nd}])/gu) || []
    return words
      .filter((word) => !stopwords.has(word))
      .map((word) => (Object.hasOwn(inflect, word) ? inflect[word] : word))
  }

  // Match str.strip(), splitlines() and code point slicing even with non-BMP characters.
  const strip = (line) => line.replace(/^[\p{White_Space}\x1c-\x1f]+|[\p{White_Space}\x1c-\x1f]+$/gu, '')
  const snippets = new Set()
  for (const raw of text.split(/\r\n?|[\n\v\f\x1c-\x1e\x85\u2028\u2029]/)) {
    const line = strip(raw)
    if (/^https?:\/\//.test(line)) continue
    const chars = Array.from(line)
    if (chars.length < 8) continue
    if (chars.length <= 220) snippets.add(line)
    else {
      for (let i = 0; i < chars.length; i += 175) {
        const part = strip(chars.slice(i, i + 220).join(''))
        if (Array.from(part).length >= 8) snippets.add(part)
      }
    }
  }

  function classify(words) {
    const counts = new Map()
    function count(key) {
      if (Object.hasOwn(features, key)) counts.set(key, (counts.get(key) || 0) + 1)
    }
    for (const word of words) count(word)
    const known = counts.size
    for (let i = 1; i < words.length; i++) count(words[i - 1] + ' ' + words[i])
    for (const word of words) {
      const padded = '^' + word + '$'
      for (let i = 0; i < word.length; i++) count('~' + padded.slice(i, i + 3))
    }

    const vector = Array.from(counts, ([key, frequency]) => {
      const [idf, weights, neighbors] = features[key]
      return [idf * model.tf[Math.min(frequency, model.tf.length) - 1], weights, neighbors]
    })
    const norm = Math.sqrt(sum(vector.map(([value]) => value * value)))
    const products = labels.map(() => [])
    const similarity = new Float64Array(documents.length)
    for (const [value, weights, neighbors] of vector) {
      const unit = value / norm
      for (let i = 0; i < weights.length; i += 2) products[weights[i]].push(unit * weights[i + 1])
      for (let i = 0; i < neighbors.length; i += 2) similarity[neighbors[i]] += unit * neighbors[i + 1]
    }
    const fitted = products.map(sum)
    const nearest = new Float64Array(labels.length)
    documents.forEach((label, i) => {
      nearest[label] = Math.max(nearest[label], similarity[i])
    })
    const quality = known ? Math.min(1, 0.22 * known + 0.34) : 0
    return labels.map((probe_id, i) => ({
      probe_id,
      score: quality * (0.55 * Math.max(0, fitted[i]) + 0.45 * nearest[i]),
      nearest: nearest[i],
      classifier: fitted[i],
    }))
  }

  // Consider the 32 windows with the most distinctive words. Each label gets its own best excerpt.
  const full = classify(tokens(text))
  const focus = Array.from(snippets, (line) => {
    const words = tokens(line)
    const weights = Array.from(new Set(words), (word) =>
      Object.hasOwn(features, word) ? features[word][0] : 0,
    )
    return { line, words, weight: sum(weights) }
  })
    .sort((a, b) => b.weight - a.weight)
    .slice(0, 32)
    .map(({ line, words }) => ({ line, rows: classify(words) }))

  const fallback = focus.length ? '' : Array.from(strip(text)).slice(0, 220).join('')
  full.forEach((row, i) => {
    let best = focus[0]
    for (const candidate of focus) {
      if (candidate.rows[i].score > best.rows[i].score) best = candidate
    }
    row.excerpt = best ? best.line : fallback
    if (best && best.rows[i].score > row.score) {
      for (const key of ['score', 'nearest', 'classifier']) {
        row[key] = 0.6 * best.rows[i][key] + 0.4 * row[key]
      }
    }
  })
  return full.sort((a, b) => b.score - a.score)
}
