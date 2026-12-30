// Opt-in live read for two fixed reports. No issue content, browser profile
// or screenshots are persisted. The scored sample is never extended here.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { withBrowser } from './browser.mjs'

if (!process.argv.includes('--live')) throw new Error('Pass --live to read the two public GitHub reports.')

await withBrowser(async ({ browser, url, root }) => {
  const archive = JSON.parse(await readFile(join(root, 'benchmarks', 'recheck-results.json'), 'utf8'))
  const context = await browser.newContext({ reducedMotion: 'reduce', acceptDownloads: true })
  const page = await context.newPage()
  page.setDefaultTimeout(16000)
  const modal = page.getByRole('dialog')
  const button = (name) => page.getByRole('button', { name, exact: typeof name === 'string' })
  const click = (name) => button(name).click()
  const errors = []
  const runs = []
  const imports = []
  page.on('pageerror', (err) => errors.push(err.name))
  page.on('request', (req) => {
    if (!req.url().startsWith(url) && !req.url().startsWith('blob:'))
      errors.push('Unexpected browser request')
    if (req.url() === url + 'api/run') runs.push(req.postDataJSON())
    if (req.url() === url + 'api/issue') imports.push(req.postDataJSON().url)
    if (req.url() === url + 'api/plan') {
      const data = req.postDataJSON()
      if (data.mode !== 'local' || data.provider_consent || !data.review_fit || data.report.linked?.length)
        errors.push('Unexpected planner or context')
    }
  })
  async function read(endpoint, action) {
    const pending = page.waitForResponse(url + 'api/' + endpoint)
    await click(action)
    const response = await pending
    const data = await response.json()
    if (!response.ok)
      throw new Error('Local ' + endpoint + ' returned ' + response.status() + '. ' + (data.error || ''))
    return data
  }
  async function inspect(group, repo, number) {
    const identity = 'https://github.com/' + repo + '/issues/' + number
    const reference = archive.groups[group].find(
      (item) => item.repo.toLowerCase() === repo.toLowerCase() && item.number === number,
    )
    assert.ok(reference)
    await page.keyboard.press('n')
    await click('GitHub issue')
    await modal.locator('input[type=url]').fill(identity)
    const issue = await read('issue', 'Import issue')
    assert.equal(issue.url, identity)
    const text = [issue.title, issue.body].filter(Boolean).join('\n\n')
    assert.equal(
      createHash('sha256').update(text).digest('hex'),
      reference.sha256,
      'GitHub report changed. Stop the comparison.',
    )
    const plan = await read('plan', 'Analyze report')
    await modal.locator('.proposal').waitFor()
    return plan
  }
  async function exported() {
    await click('Export results')
    const pending = page.waitForEvent('download')
    await click('Replayable JSON')
    const item = await pending
    const data = JSON.parse(await readFile(await item.path(), 'utf8'))
    await item.delete()
    return data
  }
  try {
    await page.goto(url + '#/benchmarks/recheck')
    await page.locator('.correction-list').waitFor()
    const paused = await inspect('downstream', 'Toblerity/Fiona', 414)
    assert.equal(paused.status, 'clarify')
    assert.equal(paused.probe_id, null)
    assert.match(paused.question, /produce the expected output/)
    assert.ok(await button(/^Run checks/).isDisabled())
    assert.equal(runs.length, 0)
    assert.equal(await button('Copy question').count(), 1)
    await page.keyboard.press('Escape')
    await modal.waitFor({ state: 'detached' })
    console.log('✓ Live Fiona #414 matched the snapshot and asked about output contents before any test ran')
    const ready = await inspect('anchors', 'pallets/click', 3085)
    assert.equal(ready.status, 'ready')
    assert.equal(ready.reported_version, '8.3.0')
    await modal.locator('.mini-preview').waitFor()
    await click(/^Run checks/)
    await modal.waitFor({ state: 'detached' })
    await page.locator('.fit-source').waitFor()
    assert.equal(runs.length, 1)
    assert.equal(runs[0].probe_id, 'click-optional-value')
    assert.equal(runs[0].reported, '8.3.0')
    const pending = await exported()
    assert.equal(pending.decision.candidate, null)
    assert.equal(pending.scope_status, 'needs_review')
    await click('Confirm match')
    const confirmed = await exported()
    assert.equal(confirmed.fingerprint, pending.fingerprint)
    assert.equal(confirmed.decision.candidate, '8.3.2')
    assert.deepEqual(imports, [
      'https://github.com/Toblerity/Fiona/issues/414',
      'https://github.com/pallets/click/issues/3085',
    ])
    assert.deepEqual(errors, [])
    console.log(
      '✓ Historical Click #3085 matched its snapshot. The 8.3.0 run exposed 8.3.2 in the export only after simulated confirmation',
    )
  } finally {
    await context.close()
  }
})
