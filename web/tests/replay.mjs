// Full example import, execution, export and re-entry. External reads are opt-in.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

await withBrowser(async ({ browser, url }) => {
  const context = await browser.newContext({
    acceptDownloads: true,
    viewport: { width: 1360, height: 882 },
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  page.setDefaultTimeout(13000)
  const errors = []
  const runs = []
  const issueReads = []
  let screens = 0
  const q = (s) => page.locator(s)
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: typeof name === 'string' })
  const click = async (name, scope) => button(name, scope).click()
  const scan = async (label) => {
    await page.evaluate(() => document.fonts.ready)
    const overflow = await page.evaluate(() =>
      [
        document.documentElement,
        ...document.querySelectorAll('dialog[open],.dialog-body,.replay-results,.lab-preview'),
      ]
        .filter((x) => x.scrollWidth > x.clientWidth + 1)
        .map((x) => [x.tagName, x.className, x.scrollWidth, x.clientWidth]),
    )
    assert.deepEqual(overflow, [], label + ' overflows')
    if (process.env.SKIP_AXE !== '1') {
      const audit = await new AxeBuilder({ page }).analyze()
      for (const v of audit.violations)
        errors.push([label, v.id, v.nodes[0].html.slice(0, 135), v.nodes[0].failureSummary.slice(0, 130)])
    }
    screens++
  }
  const save = async (label) => {
    const download = page.waitForEvent('download')
    await click(label)
    const file = await download
    return await readFile(await file.path(), 'utf8')
  }
  const run = async (count) => {
    const reply = page.waitForResponse((r) => r.url() === url + 'api/examples/run')
    await click('Run on ' + count + ' releases')
    const outcome = await (await reply).json()
    assert.equal(outcome.observed, count)
    assert.equal(outcome.repeats, 3)
    assert.equal(outcome.processes, 2)
    assert.ok(outcome.releases.every((r) => !r.error && r.result && r.observation_id.length === 64))
    assert.ok(!outcome.decision)
    await q('.result-rows').waitFor()
    return outcome
  }
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('response', (res) => {
    if (res.status() >= 500) errors.push([res.status(), res.url()])
  })
  page.on('request', (r) => {
    if (!r.url().startsWith(url) && !r.url().startsWith('blob:')) errors.push('Outside local server')
    if (r.url() === url + 'api/examples/run' || r.url() === url + 'api/examples/replay')
      runs.push(r.postDataJSON())
    if (r.url() === url + 'api/issue') issueReads.push(r.postDataJSON().url)
    if (r.url() === url + 'api/run') errors.push('Unexpected curated test')
  })
  await page.goto(url + '#/replay')
  await q('.lab-run button').waitFor()
  await scan('initial')
  assert.equal(runs.length, 0)
  await q('.lab-releases summary').click()
  await click('Latest two')
  await button('Run on 2 releases').waitFor()
  await q('.lab-selection').getByText('Clear', { exact: true }).click()
  assert.ok(await button('Run on 0 releases').isDisabled())
  await click('Select all')
  await q('.lab-releases summary').click()
  await q('.lab-detail summary').first().click()
  assert.match(await q('.lab-preview').innerText(), /from jsonpath_ng.ext import parse/)
  await scan('expanded')
  const initial = await run(17)
  assert.match(await q('.replay-summary h1').innerText(), /1\.8\.0/)
  assert.equal(await q('.lab-observation').count(), 2)
  assert.deepEqual(
    runs[0].versions,
    initial.releases.map((r) => r.version),
  )
  assert.equal(runs[0].confirmed, true)
  assert.ok(!('spec' in runs[0]))
  await scan('change')
  const raw = await save('Save receipt')
  const markdown = await save('Markdown')
  assert.equal(raw, initial.receipt)
  assert.ok(!raw.includes('from jsonpath_ng'))
  assert.ok(markdown.includes(initial.digest) && markdown.includes('TypeError'))
  await click('Dark mode')
  await page.setViewportSize({ width: 354, height: 832 })
  await q('.lab-provenance summary').click()
  await scan('mobile hashes')
  await click('Review inputs')
  await scan('mobile edit')
  const picker = q('input[aria-label="Example receipt"]')
  const upload = (input, raw) =>
    input.setInputFiles({ name: 'saved.json', mimeType: 'application/json', buffer: Buffer.from(raw) })
  await upload(picker, raw.replace('TypeError', 'Other'))
  await page.getByText(/receipt changed/).waitFor()
  assert.equal(runs.length, 1)
  await upload(picker, raw)
  await button('Replay 17 releases').waitFor()
  await scan('saved')
  await click('Replay 17 releases')
  await page.getByText(/Replay matches every saved/).waitFor()
  assert.equal(runs.length, 2)
  await click('Review inputs')
  await page.setViewportSize({ width: 1440, height: 924 })
  await click(/Separate stderr/)
  const c = await run(28)
  assert.equal(c.distinct, 3)
  await scan('click')
  await click('Review inputs')
  await click(/Dictionary values/)
  const p = await run(7)
  assert.deepEqual(p.matching, ['8.1.0'])
  assert.match(await save('Markdown'), /Exact typed matches on 8\.1\.0/)
  await scan('pydash')
  await click('Review inputs')
  await click(/Heading crash/)
  await button('Run on 16 releases').waitFor()
  await q('.lab-releases summary').click()
  const archived = q('.lab-grid [type=checkbox]')
  assert.equal(await archived.count(), 26)
  const archiveCount = await q('.lab-grid [type=checkbox]:not(:disabled)').count()
  assert.ok([21, 26].includes(archiveCount))
  assert.equal(await q('.lab-grid [type=checkbox]:checked').count(), 16)
  assert.equal(await q('.lab-grid [type=checkbox]:checked:disabled').count(), 0)
  await click('Select all')
  await button('Run on ' + archiveCount + ' releases').waitFor()
  await scan('Markdown archive')
  await click('Default 16')
  await button('Run on 16 releases').waitFor()
  await q('.lab-releases summary').click()
  const m = await run(16)
  assert.equal(m.distinct, 2)
  assert.match(await q('.replay-summary h1').innerText(), /3\.11\.3/)
  assert.deepEqual(await q('.lab-observation h3').allTextContents(), [
    'HTML returned',
    'TypeError',
    'HTML returned',
  ])
  assert.equal(await q('.lab-observation h1, .lab-observation strong, .lab-observation .toc').count(), 0)
  assert.match(await q('.result-rows').innerText(), /<h1 .*Release notes<\/h1>/)
  assert.equal(m.releases.filter((row) => row.result.exception === 'TypeError').length, 1)
  assert.ok((await q('.lab-change').innerText()).includes('3.11.3'))
  await scan('Markdown')
  const compareHTML = q('.html-check')
  const expectedText = compareHTML.locator('textarea')
  const originalRuns = runs.length
  await compareHTML.locator(':scope > summary').click()
  await click('Check empty output', compareHTML)
  assert.match(await compareHTML.innerText(), /0 exact matches/)
  await compareHTML.locator('select').selectOption('3.11.4')
  const baseline = await expectedText.inputValue()
  assert.equal(baseline, '<h1 id="release-notes">Release notes</h1>')
  assert.equal(await compareHTML.locator('.html-groups').count(), 0)
  await click('Check HTML', compareHTML)
  assert.match(await compareHTML.innerText(), /15 exact matches across 16 releases/)
  assert.equal(await compareHTML.locator('dd').last().innerText(), '3.11.3')
  await scan('expected HTML')
  const unit = compareHTML.locator('.markdown-unit')
  await unit.locator('summary').click()
  const preview = unit.locator('[aria-label="Python test preview"]')
  const downloaded = await save('Download Python test')
  assert.equal(downloaded, await preview.textContent())
  assert.ok(downloaded.includes(m.digest))
  assert.match(downloaded, /Expected HTML from Python-Markdown 3\.11\.4/)
  assert.ok(downloaded.includes(JSON.stringify(baseline)))
  assert.ok(downloaded.includes(JSON.stringify(m.spec.source)))
  assert.match(downloaded, /self\.assertEqual\(actual, expected\)/)
  assert.match(await unit.innerText(), /python3 test_markdown_[a-f0-9]{12}\.py/)
  await scan('portable Python test')
  await expectedText.fill(baseline + '\n')
  assert.equal(await unit.count(), 0)
  assert.equal(await compareHTML.locator('select').inputValue(), '')
  assert.equal(await compareHTML.locator('.html-groups').count(), 0)
  await click('Check HTML', compareHTML)
  assert.match(await compareHTML.innerText(), /0 exact matches/)
  const myExpectation = '<img src="/never-loaded" alt="expected-only"/>'
  await expectedText.fill(myExpectation)
  await click('Check HTML', compareHTML)
  assert.equal(await compareHTML.locator('img').count(), 0)
  assert.ok(!(await save('Markdown')).includes('expected-only'))
  assert.ok(!(await save('Save receipt')).includes('expected-only'))
  assert.ok(await page.evaluate(() => !JSON.stringify(localStorage).includes('expected-only')))
  assert.equal(runs.length, originalRuns)
  await page.setViewportSize({ width: 320, height: 834 })
  await unit.locator('summary').click()
  assert.match(await unit.innerText(), /No measured release returned this HTML/)
  assert.ok((await save('Download Python test')).includes(JSON.stringify(myExpectation)))
  assert.equal(await compareHTML.locator('img').count(), 0)
  await scan('phone expectation')
  await expectedText.fill('x'.repeat(64001))
  assert.equal(await button('Check HTML', compareHTML).isDisabled(), true)
  assert.match(await compareHTML.innerText(), /No comparison was made/)
  assert.equal(await unit.count(), 0)
  await click('Clear expectation', compareHTML)
  assert.equal(await expectedText.inputValue(), '')
  await page.setViewportSize({ width: 1360, height: 882 })
  await click('Review inputs')
  await click(/End of day/)
  const d = await run(9)
  assert.equal(d.distinct, 2)
  assert.match(await q('.replay-summary h1').innerText(), /2\.8\.0/)
  await q('.lab-difference > summary').click()
  assert.match(await q('.lab-difference .remove').first().innerText(), /03-01/)
  assert.match(await q('.lab-difference .add').first().innerText(), /03-02/)
  await button('Copy comparison').waitFor()
  await q('.lab-ci summary').click()
  const command = q('.lab-ci pre')
  assert.match(await command.innerText(), /check --reference 2\.7\.5 --version 2\.8\.0/)
  assert.equal(await save('Download test receipt'), d.receipt)
  await button('Copy command').waitFor()
  const from = q('.lab-pair select').first()
  const to = q('.lab-pair select').last()
  assert.equal(await from.inputValue(), '2.7.5')
  await scan('date comparison')
  await from.selectOption('2.8.0')
  assert.equal(await to.inputValue(), '2.7.5')
  await to.selectOption('4.0.0')
  assert.match(await command.innerText(), /check --reference 2\.8\.0 --version 4\.0\.0/)
  assert.match(await q('.lab-difference > p').innerText(), /exactly the same/)
  await from.selectOption('2.7.0')
  await page.setViewportSize({ width: 340, height: 760 })
  await scan('phone comparison')
  await page.setViewportSize({ width: 1440, height: 924 })
  await click('Review inputs')
  await click('Clear')
  await q('.lab-editor textarea').fill('jsonpath_ng.parse("$.value").find(get_document())')
  await page.getByText('No complete example yet').waitFor()
  assert.equal(await q('.lab-run button').count(), 0)
  await q('.lab-request summary').click()
  assert.match(await q('.lab-request p').innerText(), /literal path/)
  assert.doesNotMatch(await q('.lab-request p').innerText(), /get_document/)
  await button('Copy request').waitFor()
  await scan('missing inputs')
  const fallback = q('.lab-fallback')
  const related = page.waitForResponse((r) => r.url() === url + 'api/related')
  await click('Find related tests', fallback)
  const lookup = await related
  assert.deepEqual(lookup.request().postDataJSON(), {
    package: 'jsonpath-ng',
    report: { title: '', body: 'jsonpath_ng.parse("$.value").find(get_document())' },
  })
  assert.equal((await lookup.json()).default, 'keyword')
  await fallback.locator('.related-results').waitFor()
  await scan('lookup without a replay')
  await page.setViewportSize({ width: 360, height: 860 })
  await click('Semantic', fallback)
  await scan('phone test search')
  await q('.lab-editor textarea').fill('Click shell completion suggests hidden commands in the shell')
  await q('.lab-request summary').waitFor()
  await click('Find related tests', fallback)
  await fallback.locator('.related-results').waitFor()
  assert.equal(await fallback.locator('select').inputValue(), 'click')
  assert.match(
    await fallback.locator('ol a').first().getAttribute('href'),
    /github\.com\/pallets\/click\/blob\//,
  )
  await fallback.locator('.reading-caution').waitFor()
  await page.getByPlaceholder('What happened?').fill('CliRunner with stdin missing file name')
  await q('.lab-editor textarea').fill(
    'Click File on stdin has no name in CliRunner. File attributes on stdin are missing under the test.',
  )
  await q('.lab-request summary').waitFor()
  await click('Find related tests', fallback)
  const lead = fallback.locator('.reading-lead')
  await lead.waitFor()
  assert.match(await lead.innerText(), /test_file_stdin_attrs/)
  assert.match(await lead.locator('a').getAttribute('href'), /tests\/test_testing.py#L431-L439/)
  await scan('model suggests a starting point')
  await q('.lab-editor textarea').fill('Click shell completion with an api_key=FAKE-PLACEHOLDER')
  await page.getByText('Use a sanitized example').waitFor()
  assert.equal(await fallback.count(), 0)
  await page.setViewportSize({ width: 1440, height: 924 })
  const modal = page.getByRole('dialog')
  await click('New investigation')
  await modal
    .locator('textarea')
    .first()
    .fill(
      "from jsonpath_ng.ext import parse\nparse('$[?(active == true)]').find([{'active': True},{'active': None}])",
    )
  await click('Analyze report', modal)
  await modal.locator('.sample-found').waitFor()
  assert.doesNotMatch(await modal.innerText(), /Which negative index/)
  await scan('routed')
  await click('Review example', modal)
  await button('Run on 17 releases').waitFor()
  assert.match(await q('.lab-editor textarea').inputValue(), /active/)
  assert.equal(runs.length, 6)
  await click('New investigation')
  await click('Replay', modal)
  await upload(modal.locator('input[type=file]'), raw)
  await click('Review example', modal)
  await button('Replay 17 releases').waitFor()
  assert.equal(runs.length, 6)
  assert.ok(await page.evaluate(() => !JSON.stringify(localStorage).includes('active == true')))
  await click('Light mode')
  if (process.env.STILLBROKEN_LIVE === '1') {
    await click('Import issue')
    await q('.lab-import input').fill('https://github.com/jsonpath-ng/jsonpath-ng/issues/51')
    await click('Read issue')
    await button('Run on 17 releases').waitFor()
    const result = await run(17)
    assert.equal(result.spec.path, 'id,name,child.[*].id')
    await scan('live example')
    await click('Review inputs')
    await click('Import issue')
    await q('.lab-import input').fill('https://github.com/Python-Markdown/markdown/issues/1712')
    await click('Read issue')
    await button('Run on 16 releases').waitFor()
    const issue = await run(16)
    assert.deepEqual(
      issue.releases.filter((r) => r.result.exception === 'TypeError').map((r) => r.version),
      ['3.11.3'],
    )
    await compareHTML.locator('summary').click()
    await expectedText.fill('<h1 id="hello">Hello</h1>')
    await click('Check HTML', compareHTML)
    assert.match(await compareHTML.innerText(), /15 exact matches across 16 releases/)
    assert.equal(await compareHTML.locator('dd').last().innerText(), '3.11.3')
    await scan('live Markdown import')
  }
  await page.goto(url + '#/replay/markdown')
  await button('Run on 16 releases').waitFor()
  assert.match(await q('.lab-editor textarea').inputValue(), /data-toc-label/)
  const before = [issueReads.length, runs.length]
  await page.goto(url + '#/benchmarks/coverage')
  await q('.coverage-panel').waitFor()
  const report = JSON.parse(await save('Results'))
  assert.equal(Object.keys(report.cohorts).length, 12)
  const cards = q('.coverage-cohorts button')
  assert.equal(await cards.count(), 4)
  const changes = q('.coverage-panel h3')
  const filter = q('select[aria-label="Filter proposed checks"]')
  const cases = q('.coverage-list details')
  const first = report.cohorts.commands
  assert.equal(first.score.total, 197)
  assert.equal(first.fresh, true)
  assert.match(await changes.innerText(), new RegExp('^' + first.score.combined + ' of 197'))
  await scan('coverage')
  for (const [i, id] of ['commands', 'documents', 'calendar', 'development'].entries()) {
    const group = report.cohorts[id]
    await cards.nth(i).click()
    assert.equal(await cards.nth(i).getAttribute('aria-pressed'), 'true')
    assert.match(
      await changes.innerText(),
      new RegExp('^' + group.score.combined + ' of ' + group.score.total),
    )
    assert.equal(await q('.coverage-lost a').count(), group.losses.length)
    assert.equal(await q('.coverage-strip .seen').count(), group.score.symptom_observed)
    assert.equal(await q('.coverage-strip .fit').count(), group.score.combined)
    assert.equal(await cases.count(), Math.min(6, group.cases.length))
    await filter.selectOption('disputed')
    assert.equal(
      await cases.count(),
      Math.min(6, group.cases.filter((c) => c.grades[0] !== c.grades[1]).length),
    )
    await filter.selectOption('named')
    assert.equal(
      await cases.count(),
      Math.min(6, group.cases.filter((c) => c.reported_tested && c.symptom.includes(c.reported)).length),
    )
  }
  await filter.selectOption('reproduced')
  await q('.coverage-consumers summary').click()
  const recent = JSON.parse(await save('Download 2026 data'))
  assert.equal(Object.keys(recent.scores).length, 5)
  const year = JSON.parse(await save('Save year breakdown'))
  assert.equal(year.unique, 2034)
  assert.equal(year.unseen, 1794)
  assert.equal(year.unseen_in_year, 112)
  const actualIssues = Object.values(year.samples).flatMap((s) => s.issues)
  assert.equal(new Set(actualIssues.map((x) => x.sha256)).size, 112)
  assert.ok(actualIssues.every((r) => r.created.startsWith('2026-')))
  assert.equal(await q('.coverage-year tbody tr').count(), 3)
  assert.deepEqual(await q('.coverage-year tbody tr').nth(1).locator('td').allTextContents(), [
    '47',
    '15',
    '12',
    '12',
  ])
  assert.equal(await q('.coverage-imports tbody tr').count(), 5)
  for (const [i, { revised }] of Object.values(recent.scores).entries()) {
    assert.ok(revised.total <= 25)
    const details = await q('.coverage-imports tbody tr').nth(i).locator('td').allTextContents()
    assert.deepEqual(details.map(Number), [
      revised.total,
      revised.total - revised.no_candidate,
      revised.combined,
      revised.symptom_observed,
    ])
  }
  await scan('2026 downstream issues')
  await q('.coverage-lookup summary').click()
  await q('.coverage-versions summary').click()
  const supplemental = JSON.parse(await save('Save follow-up results'))
  const methods = supplemental.click.search.methods
  assert.deepEqual(
    [methods.keyword.useful, methods.keyword.offered, methods.highlight.useful, methods.highlight.offered],
    [59, 166, 47, 76],
  )
  assert.equal(supplemental.click.leads.length, 76)
  assert.deepEqual(await q('.coverage-lookup tbody tr').last().locator('td').allTextContents(), [
    '76',
    '47',
    '13',
    '61.8%',
  ])
  assert.equal(await button('Inspect Click #1064').count(), 1)
  assert.equal(await button('Inspect Click #1823').count(), 1)
  for (const [i, group] of ['revisited', 'mdhistory'].entries()) {
    const { standard, extended, added_symptoms } = supplemental.markdown[group]
    assert.equal(extended.total, i ? 120 : 17)
    assert.equal(extended.symptom_observed, standard.symptom_observed + added_symptoms.length)
    assert.deepEqual(
      (await q('.coverage-versions tbody tr').nth(i).locator('td').allTextContents()).map(Number),
      [extended.total, extended.combined, standard.symptom_observed, extended.symptom_observed],
    )
  }
  await q('.coverage-merged summary').click()
  const upstream = JSON.parse(await save('Save assertion audit'))
  assert.equal(upstream.cases.length, 21)
  const comparisons = upstream.cases.filter((r) => r.comparison)
  assert.equal(comparisons.length, 5)
  for (const [i, row] of comparisons.entries()) {
    const choice = q('.coverage-merged select')
    await choice.selectOption(String(row.number))
    await click('Inspect Markdown #' + row.number)
    assert.equal(
      await modal.locator('input[type=url]').inputValue(),
      'https://github.com/' + row.repo + '/issues/' + row.number,
    )
    await page.keyboard.press('Escape')
    const cells = q('.coverage-merged tbody tr').nth(i)
    const { line, end, same, different, symptom } = row.comparison
    assert.ok(same.includes('3.11.4'))
    assert.equal(
      await cells.locator('td a').getAttribute('href'),
      'https://github.com/' + row.repo + '/blob/' + row.commit + '/' + row.path + '#L' + line + '-L' + end,
    )
    assert.deepEqual((await cells.locator('td').allTextContents()).slice(1).map(Number), [
      same.length,
      different.length,
      symptom.length,
    ])
  }
  await scan('Click and Markdown comparisons')
  await q('.coverage-history summary').click()
  await q('.coverage-rules summary').click()
  assert.equal(await q('.coverage-history .coverage-blind').count(), 11)
  assert.equal(await q('.coverage-history tbody tr').count(), 12)
  await cases.first().locator('summary').click()
  await scan('coverage history')
  const href = await cases.first().locator('a').getAttribute('href')
  await click('Inspect issue', cases.first())
  assert.equal(await modal.locator('input[type=url]').inputValue(), href)
  await page.keyboard.press('Escape')
  await click('Earlier Click', q('.coverage-history'))
  assert.match(await changes.innerText(), /of 150/)
  assert.equal(
    await cards.evaluateAll((buttons) => buttons.some((b) => b.getAttribute('aria-pressed') === 'true')),
    false,
  )
  assert.equal(await filter.inputValue(), 'all')
  await click('Dark mode')
  await page.setViewportSize({ width: 360, height: 860 })
  await scan('dark coverage on phone')
  await cards.nth(1).click()
  await filter.selectOption('all')
  await cases.first().locator('summary').click()
  await scan('phone case')
  assert.deepEqual([issueReads.length, runs.length], before)
  await page.setViewportSize({ width: 1360, height: 882 })
  await page.route(
    '**/api/issue',
    (route) =>
      route.fulfill({
        json: {
          title: 'Changed title',
          body: 'A different report',
          url: route.request().postDataJSON().url,
          links: [],
        },
      }),
    { times: 1 },
  )
  await click('Inspect issue', cases.first())
  await click('Import issue', modal)
  await modal.getByText(/issue has changed since the study/).waitFor()
  await modal.locator('textarea').first().fill('My edited report')
  await modal.getByText(/Edited report/).waitFor()
  await scan('snapshot drift')
  await page.keyboard.press('Escape')
  if (process.env.STILLBROKEN_LIVE === '1') {
    if (!(await q('.coverage-consumers').evaluate((e) => e.open)))
      await q('.coverage-consumers summary').click()
    if (!(await q('.coverage-lookup').evaluate((e) => e.open))) await q('.coverage-lookup summary').click()
    for (const issue of [1064, 1823]) {
      await click('Inspect Click #' + issue)
      await click('Import issue', modal)
      await modal.getByText(/title and body match the study snapshot/).waitFor()
      await click('Analyze report', modal)
      await modal.locator('.replay-path').waitFor()
      await click('Find related tests', modal)
      const reading = modal.locator('.reading-lead a')
      await reading.waitFor()
      const expected = supplemental.click.leads.find((r) => r.number === issue)
      assert.equal(await reading.getAttribute('href'), expected.url)
      assert.equal(await reading.innerText(), expected.test)
      await scan('live Click suggestion ' + issue)
      await page.keyboard.press('Escape')
    }
    await click('Inspect OpenVoiceOS #477')
    await click('Import issue', modal)
    await modal.getByText(/title and body match the study snapshot/).waitFor()
    await scan('current snapshot')
    await click('Analyze report', modal)
    await modal.locator('.sample-found').waitFor()
    await click(/Compare this example on 9 releases/, modal)
    const live = await run(9)
    assert.equal(live.package, 'python-dateutil')
    await scan('2026 example replay')
  }
  await context.close()
  assert.deepEqual(errors, [])
  console.log('Example replay passed on ' + screens + ' views with ' + runs.length + ' confirmed runs.')
})
