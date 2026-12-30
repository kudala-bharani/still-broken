// Classic script for the self-contained tour. Only the checked index supplies
// links, identifiers and labels. No query text or query vectors are cached.
globalThis.StillBrokenSearch = (() => {
  const models = new WeakMap()
  const vectors = new WeakMap()

  function loadModel(payload) {
    if (models.has(payload)) return models.get(payload)
    const { data, rows, dimensions } = payload.model
    // SBPOT1 stores one little-endian float and signed bytes per row, then
    // newline-separated UTF-8 tokens. Decode only when search is first used.
    let bytes
    if (Uint8Array.fromBase64) bytes = Uint8Array.fromBase64(data)
    else {
      const binary = atob(data)
      bytes = new Uint8Array(binary.length)
      for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i)
    }
    const stride = 4 + dimensions
    const words = new TextDecoder().decode(bytes.subarray(8 + stride * rows)).split('\n')
    const vocab = new Map()
    words.forEach((word, i) => vocab.set(word, i))
    const model = {
      vocab,
      stride,
      dimensions,
      scales: new DataView(bytes.buffer, bytes.byteOffset),
      values: new Int8Array(bytes.buffer, bytes.byteOffset),
    }
    models.set(payload, model)
    return model
  }

  // retrieval._words only emits lowercase ASCII letters and digits. Greedy
  // WordPiece must drop the entire word on an unknown suffix.
  function pieces(word, vocab) {
    const ids = []
    let start = 0
    while (start < word.length) {
      let end = Math.min(start + 18, word.length)
      const prefix = start ? '##' : ''
      while (end > start) {
        const id = vocab.get(prefix + word.slice(start, end))
        if (id !== undefined) {
          ids.push(id)
          break
        }
        end--
      }
      if (end === start) return []
      start = end
    }
    return ids
  }

  function centered(ids, model, mean) {
    const counts = new Map()
    for (const id of ids) counts.set(id, (counts.get(id) || 0) + 1)
    const vector = new Float64Array(model.dimensions)
    for (const [id, count] of counts) {
      const offset = 8 + id * model.stride
      const scale = model.scales.getFloat32(offset, true) * count
      for (let i = 0; i < vector.length; i++) vector[i] += model.values[offset + 4 + i] * scale
    }
    const norm = Math.hypot(...vector)
    if (!norm) return vector
    for (let i = 0; i < vector.length; i++) vector[i] = vector[i] / norm - mean[i]
    const length = Math.hypot(...vector) || 1
    for (let i = 0; i < vector.length; i++) vector[i] /= length
    return vector
  }

  function field(value, limit, name) {
    if (
      typeof value !== 'string' ||
      value.length > limit * 2 ||
      Array.from(value).length > limit ||
      /[\0\ud800-\udfff]/u.test(value)
    )
      throw new Error(name + ' must be text up to ' + limit.toLocaleString('en-US') + ' characters.')
    // Python str.strip() includes four extra control characters. Walk inward
    // from each end so long runs of whitespace inside a log stay linear.
    const space = /[\p{White_Space}\x1c-\x1f]/u
    let start = 0
    let end = value.length
    while (start < end && space.test(value[start])) start++
    while (end > start && space.test(value[end - 1])) end--
    return value.slice(start, end)
  }

  function words(text, stopwords, limit) {
    // Preserve Python's Unicode word boundaries when removing literal paths,
    // test names, URLs, issue numbers and versions ahead of tokenization.
    const references =
      /https?:\/\/[^\p{White_Space}\x1c-\x1f]+|#\p{Nd}+|(?<![\p{L}\p{N}_])v?\p{Nd}+(?:\.\p{Nd}+){1,4}(?![\p{L}\p{N}_])|(?<![\p{L}\p{N}_./\\-])(?:[\p{L}\p{N}_.-]+[/\\])*test_[\p{L}\p{N}_.]+(?:::[\p{L}\p{N}_.]+)*|(?<![\p{L}\p{N}_])tests?[/\\][\p{L}\p{N}_/\\.-]+/giu
    const clean = text
      .replace(references, ' ')
      .replace(/(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])/g, ' ')
      .replace(/(?<![\p{L}\p{N}_])environment[ _-]+variables?(?![\p{L}\p{N}_])/giu, 'envvar')
      .replace(/(?<![\p{L}\p{N}_])command[ _-]+line(?![\p{L}\p{N}_])/giu, ' ')
      .toLowerCase()
    return (clean.match(/[a-z][a-z0-9]{1,63}/g) || []).filter((word) => !stopwords.has(word)).slice(0, limit)
  }

  // Since Python 3.12, sum() uses compensation. Small differences can break
  // ties, so use the behavior of the interpreter that built the index.
  function sum(values, compensated, factors) {
    let total = 0
    let correction = 0
    for (let i = 0; i < values.length; i++) {
      const value = factors ? values[i] * factors[i] : values[i]
      const next = total + value
      if (compensated) {
        correction += Math.abs(total) >= Math.abs(value) ? total - next + value : value - next + total
      }
      total = next
    }
    return total + correction
  }

  function lexical(payload, idx, title, body) {
    const { inflect, tf } = payload
    const counts = new Map()
    const count = (key, n) => {
      if (Object.hasOwn(idx.postings, key)) counts.set(key, Math.min(6, (counts.get(key) || 0) + n))
    }
    function add(tokens, n) {
      let previous
      for (const token of tokens) {
        let stem = token
        if (Object.hasOwn(inflect, token)) stem = inflect[token]
        else if (token.length > 4 && token.endsWith('s') && !/[suig]s$/.test(token)) stem = token.slice(0, -1)
        count(stem, n)
        if (previous && previous !== stem) count(previous + ' ' + stem, n)
        previous = stem
      }
    }
    add(body, 1)
    add(title, 4)
    const terms = idx.docs.map(() => [])
    const labels = idx.docs.map(() => [])
    // Sorted feature order is also the secondary key for equal label weights.
    for (const key of [...counts.keys()].sort()) {
      const list = idx.postings[key]
      const weight = tf[counts.get(key)] * idx.idf[list.length / 3]
      for (let i = 0; i < list.length; i += 3) {
        const id = list[i]
        const frequency = list[i + 1]
        const c = 1.4 * (0.42 + (0.58 * idx.docs[id].size) / idx.avgSize)
        const value = (weight * frequency * 2.4) / (frequency + c)
        terms[id].push(value)
        if (list[i + 2]) labels[id].push([value, list[i + 2]])
      }
    }
    return {
      scores: terms.map((values) => sum(values, payload.compensatedSum)),
      matches: labels.map((row) =>
        row
          .sort((a, b) => b[0] - a[0])
          .slice(0, 6)
          .map(([, label]) => label),
      ),
    }
  }

  function semantic(payload, idx, model, title, body) {
    const input = [...title, ...title, ...title, ...body.slice(0, 140)]
    const query = centered(
      input.flatMap((word) => pieces(word, model.vocab)),
      model,
      idx.mean,
    )
    if (!vectors.has(idx)) {
      vectors.set(
        idx,
        idx.docs.map((doc) => centered(doc.ids, model, idx.mean)),
      )
    }
    return vectors.get(idx).map((doc) => sum(query, payload.compensatedSum, doc))
  }

  function ranks(scores, floor) {
    const order = scores
      .map((_, i) => i)
      .filter((i) => scores[i] > floor)
      .sort((a, b) => scores[b] - scores[a])
    const places = new Map()
    let rank = 0
    order.forEach((id, i) => {
      if (!i || scores[id] !== scores[order[i - 1]]) rank = i + 1
      places.set(id, rank)
    })
    return places
  }

  // Only a whole pasted identifier bypasses ranking. Embedded test references
  // in a report are still removed by words(), just as in the Python scorer.
  function exact({ docs, paths }, query) {
    if (!query.split('::').at(-1).startsWith('test') || query.includes('\n')) return []
    const found = new Map()
    for (const [i, { name, file }] of docs.entries()) {
      if (found.has(file)) continue
      if (query === name || query === name.split('::').at(-1) || query === paths[file] + '::' + name) {
        found.set(file, i)
        if (found.size === 3) break
      }
    }
    return [...found.values()]
  }

  function search(payload, packageName, title = '', body = '') {
    if (typeof packageName !== 'string' || !Object.hasOwn(payload.snapshots, packageName)) {
      throw new Error('Choose a package with an installed test index.')
    }
    title = field(title, 512, 'Title')
    body = field(body, 32000, 'Report')
    const report = [title, body].filter(Boolean).join('\n\n')
    const length = Array.from(report).length
    if (length < 4) throw new Error('Describe the problem, including expected and actual behavior.')
    if (length > 32000) throw new Error('Shorten the report and linked context to 32,000 characters.')

    const idx = payload.snapshots[packageName]
    const { repository, version, ref, docs, paths } = idx
    const result = {
      package: packageName,
      repository,
      ref,
      version,
      tests: docs.length,
      files: paths.length,
      skipped: 0,
      default: 'keyword',
      results: { keyword: [], dense: [], hybrid: [] },
    }

    function reference(i, matches, keyword_rank = null, dense_rank = null) {
      const { file, name, line, end } = docs[i]
      const path = paths[file]
      return {
        path,
        name,
        line,
        end,
        url: 'https://github.com/' + repository + '/blob/' + ref + '/' + path + '#L' + line + '-L' + end,
        node: path + '::' + name,
        matches,
        keyword_rank,
        dense_rank,
      }
    }

    const direct = exact(idx, report)
    if (direct.length || !idx.avgSize) {
      for (const mode of Object.keys(result.results)) {
        result.results[mode] = direct.map((i) => reference(i, [docs[i].name]))
      }
      return result
    }
    const stopwords = new Set(payload.stopwords)
    const head = words(title, stopwords, 60)
    const text = words(body, stopwords, 1800)
    if (!head.length && !text.length) return result
    const { scores: keyword, matches } = lexical(payload, idx, head, text)
    const dense = semantic(payload, idx, loadModel(payload), head, text)
    const sparseRanks = ranks(keyword, 0)
    const denseRanks = ranks(dense, payload.threshold)

    // Reciprocal rank fusion abstains if no identifier matched anywhere.
    const hybrid = docs.map((_, i) => {
      if (!sparseRanks.size) return 0
      const a = sparseRanks.get(i)
      const b = denseRanks.get(i)
      return (a ? 1.35 / (12 + a) : 0) + (b ? 1 / (12 + b) : 0)
    })

    // The checked index stores files in path order. Stable sorting therefore
    // preserves the module path tie-break after rounding the support score.
    function modules(scores, floor) {
      const groups = paths.map(() => [])
      docs.forEach(({ file }, i) => {
        if (scores[i] > floor) groups[file].push(i)
      })
      return groups
        .filter((group) => group.length)
        .map((group) => {
          group.sort((a, b) => scores[b] - scores[a] || docs[a].line - docs[b].line)
          const best = group.slice(0, 3).map((id) => scores[id])
          const score = sum(best, payload.compensatedSum, [1, 0.16, 0.06])
          return { ids: group.slice(0, 3), score: Number(score.toFixed(8)) }
        })
        .sort((a, b) => b.score - a.score)
        .slice(0, 3)
        .map(({ ids }) => {
          const [first, ...also] = ids.map((id) =>
            reference(id, matches[id], sparseRanks.get(id), denseRanks.get(id)),
          )
          if (also.length) first.also = also
          return first
        })
    }

    result.results.keyword = modules(keyword, 0)
    result.results.dense = modules(dense, payload.threshold)
    result.results.hybrid = modules(hybrid, 0)
    return result
  }

  return Object.freeze({ search })
})()
