// Browser regressions for late completions, manual overrides and local persistence.
// All routes stay on the ephemeral workbench. No external issue or model is used.
import assert from 'node:assert/strict'
import { withBrowser } from './browser.mjs'

await withBrowser(async ({ browser, url }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 945 },
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  const errors = []
  context.on('page', (p) => p.on('pageerror', (e) => errors.push(e.message)))
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(6500)
  const click = (name, scope = page) =>
    scope.getByRole('button', { name, exact: typeof name === 'string' }).click()
  const modal = page.getByRole('dialog')
  const entry = modal.getByLabel('What went wrong?')
  const close = async () => {
    await page.keyboard.press('Escape')
    await modal.waitFor({ state: 'detached' })
  }
  const testPick = modal.locator('select[data-initial]')
  const newPlan = async (body) => {
    await page.keyboard.press('n')
    await entry.fill(body)
    await click('Analyze report')
    await modal.locator('.proposal').waitFor()
  }
  const run = async () => {
    await click(/^Run checks/)
    await modal.waitFor({ state: 'detached' })
    await page.locator('.finding').waitFor()
  }
  const settings = async () => page.locator('.engine-btn').click()
  const toggle = () => page.getByRole('switch', { name: 'Save history' }).click()
  const saved = 'stillbroken.v1.history'
  const rows = (p) => p.evaluate((k) => JSON.parse(localStorage.getItem(k) ?? '[]'), saved)
  try {
    await page.goto(url)
    await page.locator('.finding').waitFor()
    await newPlan('Click 8.12.1. My option fails.')
    await testPick.selectOption('click-typed-flag')
    await modal.getByText(/outside this run/).waitFor()
    await run()
    assert.match(await page.locator('.finding').innerText(), /Reported release not tested/)
    assert.doesNotMatch(await page.title(), /8\.12\.1|option fails/)
    await newPlan(
      'jsonpath-ng 1.8.0 on Python 3.10.9. Updating a field on a list crashes. parse("c").update(["c"], 2)',
    )
    await modal.locator('.mini-preview').waitFor()
    assert.match(await modal.innerText(), /Advice uses Python 3\.10/)
    await click(/Environment/)
    assert.equal(await modal.getByLabel('Python target').inputValue(), '3.10')
    await click('1.7.0', modal)
    await testPick.selectOption('jsonpath-negative-index')
    assert.equal(await modal.locator('.version-choice[aria-pressed=true]').count(), 4)
    await testPick.selectOption('jsonpath-nonmapping')
    await click(/Environment/)
    assert.equal(await modal.getByLabel('Python target').inputValue(), '3.10')
    assert.equal(await modal.getByLabel('Reported release').inputValue(), '1.8.0')
    await run()
    assert.match(await page.locator('.finding').innerText(), /No eligible upgrade/)
    await click('Edit plan')
    await testPick.selectOption('click-typed-flag')
    assert.match(await modal.innerText(), /cleared the previous reported release/)
    await close()
    assert.deepEqual(await rows(page), [])
    console.log('✓ Target hints, manual overrides, untested versions and private tab titles')

    await settings()
    await toggle()
    await close()
    const second = await context.newPage()
    second.setDefaultTimeout(6500)
    await second.goto(page.url())
    await second.locator('.finding').waitFor()
    // A slow reviewer returns after a maintainer has edited a reply and voted.
    let finish
    const pause = new Promise((resolve) => {
      finish = resolve
    })
    await page.route('**/api/review', async (route) => {
      await pause
      await route.fulfill({
        json: { verdict: 'covered', engine: 'test', summary: 'Match', missing: [], duration_ms: 17 },
      })
    })
    await click('Report & plan')
    const pending = page.waitForRequest('**/api/review')
    await click('Cross-check')
    await pending
    await click('Results')
    await click('Edit draft')
    await page.locator('.reply-editor').fill('Newer personal draft')
    await click('Done editing')
    await click('Useful')
    finish()
    await page.waitForFunction(
      (k) => JSON.parse(localStorage.getItem(k))[0].review?.verdict === 'covered',
      saved,
    )
    const latest = (await rows(page))[0]
    assert.equal(latest.reply, 'Newer personal draft')
    assert.equal(latest.feedback, 'accepted')
    await second.getByText('Newer personal draft').waitFor()
    await page.locator('.main-nav button').first().click()
    await page.locator('.history-row .icon-btn').first().click()
    await click('Delete run', modal)
    await second.getByText('Investigation unavailable').waitFor()
    assert.equal((await rows(second)).length, 1)
    await second.locator('.main-nav button').first().click()
    await second.locator('.history-row button').first().click()
    await second.locator('.finding').waitFor()
    await settings()
    await toggle()
    await click('Remove saved copy')
    await close()
    await click('Useful', second)
    await second.getByText('Rating recorded').waitFor()
    assert.deepEqual(await rows(second), [])
    await second.reload()
    await second.getByText('Investigation unavailable').waitFor()
    await second.close()
    console.log('✓ Late cross-check completion, multi-tab opt-out and deletion')

    // An unresolved cross-check must survive a return to the editor. Editing a
    // different operation should not show this review, either.
    await page.unroute('**/api/review')
    await page.route('**/api/review', (route) =>
      route.fulfill({
        json: {
          verdict: 'gap',
          engine: 'test',
          summary: 'Different observation',
          missing: [],
          duration_ms: 7,
        },
      }),
    )
    await newPlan(
      'Click 8.2.0. Passing --verbose returns False with is_flag=True, default=False and type=click.BOOL.',
    )
    await modal.locator('.mini-preview').waitFor()
    assert.equal(await testPick.inputValue(), 'click-typed-flag')
    assert.equal(await modal.locator('.fit-box').count(), 0)
    await click('Cross-check', modal)
    await modal.getByText('Different observation').waitFor()
    await run()
    assert.equal(await page.locator('.finding h2').innerText(), 'Scope needs review')
    await click('Edit plan')
    await modal.getByText('Different observation').waitFor()
    await testPick.selectOption('click-optional-value')
    await modal.getByText('Plan cross-check').waitFor()
    await testPick.selectOption('click-typed-flag')
    await modal.getByText('Different observation').waitFor()
    await click(/Environment/, modal)
    await modal.getByLabel('Python target').selectOption('3.11')
    await run()
    assert.equal(await page.locator('.finding h2').innerText(), 'Scope needs review')
    assert.doesNotMatch(await page.locator('.reply-text').innerText(), /8\.2\.1/)
    await page.locator('.main-nav button').first().click()
    await page.locator('.history-list').waitFor()
    console.log('✓ Previous cross-check followed the reviewed inputs through a release edit')

    // Do not send data to a real model. Simulate only the consent boundary.
    await page.route('**/api/bootstrap', async (route) => {
      const response = await route.fetch()
      const data = await response.json()
      data.planner.modes.find((m) => m.id === 'llm').available = true
      await route.fulfill({ response, json: data })
    })
    const requests = []
    await page.route('**/api/plan', async (route) => {
      const request = route.request().postDataJSON()
      requests.push(request)
      const response = await route.fetch({ postData: { ...request, mode: 'local', provider_consent: false } })
      await route.fulfill({ response })
    })
    await page.reload()
    await page.locator('.history-list').waitFor()
    await page.keyboard.press('n')
    await entry.fill('Click 8.12.1. My option fails.')
    await modal.getByRole('combobox', { name: /Planner/ }).selectOption('llm')
    const consent = modal.getByRole('checkbox')
    assert.equal(await consent.isChecked(), false)
    await consent.check()
    await click('Analyze report', modal)
    await click('Report', modal)
    assert.equal(await consent.isChecked(), false)
    assert.equal(await modal.getByRole('button', { name: 'Analyze report' }).isDisabled(), true)
    assert.equal(requests.length, 1)
    assert.equal(requests[0].provider_consent, true)
    await close()
    assert.deepEqual(errors, [])
    console.log('✓ Optional provider requires fresh consent per request')
  } catch (error) {
    console.error((await page.locator('body').innerText()).slice(-1200))
    throw error
  } finally {
    await context.close()
  }
})
