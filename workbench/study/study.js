const byId = (id) => document.getElementById(id)
const setText = (id, text) => {
  byId(id).textContent = text
}
const key = location.hash.slice(1)
history.replaceState(null, '', '/')
let settings, visit, current, deadline, proof
let checking = false,
  interrupted = null
let busy = false,
  discarding = false,
  runs = 0,
  tick,
  practice = false

function message(text = '') {
  setText('alert', text)
  byId('alert').hidden = !text
  if (text) byId('alert').scrollIntoView({ block: 'nearest' })
}
function screen(id, focus) {
  for (const node of document.querySelectorAll('.screen')) node.hidden = node.id !== id
  byId('stop').hidden = !visit || id === 'done'
  window.scrollTo(0, 0)
  if (focus) byId(focus).focus({ preventScroll: true })
}
function request(action, body = {}, keepalive = false) {
  return fetch('/api/' + action, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Study-Key': key },
    credentials: 'omit',
    cache: 'no-store',
    referrerPolicy: 'no-referrer',
    keepalive,
    body: JSON.stringify(visit ? { ...body, visit } : body),
  })
}
async function send(action, body) {
  const response = await request(action, body)
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || 'This visit is no longer active.')
  if (discarding) throw new Error('Stopped')
  return result
}
function controls() {
  const locked = busy || discarding
  byId('start').disabled = locked || !settings?.available || !byId('consent').checked
  byId('schedule').disabled = locked || !settings?.available || !!settings.assigned
  byId('consent').disabled = locked || !settings?.available
  byId('inputs').disabled = locked || runs >= settings?.max_runs
  byId('run').disabled = !byId('fn').value || !byId('args').value.trim() || !byId('expected').value.trim()
  for (const id of ['fixed', 'persists'])
    byId('choice').querySelector('[value="' + id + '"]').disabled = !proof
  byId('choice').disabled = locked
  const choice = byId('choice').value
  byId('answer').disabled = locked || !choice || (!proof && choice !== 'clarify')
  byId('skip').disabled = discarding || !!interrupted || (busy && !checking)
  byId('next').disabled = byId('save').disabled = locked
}
async function perform(job) {
  if (busy || discarding) return
  busy = true
  controls()
  message()
  try {
    await job()
  } catch (error) {
    if (!discarding)
      message(error instanceof TypeError ? 'Connection lost. Check the local study window.' : error.message)
  } finally {
    busy = false
    const skip = interrupted
    interrupted = null
    controls()
    if (skip && current?.task === skip) answer('skip')
  }
}
async function check(action, fields) {
  checking = true
  controls()
  try {
    transition(await send(action, fields))
  } finally {
    checking = false
  }
}
function skipReport() {
  if (!busy) return answer('skip')
  if (checking && current) {
    interrupted = current.task
    controls()
    request('interrupt', { task: interrupted }).catch(() => {})
  }
}
function chooseMode() {
  const selected = byId('schedule').value
  practice = selected === 'practice'
  setText(
    'modeHelp',
    practice
      ? 'Practice is for facilitators. It uses the same reports and disables export.'
      : 'Use the assigned letter once. Keep private data out of the editor.',
  )
  setText('start', practice ? 'Start practice' : 'Start review')
}
async function setup() {
  if (!key) throw new Error('Open the complete private link printed by the local launcher.')
  settings = await send('setup', {})
  const menu = byId('schedule')
  const letters = settings.assigned ? [settings.assigned] : ['practice', ...settings.letters]
  menu.replaceChildren(
    ...letters.map(
      (item) => new Option(item === 'practice' ? 'Practice · no export' : 'Schedule ' + item, item),
    ),
  )
  chooseMode()
  if (!settings.available) {
    setText('runtime', 'Isolation unavailable')
    throw new Error(
      'No verified local runner. An isolated Python worker must pass its startup check before a session can begin.',
    )
  }
  const runtime = { macos: 'macOS', docker: 'Docker', podman: 'Podman' }[settings.backend]
  setText(
    'runtime',
    runtime +
      ' verified · ' +
      (settings.assistant === 'local-model' ? 'Local model enabled' : 'Local rules only'),
  )
}
function resetProof() {
  proof = null
  byId('choice').value = ''
  byId('live').replaceChildren()
  setText('decisionHelp', 'Run a check to claim a result. You can ask for details now.')
  controls()
}
function source(side) {
  const lines = current[side].trimEnd().split('\n')
  for (const id of ['base', 'target']) byId(id).setAttribute('aria-pressed', String(id === side))
  byId('source').replaceChildren(
    ...lines.map((line, i) => {
      const row = document.createElement('span')
      row.dataset.line = String(i + 1)
      for (const token of (line || ' ').split(/(\bdef\b|\breturn\b)/)) {
        if (token === 'def' || token === 'return') {
          const keyword = document.createElement('b')
          keyword.textContent = token
          row.append(keyword)
        } else row.append(token)
      }
      return row
    }),
  )
}
function updateTime() {
  if (!current) return
  const seconds = Math.max(0, Math.ceil((deadline - performance.now()) / 1000))
  const pad = (number) => String(number).padStart(2, '0')
  setText('timer', pad(Math.floor(seconds / 60)) + ':' + pad(seconds % 60))
  byId('timer').classList.toggle('urgent', seconds <= 15)
  if (!seconds && !busy && !discarding) answer('timeout')
}
function showTask(item) {
  current = item
  deadline = performance.now() + item.remaining_ms
  runs = 0
  resetProof()
  setText('position', 'Report ' + item.number + ' of ' + settings.total)
  byId('steps').replaceChildren(
    ...Array.from({ length: settings.total }, (_, i) => {
      const part = document.createElement('i')
      part.className = i + 1 < item.number ? 'seen' : i + 1 === item.number ? 'current' : ''
      return part
    }),
  )
  byId('practice').hidden = !practice
  setText('title', item.title)
  const [body, sample] = item.body.split('\n\n')
  setText('report', body)
  byId('sample').hidden = !sample
  setText('sample', sample || '')
  setText('filename', item.filename)
  setText('example', item.example)
  source('base')
  byId('fn').replaceChildren(
    new Option('Choose a function', ''),
    ...item.functions.map((fn) => new Option(fn.signature, fn.name)),
  )
  byId('args').value = byId('expected').value = ''
  const assisted = item.arm === 'assisted'
  setText('arm', assisted ? 'Assisted' : 'Manual')
  byId('arm').classList.toggle('assisted', assisted)
  setText(
    'hint',
    assisted
      ? 'Preparing a local proposal. Read the report while you wait.'
      : 'Choose the call that tests the reported behavior.',
  )
  setText('run', 'Run both versions')
  screen('task', 'title')
  updateTime()
  tick = window.setInterval(updateTime, 200)
}
function handleDraft(result) {
  const plan = result.proposal
  if (!plan) {
    setText(
      'hint',
      result.unavailable
        ? 'No usable draft. You can still enter a call.'
        : 'The assistant offered no call. Review the report yourself.',
    )
    return
  }
  byId('fn').value = plan.spec.function
  byId('args').value = JSON.stringify(plan.spec.args)
  if (plan.expected) byId('expected').value = JSON.stringify(plan.expected.value)
  setText(
    'hint',
    plan.expected
      ? 'Check the suggested values against the report. You can edit them.'
      : 'Review the suggested call and enter the missing expected value.',
  )
}
function showResult(result) {
  runs = result.runs
  proof = result.proof
  const live = byId('live')
  live.replaceChildren()
  if (!proof) {
    const note = document.createElement('p')
    note.textContent = 'No stable result. Review the call and try again.'
    live.append(note)
  }
  result.sides.forEach((item, i) => {
    const row = document.createElement('div')
    row.className = 'row'
    const label = document.createElement('span')
    label.textContent = i ? 'Candidate' : 'Before'
    const value = document.createElement('code')
    value.textContent = item.observed
    const check = document.createElement('strong')
    check.className = item.check
    check.textContent = item.check === 'pass' ? 'Pass' : 'Fail'
    row.append(label, value, check)
    live.append(row)
  })
  if (proof) setText('decisionHelp', 'Each return was repeated. Pass or fail comes from replaying your test.')
}
function wipeTask() {
  clearInterval(tick)
  current = proof = null
  for (const id of ['title', 'report', 'sample', 'example', 'filename', 'source', 'live', 'fn', 'hint'])
    byId(id).replaceChildren()
  byId('args').value = byId('expected').value = byId('choice').value = ''
}
function transition(result) {
  if (result.phase === 'break' || result.phase === 'done') {
    wipeTask()
    byId('confirm').close()
    if (result.phase === 'break') {
      setText('breakCount', result.number + ' of ' + settings.total + ' reviewed')
      setText('breakTitle', result.timeout ? 'Time expired' : 'Take a break')
      screen('rest', 'breakTitle')
    } else {
      const answered = result.number - result.skipped - result.timeouts
      setText('finishLabel', result.practice ? 'Practice' : 'Private session')
      setText(
        'summary',
        answered + ' answered · ' + result.skipped + ' skipped · ' + result.timeouts + ' timed out',
      )
      byId('save').hidden = result.practice
      setText(
        'saveNote',
        result.practice
          ? 'Practice answers stay out of study results. Export is disabled.'
          : 'Saving is optional. The file omits names, report text and entered values. Nothing is uploaded.',
      )
      screen('done', 'finishTitle')
    }
  } else {
    deadline = performance.now() + result.remaining_ms
    if (result.phase === 'draft') handleDraft(result)
    if (result.phase === 'result') showResult(result)
  }
}
function advance(start = false) {
  perform(async () => {
    if (start) {
      const response = await send('start', {
        consent: byId('consent').checked,
        schedule: byId('schedule').value,
      })
      visit = response.visit
      byId('stop').hidden = false
    }
    const task = await send('next', {})
    showTask(task)
    if (task.arm === 'assisted') await check('draft', { task: current.task })
  })
}
function run() {
  perform(async () => {
    let args, expected
    try {
      args = JSON.parse(byId('args').value)
      expected = JSON.parse(byId('expected').value)
      if (!Array.isArray(args)) throw new Error()
    } catch {
      throw new Error('Use an array such as [4, 3] and a JSON value such as 7 or "blue".')
    }
    const literal = (value) =>
      (Number.isSafeInteger(value) && Math.abs(value) <= 10000) ||
      (typeof value === 'string' && value.length <= 80)
    if (!args.every(literal) || !literal(expected))
      throw new Error('Use short strings or whole numbers from −10000 to 10000.')
    resetProof()
    setText('run', 'Verifying both versions…')
    try {
      await check('run', { task: current.task, function: byId('fn').value, args, expected })
    } finally {
      setText('run', runs >= settings.max_runs ? 'Run limit reached' : 'Run both versions')
    }
  })
}
function answer(choice) {
  perform(async () => transition(await send('answer', { task: current.task, choice, proof })))
}
function save() {
  perform(async () => {
    const record = await send('export', {})
    const data = new Blob([JSON.stringify(record, null, 2)], { type: 'application/json' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(data)
    link.download = 'developer-study-' + record.session.slice(0, 8) + '.json'
    document.body.append(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    setText('saved', 'Download requested. Store this file in a private folder.')
  })
}
async function discard() {
  if (discarding || !visit) return
  discarding = true
  controls()
  try {
    const response = await request('discard', {})
    if (!response.ok && response.status !== 400) throw new Error()
    visit = null
    wipeTask()
    message()
    byId('confirm').close()
    screen('closed', 'closedTitle')
  } catch {
    discarding = false
    byId('confirm').close()
    message('The server did not acknowledge discard. Close the local launcher to clear its memory.')
    controls()
  }
}
byId('schedule').addEventListener('change', chooseMode)
byId('consent').addEventListener('change', controls)
byId('start').addEventListener('click', () => advance(true))
byId('next').addEventListener('click', () => advance())
for (const id of ['base', 'target']) byId(id).addEventListener('click', () => source(id))
for (const id of ['fn', 'args', 'expected']) byId(id).addEventListener('input', resetProof)
byId('choice').addEventListener('change', controls)
byId('run').addEventListener('click', run)
byId('answer').addEventListener('click', () => answer(byId('choice').value))
byId('skip').addEventListener('click', skipReport)
byId('save').addEventListener('click', save)
for (const id of ['stop', 'finish']) byId(id).addEventListener('click', () => byId('confirm').showModal())
byId('keep').addEventListener('click', () => byId('confirm').close())
byId('discard').addEventListener('click', discard)
window.addEventListener('pagehide', () => {
  if (visit) request('discard', {}, true).catch(() => {})
})
perform(setup)
