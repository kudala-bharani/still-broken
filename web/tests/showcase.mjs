// Serve the showcase/export.py output on localhost first (docs/reproducing.md).
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

const url = process.argv[2] || 'http://127.0.0.1:8090/'
await withBrowser(
  async ({ browser }) => {
    const context = await browser.newContext({ reducedMotion: 'reduce', acceptDownloads: true })
    const page = await context.newPage()
    const errors = []
    const get = (id) => page.locator('#' + id)
    const scan = async () => {
      const { violations } = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
        .analyze()
      for (const { id, nodes } of violations) errors.push([id, nodes.slice(0, 3).map((n) => n.target)])
    }
    page.setDefaultTimeout(12000)
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('response', (r) => {
      if (r.status() >= 400) errors.push(r.url())
    })
    const requests = []
    page.on('request', (r) => {
      requests.push(r.url())
      if (!r.url().startsWith(url) && !r.url().startsWith('blob:')) errors.push(r.url())
    })
    const data = await page.request.get(new URL('cases.json', url).href)
    const cases = await data.json()
    await page.goto(url)
    await get('outcomes').waitFor()
    await page.evaluate(() => document.fonts.ready)
    await scan()
    for (const item of cases) {
      for (const width of [1440, 1024, 841, 820, 620, 390, 320]) {
        await page.setViewportSize({ width, height: 840 })
        if (await get('case').isVisible()) await get('case').selectOption(item.id)
        else await page.locator('[data-example="' + item.id + '"]').click()
        await page.waitForFunction((call) => document.getElementById('call').textContent === call, item.call)
        await get('outcomes').waitFor()
        const overflow = await page.evaluate(() =>
          [...document.querySelectorAll('body,header,.work,.issue,.row,.editor,.toolbar')]
            .filter((node) => node.scrollWidth > node.clientWidth + 1)
            .map((node) => node.className),
        )
        assert.deepEqual(overflow, [], item.id + ' overflow at ' + width)
      }
      assert.equal(await get('hashStatus').textContent(), 'Test & receipt verified')
      assert.equal(await get('issueUrl').getAttribute('href'), item.issueUrl)
      assert.equal(await get('beforeValue').textContent(), item.before)
      assert.equal(await get('afterValue').textContent(), item.expected)
      for (const kind of ['test', 'receipt']) {
        await get(kind + 'Tab').click()
        const download = page.waitForEvent('download')
        await get('save').click()
        const saved = await download
        const text = await readFile(await saved.path(), 'utf8')
        if (kind === 'receipt') assert.deepEqual(JSON.parse(text), item.receipt)
        else {
          assert.equal(saved.suggestedFilename(), item.test.filename)
          assert.equal(text, item.test.source)
        }
      }
    }
    await scan()
    await get('replayBtn').click()
    await page.locator('[data-step=input]').waitFor()
    assert.equal(await get('beforeValue').isVisible(), false)
    await get('replayBtn').click()
    assert.equal(await get('afterValue').isVisible(), true)
    await get('replayBtn').click()
    await get('case').selectOption('O16')
    await page.waitForURL(url + '#case-O16')
    await get('outcomes').waitFor()
    assert.equal(await get('work').getAttribute('data-step'), null)
    await get('searchLink').click()
    await page.locator('#results li').first().waitFor()
    await scan()
    const requestCount = requests.length
    for (const pkg of ['click', 'jsonpath-ng', 'pydash']) {
      await get('package').selectOption(pkg)
      await get('example').click()
      for (const method of ['hybrid', 'keyword', 'dense']) {
        await page.locator('[data-method=' + method + ']').click()
        assert.ok(await page.locator('#results li').count())
      }
    }
    await get('query').fill('Rounding negative amounts to two decimal places')
    await page.getByRole('button', { name: 'Search tests' }).click()
    await page.locator('#results li').first().waitFor()
    assert.equal(requests.length, requestCount, 'Searching must stay local')
    await page.setViewportSize({ width: 1280, height: 800 })
    await scan()
    await get('watch').click()
    await page.waitForFunction(() => document.querySelector('video').currentTime > 0)
    await page.keyboard.press('Escape')
    await get('movie').waitFor({ state: 'hidden' })
    await get('replayLink').click()
    await get('outcomes').waitFor()
    await get('replayBtn').click()
    await page.locator('[data-step=before]').waitFor()
    assert.equal(await get('beforeValue').isVisible(), true)
    assert.equal(await get('afterValue').isVisible(), false)
    await page.locator('[data-step=after]').waitFor()
    assert.equal(await get('afterValue').isVisible(), true)
    await page.locator('#work:not([data-step])').waitFor()
    await context.close()
    assert.deepEqual(errors, [])
    console.log('Verified the public replays, file exports, local search, walkthrough and accessibility.')
  },
  { standalone: true },
)
