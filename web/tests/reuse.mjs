import assert from 'node:assert/strict'
import { mkdtemp, writeFile, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser, fixture } from './browser.mjs'

// A real checkout, two separate server processes. Only the missing package
// changes. No GitHub, network dependency, fake execution or imported verdict.
export async function checkReceiptHandoff() {
  const dir = await mkdtemp(join(tmpdir(), 'still-broken-reuse-'))
  try {
    await writeFile(
      join(dir, 'rates.py'),
      'from helper import factor\ndef price(n):\n    return factor * n\n',
    )
    await withBrowser(
      async ({ browser, url }) => {
        const origins = new Set([url])
        const attempts = []
        const errors = []
        const context = await browser.newContext({
          viewport: { width: 390, height: 844 },
          reducedMotion: 'reduce',
        })
        const page = await context.newPage()
        page.on('pageerror', (e) => errors.push(e.message))
        await page.route('**/*', (route) => {
          const req = route.request()
          if (![...origins].some((s) => req.url().startsWith(s))) {
            errors.push('Off-device request')
            return route.abort()
          }
          if (req.method() === 'POST' && req.url().endsWith('/api/repository'))
            attempts.push(req.postDataJSON())
          return route.continue()
        })
        page.setDefaultTimeout(12000)
        const button = (name) => page.getByRole('button', { name, exact: true })
        const run = page.locator('.repo-review-actions button.primary:enabled')
        const executed = () => attempts.filter((x) => x.op === 'check')
        const save = async () => {
          const promise = page.waitForEvent('download')
          await button('Save receipt').click()
          return readFile(await (await promise).path())
        }
        const load = async (buffer) =>
          page
            .getByLabel('Receipt file')
            .setInputFiles({ buffer, mimeType: 'application/json', name: 'previous.json' })
        await page.goto(url)
        await button('Enter a call').click()
        await page.getByLabel('Python call').fill('rates.price(7)')
        await page.getByLabel('Expected behavior').selectOption('value')
        await page.getByLabel('Python value').fill('21')
        await run.waitFor()
        const warning = page.locator('.repo-readiness')
        await warning.getByText('Check package setup before running').click()
        assert.match(await warning.innerText(), /rates.py:1 imports helper/)
        assert.equal(executed().length, 0)
        await button('Review project setup').click()
        await page.getByRole('dialog', { name: 'Open a Python project' }).waitFor()
        await page.keyboard.press('Escape')
        assert.equal(executed().length, 0)
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
        if (process.env.SKIP_AXE !== '1') {
          const scan = await new AxeBuilder({ page })
            .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
            .analyze()
          assert.deepEqual(
            scan.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
            [],
          )
        }
        await run.click()
        await page.getByText('The evidence is incomplete', { exact: true }).waitFor({ timeout: 45000 })
        const file = await save()
        const blocked = JSON.parse(file)
        assert.equal(blocked.verdict, 'inconclusive')
        assert.equal(blocked.test_sha256, null)
        assert.equal(executed().length, 1)
        await writeFile(join(dir, 'helper.py'), 'factor = 3\n')
        const repaired = await fixture(dir, 'literal')
        try {
          origins.add(repaired.url)
          await page.goto(repaired.url)
          await load(file)
          const reuse = button('Reuse as new draft')
          await reuse.waitFor()
          assert.equal(attempts.at(-1).op, 'prepare')
          assert.equal(attempts.at(-1).receipt, file.toString())
          assert.equal(await button('Re-run receipt').count(), 0)
          assert.equal(executed().length, 1)
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
          if (process.env.SKIP_AXE !== '1') {
            const results = await new AxeBuilder({ page })
              .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
              .analyze()
            assert.deepEqual(
              results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
              [],
            )
          }
          const checked = page.waitForResponse(
            (res) =>
              res.url().endsWith('/api/repository') &&
              res.request().method() === 'POST' &&
              res.request().postDataJSON().op === 'setup',
          )
          await reuse.click()
          await page.getByText(/New draft from a receipt/).waitFor()
          assert.deepEqual(await (await checked).json(), { items: [] })
          assert.equal(await warning.count(), 0)
          await run.waitFor()
          assert.equal(attempts.filter((o) => o.op === 'reuse').length, 1)
          const preview = attempts.filter((o) => o.op === 'prepare').at(-1)
          assert.deepEqual(preview, { op: 'prepare', call: 'rates.price(7)', kind: 'value', literal: '21' })
          assert.equal(executed().length, 1)
          assert.doesNotMatch(await run.innerText(), /re-run|receipt/i)
          assert.equal(await page.getByText(/Snapshot hashes match/).count(), 0)
          await run.click()
          await button('Save receipt').waitFor({ timeout: 45000 })
          await page
            .getByRole('region', { name: 'Expectation source' })
            .getByText(/Copied from a receipt as a new draft/)
            .waitFor()
          assert.equal(executed().length, 2)
          assert.notEqual(executed()[0].ticket, executed()[1].ticket)
          const newFile = await save()
          const fresh = JSON.parse(newFile)
          assert.equal(fresh.verdict, 'matched')
          assert.deepEqual(fresh.spec, blocked.spec)
          assert.deepEqual(fresh.expected, blocked.expected)
          assert.notEqual(fresh.sha256, blocked.sha256)
          assert.equal(fresh.snapshots[0].test, 'pass')
          await button('New report').click()
          await load(newFile)
          await button('Re-run receipt').waitFor()
          assert.equal(await reuse.count(), 0)
          await button('New report').click()
          await load(Buffer.from(JSON.stringify({ ...blocked, expected: null })))
          await reuse.click()
          await page.getByText(/Could not copy this check/).waitFor()
          assert.equal(await run.count(), 0)
          assert.equal(executed().length, 2)
          assert.deepEqual(errors, [])
          await context.close()
        } finally {
          await repaired.close()
        }
      },
      { project: dir, workbench: 'literal' },
    )
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
}
