'use strict'

// Only approved, recorded checks are available here. Search is local inference.
const $ = (id) => document.getElementById(id)
const copy = {
  O16: {
    title: 'Should true equal 1?',
    problem:
      'JSONata treated true and 1 as equal. The reporter expected a Boolean and a number to be different.',
    reason:
      'Qwen3 picked the call. The phrase “instead should be” linked it to the second example, where the reporter expected False.',
  },
  G02: {
    title: 'Zero disappears in Turkish',
    problem: 'Asking for the Turkish word for zero returns an empty string. It should return “sıfır”.',
    reason:
      'The report gives the translation eight lines above the code. A simple rule matched the two, even with the model off.',
  },
  G01: {
    title: 'A hundred million in Portuguese',
    problem:
      'In Brazilian Portuguese, 100 million should read “cem milhões”. The library returned “cento milhões”.',
    reason:
      'Qwen3 selected the first number in a four-item loop. The reader paired it with the first requested translation. This test covers just that input.',
  },
}

function element(tag, text, className) {
  const node = document.createElement(tag)
  node.textContent = text
  if (className) node.className = className
  return node
}
function gitLink(node, url) {
  const link = new URL(url)
  if (link.origin !== 'https://github.com') throw new Error('Invalid source link')
  node.href = link.href
  node.target = '_blank'
  node.rel = 'noreferrer'
  return node
}
let toastTimeout
function toast(text) {
  clearTimeout(toastTimeout)
  $('toast').hidden = false
  $('toast').textContent = text
  toastTimeout = setTimeout(() => {
    $('toast').hidden = true
  }, 2400)
}
const syntax =
  /("""[^"]*"""|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:from|import|as|class|def|if|return)\b|\b(?:True|False|true|false|null|\d+)\b|\b[A-Za-z_]\w*(?=\())/g
