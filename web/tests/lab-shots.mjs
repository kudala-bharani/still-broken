// Capture the live repository flow, without modifying the page or contacting a hosted model.
import assert from 'node:assert/strict'
import { join } from 'node:path'
import { withBrowser } from './browser.mjs'
await withBrowser(
  async ({ browser, url, root }) => {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 952 },
      deviceScaleFactor: 2,
      reducedMotion: 'reduce',
    })
    const page = await context.newPage()
    page.setDefaultTimeout(12000)
    const click = async (name) => page.getByRole('button', { name, exact: true }).first().click()
    const frame = async (name) => {
      await page.evaluate(() => document.fonts.ready)
      await page.mouse.move(1234, 28)
      await page.waitForTimeout(350)
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      await page.screenshot({ path: join(root, 'docs/images/' + name + '.png'), animations: 'disabled' })
    }
    const failures = []
    page.on('pageerror', (e) => failures.push(e.message))
    page.on('request', (r) => {
      if (!r.url().startsWith(url)) failures.push('Unexpected request')
    })
    await page.goto(url)
    await page.locator('.repo-source-code').waitFor()
    assert.equal(await page.getByLabel('Repository planner').inputValue(), 'model')
    await frame('repo-report')
    await click('Analyze report')
    await page.locator('.repo-ready').waitFor({ timeout: 110000 })
    await frame('repo-review')
    await click('Run on both')
    await page.locator('.repo-artifact').waitFor({ timeout: 40000 })
    assert.deepEqual(await page.locator('.repo-observation pre').allTextContents(), ['0', '225'])
    await page.locator('.repo-file').filter({ hasText: 'elapsed_minutes' }).first().click()
    await page.locator('.repo-source .added').first().waitFor()
    await frame('repository')
    await click('Benchmarks')
    await page.locator('.trial-view').waitFor()
    await frame('repository-evaluation')
    if (process.env.STILLBROKEN_REPLAY_ISSUE === '1') {
      await page.goto(url)
      await click('GitHub cases')
      await click('Inspect G02')
      await click('Try a simplified report')
      await page.getByRole('combobox', { name: 'Repository planner' }).selectOption('model')
      await page.getByRole('checkbox', { name: 'Find expected-result evidence' }).check()
      await click('Analyze report')
      await page.locator('.repo-suggestion blockquote').waitFor({ timeout: 110000 })
      assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'observe')
      await frame('editor-suggestion')
      await page.getByLabel('Expected behavior').selectOption('value')
      await page.getByLabel('Python value').fill("'sıfır'")
      await page.locator('.repo-review-actions button.primary:enabled').click()
      await page.getByText(/new check produced the same receipt/).waitFor({ timeout: 45000 })
      await page.locator('.repo-text-difference summary').click()
      await frame('editor-replayed')
    }
    if (process.env.STILLBROKEN_REPORTS === '1') {
      await page.goto(url)
      await click('GitHub cases')
      await click('Start from report')
      await click('Start G02')
      await page.getByRole('heading', { name: 'GitHub report G02' }).waitFor()
      assert.equal(await page.getByRole('button', { name: 'Re-run receipt' }).count(), 0)
      await click('Analyze report')
      const quote = page.getByRole('region', { name: 'Expected result source' }).locator('blockquote')
      await quote.waitFor({ timeout: 110000 })
      assert.equal(await quote.innerText(), '0 -> sıfır')
      assert.equal(await page.getByLabel('Python value').inputValue(), "'sıfır'")
      const approved = page.locator('.repo-review-actions button.primary:enabled')
      await approved.waitFor()
      await frame('report-citation')
      await approved.click()
      await page.getByText(/matches the earlier v9 file byte for byte/).waitFor({ timeout: 45000 })
      assert.deepEqual(await page.locator('.repo-observation pre').allTextContents(), ["''", "'sıfır'"])
      await frame('report-result')
    }
    assert.deepEqual(failures, [])
    await context.close()
  },
  { workbench: 'mlx' },
)
