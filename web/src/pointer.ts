// Features for ranking the three leading Click definitions. All text stays in
// the existing search request. No repository, issue number or node identifier
// enters the learned model.
export type PointerMethod = 'keyword' | 'dense' | 'hybrid'
export interface PointerHit {
  name: string
  node: string
  keyword_rank: number | null
  dense_rank: number | null
  matches: string[]
}
export type Leaders = Record<PointerMethod, PointerHit[]>
export type PointerQuery = { title: string; body: string }
export type PointerWeights = {
  bias: number
  weights: number[]
  threshold: number
}
export const featureNames = [
  'lexical rank',
  'semantic rank',
  'lexical leader',
  'rank agreement',
  'shared terms',
  'specific terms',
  'repeated terms',
  'shared title terms',
  'title coverage',
  'name coverage',
  'name in title',
  'name pairs',
  'name phrases',
  'compound names',
  'title specificity',
  'definition contrast',
  'title contrast',
  'code in report',
  'documentation topic',
] as const

const noise = new Set(
  'click python py pytest test tests using use get does will with like from that then this which can should without but when there have how about would for also need allow also all into any and are was why has see not the more set before after than where only cannot different what must change changed error make support if'.split(
    ' ',
  ),
)
const general = new Set(
  'cli function invoke command cmd option default type argument parameter value help file output context echo ctx option string parameter line input return name show error user text call run result'.split(
    ' ',
  ),
)
function stem(word: string) {
  if (word.endsWith('ies') && word.length > 4) return word.slice(0, -3) + 'y'
  if (word.endsWith('s') && word.length > 4 && !/(ss|us|is|gs)$/.test(word)) return word.slice(0, -1)
  return word
}
function tokens(raw: string): string[] {
  const normalized = raw
    .replace(/https?:\/\/\S+/gi, ' ')
    .replace(/\b\w+\.py\b/gi, ' ')
    .replace(/\benvironment[ _-]+variables?\b/gi, ' envvar ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .toLowerCase()
  return (normalized.match(/[a-z]{2,}/g) ?? []).map(stem).filter((w) => !noise.has(w))
}
const ratio = (num: number, den: number) => (den ? num / den : 0)
const fraction = (terms: string[], set: Set<string>) =>
  ratio(terms.filter((t) => set.has(t)).length, terms.length)
const distinct = (terms: string[]) => [...new Set(terms)]
const pairs = (words: string[]) => words.slice(1).map((w, i) => words[i] + '/' + w)
const rank = (x: number | null) => (x && x > 0 ? 1 / Math.sqrt(x) : 0)
const cap = (v: number, n: number) => Math.min(1, v / n)
const methods: PointerMethod[] = ['keyword', 'dense', 'hybrid']

export function features(query: PointerQuery, leaders: Leaders) {
  const title = distinct(tokens(query.title))
  const head = new Set(title)
  const full = [...tokens(query.title), ...tokens(query.body).slice(0, 1800)]
  const frequencies = new Map<string, number>()
  for (const w of full) frequencies.set(w, (frequencies.get(w) ?? 0) + 1)
  const all = new Set(full)
  const bigrams = new Set(pairs(full))
  const docs = /\b(documentation|docs?|readme|changelog|typos?|quickstart|translation)\b/i.test(query.title)
  const code = /(?:\x60{3}|@\w+\.|(?:^|\n)\s*(?:>>>|\$ |from |import ))/.test(query.body)
  const hits = methods.map((m) => leaders[m][0]).filter((h): h is PointerHit => !!h)
  const results: { hit: PointerHit; method: PointerMethod; values: number[] }[] = []
  for (const method of methods) {
    const hit = leaders[method][0]
    if (!hit || results.some((r) => r.hit.node === hit.node)) continue
    const terms = distinct(hit.matches.flatMap(tokens))
    const inTitle = terms.filter((w) => head.has(w))
    const specific = terms.filter((w) => !general.has(w))
    const name = tokens(hit.name)
    const unique = distinct(name)
    const adjacent = pairs(name)
    const other = leaders[method].slice(1)
    const alternative = Math.max(0, ...other.map((o) => distinct(o.matches.flatMap(tokens)).length))
    const otherTitle = Math.max(
      0,
      ...other.map((o) => distinct(o.matches.flatMap(tokens)).filter((w) => head.has(w)).length),
    )
    const agree = hits.filter((h) => h.node === hit.node).length
    const sharedName = unique.filter((w) => all.has(w))
    const longTokens = unique.filter(
      (w) => w.length > 5 && full.some((t) => t.length > 5 && (t === w || w.includes(t) || t.includes(w))),
    )
    const values = [
      rank(hit.keyword_rank),
      rank(hit.dense_rank),
      Number(method === 'keyword'),
      (agree - 1) / 2,
      cap(terms.length, 5),
      cap(specific.length, 3),
      cap(terms.filter((w) => (frequencies.get(w) ?? 0) > 1).length, 4),
      cap(inTitle.length, 3),
      ratio(inTitle.length, head.size),
      fraction(unique, all),
      fraction(unique, head),
      cap(sharedName.length, 3),
      fraction(adjacent, bigrams),
      cap(longTokens.length, 2),
      cap(inTitle.filter((w) => !general.has(w)).length, 2),
      Math.max(-1, Math.min(1, (terms.length - alternative) / 4)),
      Math.max(-1, Math.min(1, (inTitle.length - otherTitle) / 3)),
      Number(code),
      Number(docs),
    ].map((v) => Number(v.toFixed(6)))
    results.push({ method, hit, values })
  }
  return results
}

export function pointTo(query: PointerQuery, leaders: Leaders, model: PointerWeights) {
  let best: { hit: PointerHit; score: number; method: PointerMethod } | undefined
  if (model.weights.length !== featureNames.length) return undefined
  for (const { hit, values, method } of features(query, leaders)) {
    const z = values.reduce((s, x, i) => s + x * model.weights[i], model.bias)
    const score = Number((1 / (1 + Math.exp(-z))).toFixed(6))
    if (score >= model.threshold && (!best || score > best.score)) best = { hit, score, method }
  }
  return best
}