function highlight(line, json) {
  const code = document.createDocumentFragment()
  for (const [i, part] of line.split(syntax).entries()) {
    if (i % 2 === 0) {
      code.append(part)
      continue
    }
    let style = 'key'
    if (part.startsWith('"""')) style = 'comment'
    else if (/^['"]/.test(part)) style = json && line.trimStart().startsWith(part + ':') ? 'field' : 'literal'
    else if (/^(?:True|False|true|false|null|\d+)$/.test(part)) style = 'value'
    else if (!/^(?:from|import|as|class|def|if|return)$/.test(part)) style = 'func'
    code.append(element('span', part, style))
  }
  return code
}

let current, cases
let file,
  isReceipt = false
function showFile(receipt) {
  if (!current) return
  isReceipt = receipt
  $('receiptTab').setAttribute('aria-pressed', String(receipt))
  $('testTab').setAttribute('aria-pressed', String(!receipt))
  file = receipt
    ? {
        source: JSON.stringify(current.receipt, null, 2) + '\n',
        filename: 'still-broken-' + current.receipt.sha256.slice(0, 10) + '.json',
        type: 'application/json',
      }
    : { ...current.test, type: 'text/x-python' }
  const source = $('source')
  source.setAttribute('aria-label', file.filename)
  const lines = file.source.trimEnd().split('\n')
  source.replaceChildren(
    ...lines.map((text, index) => {
      const row = element('span', '', 'line')
      row.dataset.line = index + 1
      if (!receipt && text.includes('self.assertEqual(')) row.classList.add('assertion')
      row.append(highlight(text, receipt), '\n')
      return row
    }),
  )
  source.scrollTop = 0
  source.scrollLeft = 0
  $('save').querySelector('span').textContent = receipt ? 'Download receipt' : 'Download test'
}
async function digest(text) {
  const data = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(data), (v) => v.toString(16).padStart(2, '0')).join('')
}
async function verify(item) {
  const { sha256, ...record } = item.receipt
  const [a, b] = record.snapshots
  if (
    a.test !== 'fail' ||
    b.test !== 'pass' ||
    !a.stable ||
    !b.stable ||
    a.outcome.status !== 'ok' ||
    b.outcome.status !== 'ok' ||
    a.outcome.value === b.outcome.value ||
    b.outcome.value !== record.expected.value ||
    record.test_sha256 !== item.test.sha256
  )
    throw new Error('Inconsistent record')
  if (!globalThis.crypto?.subtle) return 'Recorded test'
  const [body, hash] = await Promise.all([digest(item.test.source), digest(JSON.stringify(record))])
  if (hash !== sha256 || body !== record.test_sha256) throw new Error('File changed')
  return 'Test & receipt verified'
}
// Walk through the saved evidence. No Python or generative model runs in this page.
let ticker
function stopPlayback() {
  clearInterval(ticker)
  ticker = undefined
  delete $('work').dataset.step
  $('replayBtn').querySelector('span').textContent = 'Replay'
  $('replayBtn').title = 'Replay the recorded test'
  $('compareTitle').textContent = 'Same test, two revisions'
}

$('replayBtn').onclick = () => {
  if (ticker !== undefined) {
    stopPlayback()
    $('narration').textContent = 'Replay skipped. Both results are visible.'
    return
  }
  showFile(false)
  const steps = [
    ['input', 'The reported input', current.call + '. Expected ' + current.expected],
    ['check', 'The expected result', 'The test checks the result and its type.'],
    ['before', 'Before the fix', 'Failed. The code returned ' + current.before],
    ['after', 'After the fix', 'Passed. The code returned ' + current.expected],
  ]
  $('replayBtn').querySelector('span').textContent = 'Skip'
  $('replayBtn').title = 'Skip to the recorded results'
  function next() {
    if (!steps.length) return stopPlayback()
    const [step, label, detail] = steps.shift()
    $('work').dataset.step = step
    $('compareTitle').textContent = label
    $('narration').textContent = label + '. ' + detail
  }
  next()
  ticker = setInterval(next, 1300)
}

async function replay(key) {
  const item = cases.find((c) => c.id === key) ?? cases[0]
  if (current !== item) isReceipt = false
  current = item
  for (const button of $('examples').children) {
    button.setAttribute('aria-pressed', String(button.dataset.example === item.id))
  }
  const info = copy[item.id]
  $('case').value = item.id
  gitLink($('issueUrl'), item.issueUrl)
  gitLink($('fix'), item.prUrl)
  $('issueTitle').textContent = info.title
  $('problem').textContent = info.problem
  $('call').textContent = item.call
  $('expect').textContent = item.expected
  $('reason').textContent = info.reason
  $('beforeValue').textContent = item.before
  $('afterValue').textContent = item.expected
  for (const [id, rev] of [
    ['beforeRef', item.base],
    ['afterRef', item.merge],
  ]) {
    const link = gitLink($(id), 'https://github.com/' + item.repo + '/commit/' + rev)
    link.textContent = rev.slice(0, 7)
    link.title = 'View commit ' + rev
    link.setAttribute('aria-label', link.title)
  }
  $('load').hidden = true
  $('work').hidden = $('reading').hidden = false
  $('outcomes').hidden = true
  $('replayBtn').disabled = $('copy').disabled = $('save').disabled = true
  $('hashStatus').textContent = 'Checking files…'
  showFile(isReceipt)
  try {
    const status = await verify(item)
    if (current !== item) return
    $('hashStatus').textContent = status
    $('replayBtn').disabled = $('save').disabled = $('copy').disabled = false
    $('outcomes').hidden = false
  } catch {
    if (current !== item) return
    $('hashStatus').textContent = 'Files do not match'
    $('load').textContent = 'This record failed an integrity check. Choose another example.'
    $('load').hidden = false
  }
}
for (const id of ['testTab', 'receiptTab']) {
  $(id).onclick = () => {
    stopPlayback()
    showFile(id === 'receiptTab')
  }
}
$('case').onchange = () => {
  location.hash = 'case-' + $('case').value
}
$('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(file.source)
    toast('Copied ' + file.filename)
  } catch {
    const range = document.createRange()
    range.selectNodeContents($('source'))
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
    toast('File selected. Use your keyboard to copy.')
  }
}
$('save').onclick = () => {
  const link = document.createElement('a')
  link.download = file.filename
  link.href = URL.createObjectURL(new Blob([file.source], { type: file.type + ';charset=utf-8' }))
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(link.href), 5000)
}

const prompts = {
  click: 'Tab completion suggests hidden commands in the shell.',
  'jsonpath-ng': 'Filtering on a field with a regular expression.',
  pydash: 'Rounding decimals to a given precision.',
}
const methods = {
  hybrid: 'Combines keyword and semantic matches using reciprocal rank fusion.',
  dense: 'Uses Potion embeddings to find similar language in test names and calls.',
  keyword: 'Uses BM25 to rank shared terms from the report and the test index.',
}
let model,
  response,
  method = 'hybrid',
  sequence = 0
