import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

const live = process.env.STILLBROKEN_LIVE === '1'
const axe = process.env.SKIP_AXE !== '1'
const tested = []
const findings = []
await withBrowser(async ({ browser, url }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 945 },
    acceptDownloads: true,
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  page.setDefaultTimeout(6500)
  // Exercise the clipboard interface without touching the developer's clipboard.
  await page.addInitScript(() =>
    Object.defineProperty(navigator, 'clipboard', {
      value: {
        writeText: async (text) => {
          window.__copied = text
        },
      },
    }),
  )
  const requests = []
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('response', (response) => {
    if (response.status() >= 500) errors.push(response.url() + ' ' + response.status())
  })
  page.on('request', (request) => {
    if (!request.url().startsWith(url) && !request.url().startsWith('blob:'))
      errors.push('Unexpected browser request ' + request.url())
    if (request.url() === url + 'api/run') requests.push(request.postDataJSON())
  })
  const q = (s) => page.locator(s)
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: typeof name === 'string' })
  const click = async (name, scope) => button(name, scope).click()
  const visible = async (s) => q(s).first().waitFor({ state: 'visible' })
  const text = (s) => q(s).first().innerText()
  const modal = page.getByRole('dialog')
  const close = async () => {
    await page.keyboard.press('Escape')
    await modal.waitFor({ state: 'detached' })
  }
  const newRun = async () => {
    await page.keyboard.press('n')
    await modal.waitFor()
  }
  async function check(label) {
    tested.push(label)
    assert.equal(
      await q('dialog > header,dialog [role="banner"]').count(),
      0,
      'Second page banner in ' + label,
    )
    await page.evaluate(() => document.fonts.ready)
    assert.equal(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      true,
      'Page overflow on ' + label,
    )
    if (!axe) return
    const results = await new AxeBuilder({ page }).analyze()
    for (const issue of results.violations) {
      findings.push({
        screen: label,
        rule: issue.id,
        nodes: issue.nodes.slice(0, 3).map((n) => [n.target, n.failureSummary]),
      })
    }
  }
  const download = async (name) => {
    const pending = page.waitForEvent('download')
    await click(name)
    const file = await pending
    return { name: file.suggestedFilename(), buffer: await readFile(await file.path()) }
  }
  const exportFile = async (name) => {
    await click('Export results')
    return download(name)
  }
  const waitRun = async () => {
    await modal.waitFor({ state: 'detached' })
    await visible('.finding')
  }
  const waitProposal = async () => {
    await visible('.proposal')
    await visible('.mini-preview')
  }
  const run = async () => {
    await click(/^Run checks/)
    await waitRun()
  }
  const inspect = async () => {
    await click('Update a list, 1.8.0, fail. Inspect result')
    await visible('.observation')
    assert.match(await text('.observation'), /TypeError/)
    await check('Failed observation')
    await click(/Compare with 1\.9\.1/)
    assert.equal(
      await text('.observation>div:nth-child(1) code'),
      await text('.observation>div:nth-child(2) code'),
    )
    await close()
  }
  try {
    await page.goto(url)
    await visible('.finding')
    const studio = await page.evaluate(() => fetch('/api/bootstrap').then((r) => r.json()))
    const device = studio.planner.modes.find((m) => m.id === 'device')?.available
    assert.equal(await text('.finding h2'), 'Verified on 1.9.1')
    assert.deepEqual(await q('.trend .fraction').allTextContents(), ['0/4', '2/4', '4/4', '4/4', '4/4'])
    assert.equal(await q('.matrix-table .result-cell').count(), 20)
    assert.equal(await q('.matrix-table .result-cell.fail').count(), 6)
    assert.equal(await q('.matrix-table .result-cell.pass').count(), 14)
    assert.equal(requests.length, 1)
    assert.deepEqual(Object.keys(requests[0]).sort(), [
      'params',
      'probe_id',
      'reported',
      'target_python',
      'versions',
    ])
    await check('Initial investigation')
    await click(/^Show 2 controls/)
    assert.equal(await q('.matrix-table .control-row .result-cell.pass').count(), 10)
    await click(/^Hide 2 controls/)
    await inspect()
    await click(/1\.9\.0 Yanked/)
    assert.match(await text('dialog'), /was yanked/)
    await close()
    await click('View test')
    await visible('.code')
    await check('Python source')
    const py = await download('Download test')
    assert.equal(py.name, 'test_jsonpath_ng.py')
    assert.match(py.buffer.toString(), /unittest/)
    assert.doesNotMatch(py.buffer.toString(), /UserDict/)
    await click('Add UserDict check')
    await button('Remove extra check').waitFor()
    assert.match(await text('.patch-note'), /6\/7 checks/)
    assert.match(await text('.patch-note'), /passes 7\/7/)
    await check('Separate mutation control')
    const extended = await download('Download test')
    assert.equal(extended.name, 'test_jsonpath_mapping.py')
    assert.match(extended.buffer.toString(), /UserDict/)
    assert.equal((extended.buffer.toString().match(/def test_/g) || []).length, 7)
    await click('Remove extra check')
    assert.deepEqual((await download('Download test')).buffer, py.buffer)
    await close()
    await click('Edit draft')
    const draft = 'My editable response for review.'
    await q('.reply-editor').fill(draft)
    await click('Done editing')
    await click('Copy reply')
    await page.waitForFunction((t) => window.__copied === t, draft)
    await click('Useful')
    assert.equal(await button('Useful').getAttribute('aria-pressed'), 'true')
    await click('Re-run checks')
    await visible('.toast')
    assert.match(await text('.toast'), /same observations/)
    assert.equal(await text('.reply-text'), draft)
    const artifact = await exportFile('Replayable JSON')
    const saved = JSON.parse(artifact.buffer.toString())
    assert.equal(saved.decision.candidate, '1.9.1')
    assert.equal(saved.test, py.buffer.toString())
    assert.ok(!saved.report && !saved.plan)
    assert.equal((await exportFile('Python test')).buffer.toString(), saved.test)
    const md = await exportFile('Markdown report')
    assert.match(md.buffer.toString(), /Yanked/)
    assert.ok(md.buffer.toString().includes(saved.fingerprint))
    await click('Report & plan')
    await visible('.plan-info')
    assert.ok((await text('.plan-info')).includes('From report'))
    await check('Report and model')
    if (live && device) {
      await click('Cross-check')
      await q('.review-box small').waitFor({ timeout: 55000 })
      assert.match(await text('.review-box'), /Apple Foundation Models|Local classifier/)
    }
    await click('Run details')
    await check('Trace')
    assert.equal(await text('.fingerprint code'), saved.fingerprint)
    await click('Results')
    await click('Dark mode')
    await check('Dark results')
    await click('Light mode')
    console.log('✓ Measured outcomes, inspector, editable reply, local trace, rerun and three exports')
    await newRun()
    await check('New report')
    await click('Replay')
    await q('input[type=file]').setInputFiles({
      name: 'sample.json',
      mimeType: 'application/json',
      buffer: artifact.buffer,
    })
    await visible('.proposal')
    await check('Evidence replay')
    await click('Replay checks')
    await waitRun()
    assert.match(await text('.replay-note'), /Replay matched/)
    assert.equal(await text('.finding h2'), 'Measurements only')
    assert.doesNotMatch(await text('.reply-text'), /1\.9\.1/)
    assert.equal(await page.evaluate(() => localStorage.getItem('stillbroken.v1.history')), null)
    await page.reload()
    await page.getByText('Investigation unavailable').waitFor()
    await click('View investigations')
    await visible('.history-list')
    await check('Session history')
    await newRun()
    const entry = modal.getByLabel('What went wrong?')
    await entry.fill('I need better colors for my documentation theme, please add a dark stylesheet.')
    await click('Analyze report')
    await visible('.proposal')
    assert.match(await text('.proposal'), /No supported test|More detail needed/)
    assert.ok(await button(/^Run checks/).isDisabled())
    await check('Abstention')
    await close()
    await newRun()
    await click(/Optional value rejected/, modal)
    await click('Analyze report')
    await visible('.proposal')
    assert.match(await text('.proposal'), /More detail needed/)
    await click(/Review linked context/)
    await click('Include')
    await click('Analyze report')
    await waitProposal()
    assert.match(await text('.proposal'), /Option without an explicit value/)
    await modal.locator('.source-list summary').click()
    await check('Quoted input evidence')
    await close()
    await q('.engine-btn').click()
    await check('Preferences')
    await page.getByRole('switch', { name: 'Save history' }).click()
    await click(/Keyword baseline/, modal)
    await close()
    await newRun()
    await entry.fill(
      'Click 8.2.0. Passing --verbose returns False even with is_flag=True and type=click.BOOL. Expected True.',
    )
    await click('Analyze report')
    await waitProposal()
    assert.match(await text('.proposal'), /explicit type/i)
    await q('.scope-note summary').click()
    await click('Copy follow-up')
    await page.waitForFunction(() => window.__copied.includes('prompt or help text'))
    await check('Review proposal')
    await modal.locator('.option-inputs input').first().fill('renamed')
    await click('Cross-check')
    await q('.review-box small').waitFor()
    assert.match(await text('.review-box'), /Plans differ/)
    await click(/Environment/)
    await modal.getByLabel('Python target').selectOption('3.8')
    await run()
    assert.equal(requests.at(-1).params.name, 'renamed')
    assert.equal(requests.at(-1).target_python, '3.8')
    assert.equal(await text('.finding h2'), 'Scope needs review')
    assert.match(await text('.finding'), /No eligible upgrade verified for Python 3\.8/)
    await page.reload()
    await visible('.finding')
    assert.match(await text('.case-heading h1'), /Passing --verbose/)
    await click('Edit plan')
    await click('Report', modal)
    assert.match(await entry.inputValue(), /^Click 8\.2\.0/)
    assert.equal(await q('.fetched-title').count(), 0)
    await close()
    await page.keyboard.press('Control+k')
    await page.getByRole('combobox', { name: 'Search all' }).fill('Test library')
    await check('Search')
    await page.keyboard.press('Enter')
    await visible('.library-grid')
    assert.equal(await q('.test-card').count(), 10)
    await click('pydash')
    assert.equal(await q('.test-card').count(), 2)
    await check('Library')
    await q('.test-card').first().click()
    await visible('.mini-preview')
    await run()
    assert.match(await text('.finding'), /Still reproduces/)
    await click('Needs work')
    await q('.reason select').selectOption('scope')
    await q('.main-nav button').first().click()
    await visible('.history-row')
    assert.equal(await q('.history-row').count(), 2)
    await click('Review log')
    await check('Review log')
    const log = JSON.parse((await download('Download review log')).buffer.toString())
    assert.equal(log.entries.length, 1)
    assert.equal(log.entries[0].reason, 'scope')
    assert.ok(!log.entries[0].report && !log.entries[0].params)
    await close()
    await q('.history-row .icon-btn').first().click()
    await click('Delete run')
    await modal.waitFor({ state: 'detached' })
    assert.equal(await q('.history-row').count(), 1)
    await q('.engine-btn').click()
    await page.getByRole('switch', { name: 'Save history' }).click()
    await click('Remove saved copy')
    await close()
    assert.equal(await page.evaluate(() => localStorage.getItem('stillbroken.v1.history')), '[]')
    console.log(
      '✓ File replay, abstention, opt-in persistence, cross-check disagreement, Python target, search and library',
    )
    await click('Benchmarks')
    await visible('.bench-row')
    await check('Evaluation')
    const datasets = page.getByLabel('Dataset', { exact: true })
    if (await datasets.locator('option[value=validation]').count()) {
      assert.equal(await q('.bench-row').count(), 60)
      await click(/Evidence check/, q('.score-grid'))
      await q('.impact summary').click()
      assert.match(await text('.impact'), /3 of 15 upgrade suggestions/)
      await check('Automatic acceptance study')
      await click(/Inspect the dotted key/)
      assert.match(await text('.replay-outcome'), /1\.9\.1.*No approved test/)
      await close()
      await q('.impact summary').click()
      await click('See false proposals')
      assert.equal(await q('.bench-row').count(), 4)
      await click('Release advice')
      await visible('.advice-grid.choice,.advice-grid .choice')
      await check('Release decisions')
      assert.equal(await q('.bench-row').count(), 20)
      await page.getByLabel('Filter release decisions').selectOption('changes')
      assert.equal(await q('.bench-row').count(), 3)
      await q('.bench-row').first().click()
      await check('Decision comparison')
      await click('Review this test')
      await visible('.mini-preview')
      await close()
      await click('Field coverage')
      await visible('.field-summary')
      await check('Public issue coverage')
      assert.equal(await q('.bench-row').count(), 50)
      await page.getByLabel('Issue group').selectOption('other_issue_ids')
      assert.equal(await q('.bench-row').count(), 29)
      await page.getByLabel('Filter field results').selectOption('eligible')
      assert.equal(await q('.bench-row').count(), 1)
      await q('.bench-row').first().click()
      await check('Public issue details')
      await click('Open in importer')
      assert.match(await q('input[type=url]').inputValue(), /click\/issues\/3085/)
      await close()
      await click('Test selection')
      await visible('.bench-row')
      await datasets.selectOption('holdout')
      await visible('.score-change')
    }
    assert.equal(await q('.bench-row').count(), 40)
    await click(/Apple Foundation Models/, q('.score-grid'))
    await page.getByLabel('Filter cases').selectOption('miss')
    assert.ok((await q('.bench-row').count()) > 0)
    await q('.bench-row').first().click()
    await check('Scored case')
    await click('Try this report')
    assert.ok((await entry.inputValue()).length > 10)
    await close()
    await page.getByLabel('Planner version').selectOption('v1')
    assert.equal(await q('.score-grid button').count(), 2)
    await datasets.selectOption('original')
    await visible('.bench-row')
    assert.equal(await q('.bench-row').count(), 36)
    await click(/^Development/)
    assert.equal(await q('.bench-row').count(), 4)
    await page.getByLabel('Planner version').selectOption('v2')
    const report = JSON.parse((await download('Dataset & scores')).buffer.toString())
    assert.equal(report.cases.length, 70)
    assert.equal(report.local_model.version, 'pa-tfidf-2')
    await click('Still Broken home')
    await visible('.finding')
    for (const width of [320, 360, 390, 768, 881, 1024, 1440]) {
      await page.setViewportSize({ width, height: 850 })
      assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth), 'overflow at ' + width)
    }
    await page.setViewportSize({ width: 390, height: 844 })
    assert.equal(await q('.compact-matrix .result-cell:visible').count(), 20)
    assert.equal(await q('.matrix-table:visible').count(), 0)
    await check('Mobile results')
    await inspect()
    await click('Toggle sidebar')
    await visible('dialog.mobile-nav')
    await check('Mobile navigation')
    await click('New investigation', modal)
    await check('Mobile report')
    await close()
    await click('Toggle sidebar')
    await click('Benchmarks', modal)
    await visible('.bench-row')
    await check('Mobile evaluation')
    await click('Release advice')
    await visible('.arm-list')
    await check('Mobile decisions')
    await click('Field coverage')
    await visible('.field-summary')
    await check('Mobile field study')
    await page.setViewportSize({ width: 320, height: 736 })
    await check('Narrow field study')
    console.log('✓ Versioned benchmark explorer and responsive workbench from 320 to 1440 pixels')
    if (live) {
      await page.setViewportSize({ width: 1280, height: 920 })
      await newRun()
      await click('GitHub issue')
      await q('input[type=url]').fill('https://github.com/pallets/click/issues/3185')
      await click('Import issue')
      await visible('.context-links')
      await click('Analyze report')
      await visible('.proposal')
      assert.ok(await button(/^Run checks/).isDisabled())
      await click('Report', modal)
      await click('Include')
      await button('Remove').waitFor({ timeout: 15000 })
      await click('Analyze report')
      await waitProposal()
      await run()
      assert.equal(requests.at(-1).probe_id, 'click-optional-value')
      assert.equal(requests.at(-1).reported, '8.3.1')
      console.log(
        '✓ Live read-only GitHub import and linked issue' +
          (device ? ' with separate native inference check' : ''),
      )
    }
    assert.deepEqual(errors, [])
    assert.deepEqual(findings, [])
    console.log('✓ ' + tested.length + ' browser states checked' + (axe ? ' with axe-core' : ''))
  } catch (e) {
    console.error('Stopped at', page.url(), (await page.locator('body').innerText()).slice(-1050))
    if (findings.length) console.error(JSON.stringify(findings, null, 2))
    throw e
  } finally {
    await context.close()
  }
})
