import assert from 'node:assert/strict'
import { mkdtemp, writeFile, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { withBrowser } from './browser.mjs'

// Check the entire round trip, including the worker, wire format, form,
// approval, Python assertion and downloaded receipt on a private checkout.
export async function checkTypedReturns() {
  const project = await mkdtemp(join(tmpdir(), 'still-broken-values-'))
  try {
    await writeFile(
      join(project, 'outputs.py'),
      String.raw`def tagged():
    return {(True, None, b'\x01'): {'$kind': 'tuple', 'items': []}, 2: (-0.0, b''), '2': 'é'}

def large():
    return b'\x00' * 12000
`,
    )
    await withBrowser(
      async ({ browser, url }) => {
        const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
        const errors = []
        const requests = []
        page.on('pageerror', (e) => errors.push(e.message))
        await page.route('**/*', (route) => {
          const request = route.request()
          if (!request.url().startsWith(url)) {
            errors.push('Unexpected network request')
            return route.abort()
          }
          if (request.method() === 'POST' && request.url().endsWith('/api/repository'))
            requests.push(request.postDataJSON())
          return route.continue()
        })
        page.setDefaultTimeout(10000)
        const button = (name) => page.getByRole('button', { name, exact: true })
        const run = page.locator('.repo-review-actions button.primary:enabled')
        const count = () => requests.filter((row) => row.op === 'check').length
        await page.goto(url)
        for (const [name, expected] of [
          ['tagged', [String.raw`b'\x01'`, "'$kind'", 'True', 'None', '-0.0', "'2'", '2:', 'é']],
          ['large', [String.raw`\x00`.repeat(12000)]],
        ]) {
          const before = count()
          await button('Enter a call').click()
          await page.getByLabel('Python call').fill('outputs.' + name + '()')
          await run.click()
          await button('Use as expectation').click({ timeout: 45000 })
          await run.waitFor()
          const value = await page.getByLabel('Python value').inputValue()
          for (const part of expected) assert.ok(value.includes(part), name + ' lost typed data')
          assert.equal(count(), before + 1, 'Copying a result must require a second approval')
          await run.click()
          await button('Save receipt').waitFor({ timeout: 45000 })
          assert.match(
            await page.getByRole('region', { name: 'Expectation source' }).innerText(),
            /measured base result/,
          )
          assert.equal(count(), before + 2)
          const file = page.waitForEvent('download')
          await button('Save receipt').click()
          const receipt = JSON.parse(await readFile(await (await file).path(), 'utf8'))
          assert.deepEqual(
            receipt.snapshots.map((s) => s.test),
            ['pass'],
          )
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
          await button('New report').click()
        }
        assert.deepEqual(errors, [])
        await page.close()
      },
      { project, workbench: 'literal' },
    )
  } finally {
    await rm(project, { recursive: true, force: true })
  }
}
