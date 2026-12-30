// Exercise the delivery of the protocol with scripted UI events. This is QA.
// The downloaded fixture lives in a disposable Playwright profile for this test only.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdir, readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

await withBrowser(async ({ browser, url, root }) => {
  const context = await browser.newContext({
    viewport: { width: 1380, height: 920 },
    acceptDownloads: true,
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  page.setDefaultTimeout(6200)
  const output = join(root, '.work', 'pilot-screens')
  await mkdir(output, { recursive: true })
  const problems = []
  const calls = []
  const loc = (s) => page.locator(s)
  const button = (name) => page.getByRole('button', { name, exact: typeof name === 'string' })
  const click = (name) => button(name).click()
  const control = (name) => page.getByRole('combobox', { name, exact: true })
  const check = async (name) => {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: join(output, name + '.png') })
    assert.ok(
      await page.evaluate(() => innerWidth >= document.documentElement.scrollWidth),
      name + ' horizontal overflow',
    )
    if (process.env.SKIP_AXE === '1') return
    const result = await new AxeBuilder({ page }).analyze()
    for (const v of result.violations)
      problems.push([name, v.id, v.nodes.slice(0, 2).map((n) => [n.target, n.failureSummary])])
  }
  page.on('pageerror', (e) => problems.push(e.message))
  page.on('request', (request) => {
    const path = request.url().slice(url.length)
    if (!request.url().startsWith(url)) problems.push(request.url())
    if (path.startsWith('api/')) calls.push(path)
    if (path === 'api/plan' && request.postDataJSON().mode !== 'local') problems.push('unexpected provider')
    if (path === 'api/pilot/check')
      assert.deepEqual(Object.keys(request.postDataJSON()).sort(), [
        'params',
        'probe_id',
        'reported',
        'target_python',
      ])
  })
  const answers = JSON.parse(await readFile(join(root, 'benchmarks/pilot.json'), 'utf8')).cases
  async function next() {
    await click('Record answer')
    await click('Next report')
  }
  try {
    await page.goto(url + '?pilot=A')
    await control('Schedule').waitFor()
    await check('welcome')
    assert.equal(calls.join(','), 'api/bootstrap')
    await click('Start review')
    for (const [i, row] of answers.entries()) {
      await page.getByText(row.body, { exact: true }).waitFor()
      await page.waitForFunction(() => !document.querySelector('.pilot-grid fieldset')?.disabled)
      const proposed = await loc('.pilot-grid .proposal').count()
      assert.equal(proposed, Number('01101001'[i]))
      if (i === 0) await check('manual')
      if (i === 1) await check('assisted')
      if (row.params) {
        if (i === 0) {
          await control('Choose a test').selectOption('jsonpath-nonmapping')
          await page.getByLabel('Reported release').fill('1.8.0')
          await control('Choose a test').selectOption('')
        }
        await control('Choose a test').selectOption(row.choice)
        if (i === 0) assert.equal(await page.getByLabel('Reported release').inputValue(), '')
        for (const [name, value] of Object.entries(row.params)) {
          const box = loc('.option-inputs label')
            .filter({ hasText: new RegExp('^' + name.replaceAll('_', ' '), 'i') })
            .locator('input,select')
          if ((await box.evaluate((n) => n.nodeName)) === 'INPUT') await box.fill(String(value))
          else await box.selectOption(String(value))
        }
        await page.getByLabel('Reported release').fill(row.reported)
        await control('Python target').selectOption(row.target_python)
        await click('Run checks')
        await loc('.matrix-panel').waitFor()
        assert.equal(await loc('.matrix-panel .recommended').count(), 0)
        if (i === 0) {
          await check('evidence')
          await click('View test')
          await loc('dialog pre').waitFor()
          await page.keyboard.press('Escape')
        }
        if (row.target_python === '3.10')
          assert.match(await loc('.pilot-grid').innerText(), /does not meet the selected Python constraints/)
      }
      await control('Your response').selectOption(row.action)
      if (row.candidate) {
        assert.equal(await button('Record answer').isDisabled(), true)
        await control('Which release?').selectOption(row.candidate)
      }
      if (i === answers.length - 1) await click('Record answer')
      else await next()
    }
    assert.equal(calls.filter((path) => path === 'api/plan').length, 4)
    assert.equal(calls.filter((path) => path === 'api/pilot/check').length, 4)
    assert.ok(
      calls.every((path) => ['api/bootstrap', 'api/pilot/A', 'api/plan', 'api/pilot/check'].includes(path)),
    )
    await button('Download session JSON').waitFor()
    await check('done')
    const pending = page.waitForEvent('download')
    await click('Download session JSON')
    const file = await (await pending).path()
    const raw = await readFile(file, 'utf8')
    assert.doesNotMatch(raw, /folio|quay|params|body|report_text|target_python/)
    const session = JSON.parse(raw)
    assert.equal(session.answers.length, 8)
    for (const [i, row] of session.answers.entries()) {
      assert.equal(row.id, answers[i].id)
      assert.equal(row.choice, answers[i].choice)
      assert.equal(row.candidate, answers[i].candidate)
      assert.ok(row.elapsed_ms >= row.hidden_ms && row.elapsed_ms > 0)
    }
    // Run the scorer in a child process, with no output file or participation claim.
    const score = execFileSync(process.env.PYTHON || 'python3', ['-B', '-m', 'benchmarks.pilot', file], {
      cwd: root,
      encoding: 'utf8',
    })
    assert.ok(score.length > 0)
    await click('Clear answers')
    await click('Discard session')
    assert.equal(await page.evaluate(() => localStorage.length), 0)
    await page.setViewportSize({ width: 320, height: 760 })
    await control('Schedule').selectOption('D')
    await check('phone')
    await click('Practice')
    for (let i = 0; i < 8; i++) {
      await page.getByText(answers[7 - i].body, { exact: true }).waitFor()
      if (i === 0) {
        await control('Choose a test').selectOption('jsonpath-nonmapping')
        await check('phone-review')
        await click('Run checks')
        await loc('.matrix-panel').waitFor()
        await check('phone-check')
      }
      await control('Your response').selectOption('skip')
      if (i === 7) await click('Record answer')
      else await next()
    }
    await page.getByText('Practice complete').waitFor()
    assert.equal(await button('Download session JSON').count(), 0)
    assert.equal(await page.evaluate(() => localStorage.length), 0)
    assert.deepEqual(problems, [])
    console.log(
      '✓ Reviewer protocol tested with scripted answers on desktop and phone, export scoring, 8 UI states, no saved responses',
    )
  } catch (e) {
    console.log((await loc('body').innerText()).slice(-1050))
    if (problems.length) console.log(JSON.stringify(problems).slice(0, 1300))
    throw e
  } finally {
    await context.close()
  }
})