function results() {
  document
    .querySelectorAll('[data-method]')
    .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.method === method)))
  $('methodInfo').textContent = methods[method]
  if (!response) return
  const hits = response.results[method]
  $('found').textContent = hits.length
    ? response.package +
      ' ' +
      response.version +
      ' · ' +
      response.tests +
      ' indexed tests in ' +
      response.files +
      ' files'
    : 'No matches. Try another method or include a function name.'
  $('results').replaceChildren(
    ...hits.map((hit, i) => {
      const li = element('li', '')
      const link = gitLink(element('a', hit.name), hit.url)
      const box = element('div', '')
      box.append(link, element('code', hit.path + ' · L' + hit.line + '–' + hit.end))
      if (method === 'keyword' && hit.matches.length)
        box.append(element('small', 'Shared terms · ' + hit.matches.join(', ')))
      if (hit.also?.length) {
        const details = element('details', '')
        details.append(element('summary', hit.also.length + ' more in this file'))
        for (const other of hit.also)
          details.append(gitLink(element('a', other.name + ' · L' + other.line), other.url))
        box.append(details)
      }
      li.append(element('span', String(i + 1)), box)
      return li
    }),
  )
}
async function search() {
  const run = ++sequence
  response = null
  $('results').replaceChildren()
  const query = $('query').value.trim()
  if (query.length < 4) {
    $('found').textContent = 'Enter at least four characters.'
    return
  }
  try {
    if (!model) {
      $('found').textContent = 'Loading the local search index…'
      model = await data('search.json')
    }
    if (run !== sequence) return
    response = globalThis.StillBrokenSearch.search(model, $('package').value, '', query)
    results()
  } catch {
    if (run === sequence)
      $('found').textContent = 'Search couldn’t load. Check your connection and try again.'
  }
}
function useExample() {
  $('query').value = prompts[$('package').value]
  search()
}
$('find').onsubmit = (e) => {
  e.preventDefault()
  search()
}
$('query').oninput = () => {
  ++sequence
  response = null
  $('found').textContent = 'Search to see matches for this text.'
  $('results').replaceChildren()
}
$('package').onchange = () => {
  if (Object.values(prompts).includes($('query').value) || !$('query').value.trim()) useExample()
  else search()
}
$('example').onclick = useExample
document.querySelectorAll('[data-method]').forEach((b) => {
  b.onclick = () => {
    method = b.dataset.method
    results()
  }
})

const movie = $('movie'),
  video = movie.querySelector('video')
function showMovie() {
  stopPlayback()
  movie.showModal()
  video.play().catch(() => {})
}
$('watch').onclick = showMovie
$('closeDemo').onclick = () => movie.close()
movie.addEventListener('click', (e) => {
  if (e.target === movie) {
    const { left, right, top, bottom } = movie.getBoundingClientRect()
    if (e.clientX < left || e.clientX > right || e.clientY < top || e.clientY > bottom) movie.close()
  }
})
movie.onclose = () => {
  video.pause()
  if (location.hash === '#demo') history.replaceState(null, '', '#replay')
  $('watch').focus()
}
function route() {
  stopPlayback()
  const find = location.hash === '#search'
  if (movie.open && location.hash !== '#demo') movie.close()
  $('searchSection').hidden = !find
  $('replaySection').hidden = find
  $('replayLink').setAttribute('aria-current', find ? 'false' : 'page')
  $('searchLink').setAttribute('aria-current', find ? 'page' : 'false')
  $('headline').replaceChildren(
    find ? 'Search existing ' : 'From bug report to ',
    element('em', find ? 'Python tests.' : 'regression test.'),
  )
  $('description').textContent = find
    ? 'Find tests related to a bug. Your search stays in this tab.'
    : 'See how local AI checks a Python fix against the original bug report.'
  if (find && !$('query').value) useExample()
  if (!find && cases) replay(location.hash.startsWith('#case-') ? location.hash.slice(6) : current?.id)
  if (location.hash === '#demo' && !movie.open) showMovie()
}
async function data(name) {
  const result = await fetch(name)
  if (!result.ok) throw new Error('Could not load ' + name)
  return result.json()
}
async function init() {
  route()
  try {
    cases = await data('cases.json')
    $('examples').replaceChildren(
      ...cases.map(({ repo, number, id }) => {
        const button = element('button', repo.split('/')[1] + ' ')
        button.append(element('span', '#' + number))
        button.dataset.example = id
        button.onclick = () => {
          location.hash = 'case-' + id
        }
        return button
      }),
    )
    $('case').replaceChildren(
      ...cases.map(({ repo, number, id }) => {
        const node = element('option', repo.split('/')[1] + ' #' + number)
        node.value = id
        return node
      }),
    )
    route()
  } catch {
    $('load').textContent = 'Unable to load the recorded files. Refresh to retry.'
  }
}
document.querySelector('.skip').onclick = (e) => {
  e.preventDefault()
  $('main').focus()
}
window.addEventListener('hashchange', route)
init()
