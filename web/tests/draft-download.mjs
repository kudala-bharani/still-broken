import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { withBrowser } from './browser.mjs'

export async function checkDraftDownload() {
  const project = await mkdtemp(join(tmpdir(), 'still-broken-draft-'))
  try {
    const source = 'def echo(value):\n    return value\n'
    await writeFile(join(project, 'blocked.py'), 'import missing_fixture_dependency\n\n' + source)
    await writeFile(join(project, 'ready.py'), source)
    await withBrowser(
      async ({ browser, url }) => {
        const page = await browser.newPage({ viewport: { width: 320, height: 740 } })
        const errors = []
        let checks = 0
        page.setDefaultTimeout(10000)
        page.on('pageerror', (error) => errors.push(error.message))
        const api = url + 'api/repository'
        await page.route('**/*', (route) => {
          const request = route.request()
          if (!request.url().startsWith(url)) {
            errors.push('Unexpected network request')
            return route.abort()
          }
          if (request.url() === api && request.postDataJSON().op === 'check') checks++
          return route.continue()
        })
        const button = (name) => page.getByRole('button', { name, exact: true })
        const download = async (name) => {
          const pending = page.waitForEvent('download')
          await button(name).click()
          const file = await pending
          return { name: file.suggestedFilename(), bytes: await readFile(await file.path()) }
        }
        const run = async () => {
          await page.locator('.repo-review-actions button.primary:enabled').click()
          await button('Save receipt').waitFor({ timeout: 45000 })
        }
        const save = 'Save unverified draft'
        const kind = page.getByLabel('Expected behavior')
        const bootstrap = page.waitForResponse(url + 'api/bootstrap')
        await page.goto(url)
        const { available } = (await (await bootstrap).json()).repository.runner
        await page.getByLabel('Description').fill("blocked.echo('café')")
        await button('Analyze report').click()
        await page.locator('.repo-ready').waitFor()
        assert.equal(await kind.inputValue(), 'observe')
        assert.equal(await button('Preview test').count(), 0)
        if (available) {
          await run()
          await page.getByText('Inspect the package setup').waitFor()
          assert.equal(await button('Use as expectation').count(), 0)
          assert.equal(await button(save).count(), 0)
          assert.equal(await button('Download test').count(), 0)
          await button('Set expectation').click()
          assert.equal(await kind.inputValue(), 'observe')
        }

        // Compare the download against the generated source, including Unicode
        // and the trailing newline. Saving a draft never approves execution.
        const savePreview = async (type, literal) => {
          await kind.selectOption(type)
          assert.equal(await button('Preview test').count(), 0)
          const prepared = page.waitForResponse(
            (r) => r.url() === api && r.request().postDataJSON().kind === type,
          )
          await page.getByLabel(type === 'value' ? 'Python value' : 'Exception class').fill(literal)
          const { test } = await (await prepared).json()
          assert.match(test.filename, /^test_regression_[a-f0-9]+\.py$/)
          if (!available) {
            await page.getByText(/Open Preview test to save an unverified draft/).waitFor()
            assert.ok(await button('Run check').isDisabled())
          }
          await button('Preview test').click()
          const preview = await download(save)
          assert.equal(preview.name, 'unverified-' + test.filename + '.txt')
          assert.equal(await page.locator('dialog .repo-draft-save code').textContent(), test.filename)
          assert.equal(await button('Copy test command').count(), 0)
          assert.deepEqual(preview.bytes, Buffer.from(test.source))
          assert.ok(
            await page.locator('dialog .dialog-body').evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
          )
          await page.keyboard.press('Escape')
          await page.getByRole('dialog').waitFor({ state: 'detached' })
          return preview
        }
        const preview = await savePreview('value', "'café'")
        assert.equal(checks, available ? 1 : 0)

        if (available) {
          await run()
          assert.equal(await button('Set expectation').count(), 0)
          assert.equal(await button('Download test').count(), 0)
          assert.match(await page.locator('.repo-artifact').innerText(), /did not run this test/)
          assert.match(await page.locator('.repo-origin').innerText(), /Entered manually/)
          const receipt = await download('Save receipt')
          const record = JSON.parse(receipt.bytes)
          assert.equal(record.verdict, 'inconclusive')
          assert.equal(record.test_sha256, null)
          assert.equal(record.snapshots[0].test, null)
          assert.deepEqual(await download(save), preview)
          assert.deepEqual(await download('Save receipt'), receipt)
          assert.equal(checks, 2)
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))

          await button('Edit check').click()
          await page.getByLabel('Python call').fill("ready.echo('café')")
          await run()
          assert.equal(await button(save).count(), 0)
          const verified = await download('Download test')
          assert.match(verified.name, /^test_regression_[a-f0-9]{12}\.py$/)
          const command = await page.locator('.repo-test-command code').textContent()
          assert.equal(command, 'python -m unittest -v ' + verified.name)
          assert.equal(await button('Copy test command').count(), 1)
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
          // Use only this test's own tiny echo fixture, outside the app's snapshot.
          await writeFile(join(project, verified.name), verified.bytes, { flag: 'wx' })
          const args = command.split(' ').slice(1)
          const runner = process.env.PYTHON || 'python3'
          execFileSync(runner, ['-EsBS', ...args], { cwd: project, stdio: 'pipe' })
          await rm(join(project, verified.name))
          assert.throws(() => execFileSync(runner, ['-EsBS', ...args], { cwd: project, stdio: 'pipe' }))
          await button('Edit check').click()
        }
        const exception = await savePreview('exception', 'ValueError')
        assert.notEqual(exception.name, preview.name)
        assert.match(exception.bytes.toString(), /assertRaises/)
        assert.equal(checks, available ? 3 : 0)
        assert.deepEqual(errors, [])
        await page.close()
      },
      { project, workbench: 'literal' },
    )
  } finally {
    await rm(project, { recursive: true, force: true })
  }
}
