// Exercise the real local HTTP boundary, parser, isolated workers, approval and export.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'
import { checkTypedReturns } from './typed-return.mjs'
import { checkReceiptHandoff } from './reuse.mjs'
import { checkDraftDownload } from './draft-download.mjs'

const useModel = process.env.STILLBROKEN_MLX === '1'
const accessibility = process.env.SKIP_AXE !== '1'
let runnerAvailable = false
const checks = [],
  findings = []
await withBrowser(
  async ({ browser, url }) => {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 945 },
      acceptDownloads: true,
      reducedMotion: 'reduce',
    })
    const page = await context.newPage()
    page.setDefaultTimeout(9000)
    const errors = [],
      operations = []
    await page.addInitScript(() =>
      Object.defineProperty(navigator, 'clipboard', {
        value: {
          writeText: async (text) => {
            window.__copied = text
          },
        },
      }),
    )
    await context.route('**/*', (route) => {
      if (!route.request().url().startsWith(url) && /^https?:/.test(route.request().url())) {
        errors.push('Unexpected request to a different origin')
        return route.abort()
      }
      return route.continue()
    })
    page.on('request', (r) => {
      if (r.url() === url + 'api/repository') operations.push(r.postDataJSON())
    })
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('response', (r) => {
      if (r.status() >= 500) errors.push(r.url() + ' ' + r.status())
    })
    const q = (s) => page.locator(s)
    const button = (name, scope = page) =>
      scope.getByRole('button', { name, exact: typeof name === 'string' })
    const click = (name, scope) => button(name, scope).first().click()
    const dlg = page.getByRole('dialog')
    const done = async () => {
      await page.keyboard.press('Escape')
      await dlg.waitFor({ state: 'detached' })
    }
    // Pause one request at the browser boundary and let all other operations use the local service.
    const whilePending = async (op, start, verify) => {
      const gate = Promise.withResolvers()
      const matches = (req) => req.url() === url + 'api/repository' && req.postDataJSON().op === op
      const pause = async (route) => {
        if (matches(route.request())) await gate.promise
        return route.continue()
      }
      await page.route('**/api/repository', pause)
      try {
        const [request] = await Promise.all([page.waitForRequest(matches), start()])
        await verify()
        return request
      } finally {
        gate.resolve()
        // Finish the paused route before Playwright removes its handler.
        await page.unrouteAll({ behavior: 'wait' })
      }
    }
    const checkActivityLock = async () => {
      await click('Activity')
      await button('Open', dlg).first().waitFor()
      assert.ok(await button('Clear finished jobs', dlg).isDisabled())
      for (const open of await button('Open', dlg).all()) assert.ok(await open.isDisabled())
      await done()
    }
    const screen = async (label) => {
      checks.push(label)
      await page.evaluate(() => document.fonts.ready)
      assert.ok(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        label + ' has horizontal overflow',
      )
      assert.ok(
        await page.evaluate(() =>
          Array.from(document.querySelectorAll('dialog[open] .dialog-body')).every(
            (node) => node.scrollWidth <= node.clientWidth + 1,
          ),
        ),
        label + ' has dialog overflow',
      )
      if (!accessibility) return
      const result = await new AxeBuilder({ page }).analyze()
      for (const violation of result.violations)
        findings.push([
          label,
          violation.id,
          violation.nodes.slice(0, 3).map((n) => [n.target, n.failureSummary]),
        ])
    }
    const download = async (name) => {
      const pending = page.waitForEvent('download')
      await click(name)
      const file = await pending
      return { name: file.suggestedFilename(), buffer: await readFile(await file.path()) }
    }
    const copySummary = async () => {
      await click('Copy summary')
      await button('Copied', q('.repo-proof-actions')).waitFor()
      return page.evaluate(() => window.__copied)
    }
    const sample = q('.repo-samples select')
    const run = q('.repo-review-actions button.primary')
    const ready = async () => {
      try {
        await q('.repo-review-actions button.primary:enabled').waitFor()
      } catch (err) {
        // This suite only enters synthetic time and arithmetic examples.
        const state = await q('.repo-review').evaluateAll((panels) =>
          panels.map((p) => ({
            inputs: Array.from(p.querySelectorAll('textarea, select, input'), (el) => el.value),
            hint: p.innerText.slice(-500),
          })),
        )
        throw new Error('Review did not become runnable ' + JSON.stringify({ state, errors }), { cause: err })
      }
    }
    const result = async (text) => {
      await q('.repo-proof h2').filter({ hasText: text }).waitFor({ timeout: 45000 })
      assert.equal(await q('.repo-observation').count(), 2)
    }
    await page.goto(url)
    await q('.repo-source-code').waitFor()
    await screen('report and ranked source')
    await click('Open project')
    await dlg.getByLabel('Compare').selectOption('pair')
    await dlg.getByLabel('Project directory').fill("/tmp/I'm here")
    await click('Copy command', dlg)
    assert.ok((await page.evaluate(() => window.__copied)).includes("'\\''"))
    await screen('project')
    await dlg.getByText('Does the project need other packages?').click()
    const wheels = dlg.getByLabel('Wheel paths, one per line')
    const modulesOnly = dlg.getByLabel('Allow wheels with supported launchers or credits')
    assert.equal(await modulesOnly.isDisabled(), true)
    await wheels.fill("/tmp/an owner's/lib-2-py3-none-any.whl\n\n/tmp/b-4-py3-none-any.whl")
    await modulesOnly.check()
    await dlg.getByText('Missing a generated version file?').click()
    await dlg.getByLabel('Include the exploratory flag in the command').check()
    await dlg.getByText('Missing the installed package version?').click()
    const distribution = dlg.getByLabel('Package name for temporary metadata')
    await distribution.fill('pkg; echo INVALID')
    await dlg
      .getByRole('alert')
      .filter({ hasText: /single Python package/ })
      .waitFor()
    assert.equal(await dlg.getByRole('button', { name: 'Copy command' }).count(), 0)
    await distribution.fill('my_package')
    await click('Copy command', dlg)
    const launch = await page.evaluate(() => window.__copied)
    assert.equal(launch.match(/--dependency-wheel /g)?.length, 2)
    assert.equal(launch.match(/--wheel-modules-only/g)?.length, 1)
    assert.ok(launch.includes("owner'\\''s/lib-2-py3-none-any.whl'"))
    assert.ok(launch.includes(' --version-files '))
    assert.ok(launch.includes(" --distribution-metadata 'my_package' "))
    await screen('checkout dependencies')
    await dlg.getByText('Did the index skip a large dictionary?').click()
    const dictionary = dlg.getByLabel('Dictionary files, one per line')
    const generated = dlg.getByLabel('Rebuild the dictionaries in smaller modules')
    assert.ok(await generated.isDisabled())
    await dictionary.fill('pkg/table.py')
    await dlg
      .getByRole('alert')
      .filter({ hasText: /on their own/ })
      .waitFor()
    assert.equal(await button('Copy command', dlg).count(), 0)
    await wheels.fill('')
    await distribution.fill('')
    await dlg.getByLabel('Include the exploratory flag in the command').uncheck()
    await dlg.getByLabel('Compare').selectOption('diff')
    await dlg
      .getByRole('alert')
      .filter({ hasText: /two local checkouts/ })
      .waitFor()
    await dlg.getByLabel('Compare').selectOption('pair')
    for (const invalid of [
      '../table.py',
      '/tmp/data.py',
      'pkg/rev.py\npkg/REV.py',
      'x.py\ny.py\nz.py\nw.py',
    ]) {
      await dictionary.fill(invalid)
      await dlg.getByRole('alert').waitFor()
      assert.equal(await button('Copy command', dlg).count(), 0)
    }
    await dictionary.fill('pypinyin/pinyin_dict.py\n\npypinyin/phrases_dict.py')
    await click('Copy command', dlg)
    const rawTables = await page.evaluate(() => window.__copied)
    assert.ok(
      rawTables.endsWith(
        " --literal-table 'pypinyin/pinyin_dict.py' --literal-table 'pypinyin/phrases_dict.py'",
      ),
    )
    await generated.check()
    await click('Copy command', dlg)
    assert.equal(await page.evaluate(() => window.__copied), rawTables + ' --render-tables')
    await screen('dictionary setup')
    await dictionary.fill('')
    await click('Copy command', dlg)
    assert.doesNotMatch(await page.evaluate(() => window.__copied), /--(literal-table|render-tables)/)
    await done()
    await click('Import issue')
    await dlg.getByText(/Imports the issue text only.*sample project/).waitFor()
    await screen('manual import')
    await done()
    await click('Search project')
    await page.getByLabel('Search definitions and tests').fill('elapsed_minutes')
    await q('.repo-file[aria-pressed=true]').filter({ hasText: 'elapsed_minutes' }).waitFor()
    await click(/^Tests /, q('.repo-source'))
    await q('.repo-file[aria-pressed=true]')
      .filter({ hasText: /test_|minutes/ })
      .waitFor()
    await click('Expand source')
    await screen('expanded source')
    await done()
    // A failed lookup must not keep the previous query's matches or code on screen.
    const search = page.getByLabel('Search definitions and tests')
    const unavailable = (route) =>
      route.request().postDataJSON().op === 'search'
        ? route.fulfill({ status: 429, json: { error: 'Index temporarily busy.' } })
        : route.continue()
    await page.route('**/api/repository', unavailable)
    try {
      await search.fill('format_duration')
      await q('.repo-source [role=alert]').filter({ hasText: 'Index temporarily busy.' }).waitFor()
      assert.equal(await q('.repo-file, .repo-source-code').count(), 0)
    } finally {
      await page.unroute('**/api/repository', unavailable)
    }
    await search.fill('elapsed_minutes')
    await q('.repo-source-code').waitFor()
    assert.equal(await q('.repo-source [role=alert]').count(), 0)
    await click('Search project')
    // Selecting an alternative retains its own evidence and typed expectation.
    await sample.focus()
    await sample.selectOption('-1')
    // Include the frame where the workbench normally moves focus between steps.
    assert.ok(
      await sample.evaluate(
        (select) =>
          new Promise((resolve) => requestAnimationFrame(() => resolve(document.activeElement === select))),
      ),
      'Switching reports should keep focus on the sample picker',
    )
    if (useModel) await page.getByLabel('Repository planner').selectOption('literal')
    const other = 'assert shiftlog.format_duration(75) == "1:15"'
    const description = q('.repo-report').getByLabel('Description')
    const examples = 'assert shiftlog.elapsed_minutes("23:45", "00:15") == 30  # fails\n' + other
    await description.click()
    await description.fill(examples)
    assert.equal(await description.inputValue(), examples)
    assert.ok(await button('Analyze report').isEnabled())
    await click('Analyze report')
    await q('.repo-ready').waitFor()
    const original = await page.getByLabel('Python call').inputValue()
    await click('shiftlog.format_duration(75)', q('.repo-alternatives'))
    await q('.repo-ready').waitFor()
    assert.equal(await page.getByLabel('Python value').inputValue(), "'1:15'")
    assert.equal(await q('.repo-quote blockquote').first().innerText(), other)
    assert.match(await q('.repo-quote').innerText(), /line 2/)
    await click('Preview test')
    assert.match(await dlg.innerText(), /1:15/)
    await done()
    await page.getByLabel('Python value').fill("'1:16'")
    await q('.repo-quote').waitFor({ state: 'detached' })
    await click('Reset', q('.repo-review'))
    await q('.repo-ready').waitFor()
    assert.equal(await page.getByLabel('Python call').inputValue(), original)
    assert.equal(await page.getByLabel('Python value').inputValue(), '30')
    assert.match(await q('.repo-quote').innerText(), /line 1/)
    assert.equal(operations.filter((o) => o.op === 'check').length, 0)
    await click('New report')
    // A linked value is still a draft. Edits remove the original citation.
    await description.fill(
      "Expected output\n75 -> '1:15'\n\nSteps to reproduce\nshiftlog.format_duration(75)",
    )
    await click('Analyze report')
    await q('.repo-ready').waitFor()
    const source = page.getByRole('region', { name: 'Expected result source' })
    assert.equal(await source.locator('blockquote').textContent(), "75 -> '1:15'")
    assert.match(await source.innerText(), /Expected value from line 2/)
    await source.locator('summary').click()
    assert.match(await source.getByRole('region').innerText(), /Expected output/)
    assert.equal(await page.getByLabel('Python value').inputValue(), "'1:15'")
    await screen('linked answer and report context')
    await page.getByLabel('Python value').fill("'1:20'")
    await source.waitFor({ state: 'detached' })
    await click('Reset', q('.repo-review'))
    await source.waitFor()
    assert.equal(operations.filter((o) => o.op === 'check').length, 0)
    await click('New report')
    if (useModel) await page.getByLabel('Repository planner').selectOption('model')
    await sample.selectOption('0')
    await click('Analyze report')
    await q('.repo-ready').waitFor()
    assert.equal(await page.getByLabel('Python value').inputValue(), '30')
    assert.equal(operations.filter((o) => o.op === 'check').length, 0)
    await q('.repo-trace summary').click()
    await q('.repo-original summary').click()
    await screen('review and retrieval trace')
    await click('Preview test')
    assert.match(await dlg.innerText(), /self.assertEqual/)
    await screen('test preview')
    await done()
    // It should be possible to inspect another page and resume the exact draft in the same tab.
    await click('Test library')
    await q('.library-tabs').waitFor()
    await click('Repository lab')
    await q('.repo-ready').waitFor()
    assert.equal(await page.getByLabel('Python value').inputValue(), '30')
    if (await run.isDisabled()) {
      assert.equal(await page.getByText(/Isolated execution needs/).count(), 1)
      assert.equal(
        process.env.STILLBROKEN_REQUIRE_BOX ??
          (process.platform === 'darwin' || process.env.STILLBROKEN_BOX_IMAGE ? '1' : '0'),
        '0',
        'Provide a local runner or set STILLBROKEN_REQUIRE_BOX=0 for planning-only tests.',
      )
      console.log('Execution unavailable. Only tested planning and preview.')
    } else {
      runnerAvailable = true
      await run.click()
      await result('The test now passes')
      assert.deepEqual(await q('.repo-observation pre').allTextContents(), ['-1410', '30'])
      assert.equal(operations.filter((o) => o.op === 'check').length, 1)
      const firstCheck = operations.find((o) => o.op === 'check')
      assert.equal(firstCheck.approved, true)
      assert.ok(firstCheck.ticket && !('call' in firstCheck))
      await q('.repo-proof-actions')
        .getByText(/private data before sharing/)
        .waitFor()
      const preview = q('.repo-proof').getByText('Preview Markdown', { exact: true })
      const beforePreview = await page.evaluate(() => window.__copied)
      await preview.click()
      assert.equal(await page.evaluate(() => window.__copied), beforePreview)
      const note = await copySummary()
      assert.equal(note, await q('.repo-proof .plain-text').textContent())
      assert.match(note, /Call\s+shiftlog\.elapsed_minutes\('23:45', '00:15'\)/)
      assert.match(note, /Expected\s+30/)
      assert.match(note, /Base\s+-1410 · 2\/2 agree · test failed/)
      assert.match(note, /Target\s+30 · 2\/2 agree · test passed/)
      assert.doesNotMatch(note, /self\.assertEqual|@|fix confirmed/i)
      assert.equal(operations.filter((o) => o.op === 'check').length, 1)
      await screen('Markdown handoff')
      await preview.click()
      await q('.repo-proof').getByText('Worker evidence', { exact: true }).click()
      assert.equal(await q('.repo-attempts>div').count(), 6)
      await screen('before/after evidence')
      const test = await download('Download test')
      assert.match(test.name, /^test_regression_.*\.py$/)
      assert.match(test.buffer.toString(), /self\.assertEqual\(actual, 30\)/)
      const receipt = await download('Save receipt')
      const parsed = JSON.parse(receipt.buffer.toString())
      assert.ok(note.includes(parsed.sha256))
      assert.equal(parsed.snapshots.length, 2)
      assert.deepEqual(
        parsed.snapshots.map((s) => s.test),
        ['fail', 'pass'],
      )
      await click('New report')
      await q('input[type=file]').setInputFiles({ ...receipt, mimeType: 'application/json' })
      await ready()
      assert.equal(await run.innerText(), 'Re-run receipt')
      await run.click()
      await result('The test now passes')
      await page.getByText('Receipt matched the fresh run.').waitFor()
      // A fixture from a different backend must keep failing the comparison, even though
      // the two new local measurements agree with each other.
      const reference = structuredClone(parsed)
      delete reference.sha256
      for (const side of reference.snapshots) side.backend = side.backend === 'macos' ? 'docker' : 'macos'
      reference.sha256 = createHash('sha256').update(JSON.stringify(reference)).digest('hex')
      const otherBackend = {
        name: 'alternate-backend.json',
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(reference)),
      }
      await click('New report')
      await q('input[type=file]').setInputFiles(otherBackend)
      await ready()
      await run.click()
      await result('The test now passes')
      const mismatch = page.getByText('The replay could not confirm the saved result.')
      await mismatch.waitFor()
      assert.ok((await mismatch.innerText()).includes(reference.sha256.slice(0, 10)))
      assert.match(await copySummary(), /Could not confirm the saved receipt/)
      await whilePending('job', () => click('Re-run check'), checkActivityLock)
      await q('.repo-progress').waitFor({ state: 'detached', timeout: 45000 })
      await mismatch.waitFor()
      assert.equal(
        JSON.parse(operations.findLast((o) => o.op === 'prepare').receipt).sha256,
        reference.sha256,
      )
      assert.equal(JSON.parse((await download('Save receipt')).buffer.toString()).sha256, parsed.sha256)
      await click('New report')
      await click('Activity')
      await click('Open', q('.repo-queue-row').first())
      await mismatch.waitFor()
      assert.equal(await button('Re-run check').count(), 0)
      await q('input[type=file]').setInputFiles({ ...receipt, mimeType: 'application/json' })
      await page.getByText('Choose the original receipt ' + reference.sha256.slice(0, 10)).waitFor()
      assert.equal(await run.count(), 0)
      const chooser = page.waitForEvent('filechooser')
      await click('Open receipt')
      await (await chooser).setFiles(otherBackend)
      await ready()
      assert.equal(await run.innerText(), 'Re-run receipt')
      await run.click()
      await result('The test now passes')
      await mismatch.waitFor()
      await click('Edit check')
      await ready()
      const field = page.getByLabel('Python call')
      const saved = await field.inputValue()
      await field.fill('xyz()')
      await q('.repo-review .notice').waitFor()
      assert.ok(await run.isDisabled())
      await field.fill(saved)
      await page.getByLabel('Expected behavior').selectOption('observe')
      await ready()
      await run.click()
      await result('The behavior changed')
      assert.equal(await q('.repo-artifact').count(), 0)
      // Hold the request so a slow response cannot overwrite a new draft.
      await whilePending(
        'check',
        () => click('Re-run check'),
        async () => {
          assert.ok(await button('Set expectation').isDisabled())
          for (const choice of await button('Use as expectation').all()) assert.ok(await choice.isDisabled())
          await checkActivityLock()
        },
      )
      await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
      await click('Use as expectation', q('.repo-observation').last())
      await ready()
      await page.getByText(/You chose a measured output/).waitFor()
      assert.equal(await page.getByLabel('Python value').inputValue(), '30')
      await page.getByLabel('Python value').fill('25')
      await ready()
      await run.click()
      await result('The behavior changed')
      await page.getByText(/Neither snapshot met/).waitFor()
      await click('Activity')
      await q('.repo-queue-row').first().waitFor()
      await q('.repo-dialog summary').click()
      await screen('worker activity')
      const late = await whilePending(
        'job',
        () => click('Open', q('.repo-queue-row').first()),
        async () => {
          assert.ok(await button('Clear finished jobs', dlg).isDisabled())
          await done()
          await click('New report')
        },
      )
      assert.equal(await late.response(), null, 'Closing Activity should cancel the pending Open')
      await q('.repo-report').waitFor()
      await click('Activity')
      await click('Open', q('.repo-queue-row').first())
      await result('The behavior changed')
      await click('New report')
      // Recovery must be a separately approved measurement with a fresh expectation.
      await click('Enter a call')
      await field.fill("shiftlog.Shift('08:00', '17:00')")
      await page.getByLabel('Expected behavior').selectOption('value')
      await page.getByLabel('Python value').fill('5')
      await ready()
      await run.click()
      await result('The evidence is incomplete')
      await screen('unsupported object and suggested observations')
      const incomplete = await copySummary()
      assert.match(incomplete, /evidence is incomplete for this input/)
      assert.equal(
        incomplete.match(/unsupported return value · 2 attempts, no stable result · test not run/g)?.length,
        2,
      )
      assert.doesNotMatch(incomplete, /test passed|test failed/)
      const checkCount = () => operations.filter((op) => op.op === 'check').length
      const alreadyApproved = checkCount()
      await click(/^Review return type/)
      await ready()
      assert.equal(await field.inputValue(), "type(shiftlog.Shift('08:00', '17:00')).__name__")
      assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'observe')
      assert.equal(checkCount(), alreadyApproved)
      await run.click()
      await result('The same result on both versions')
      assert.equal(checkCount(), alreadyApproved + 1)
      assert.equal(await q('.repo-observation').filter({ hasText: 'Shift' }).count(), 2)
      await click('New report')
      const bad = { ...parsed, sha256: 'f'.repeat(64) }
      await q('input[type=file]').setInputFiles({
        ...receipt,
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(bad)),
      })
      await q('.repo .notice').waitFor()
      assert.equal(await run.count(), 0)
      await click('Activity')
      await click('Clear finished jobs', dlg)
      await dlg.getByText(/Analyze an issue/).waitFor()
      await done()
      await page.keyboard.press('n')
      await dlg.waitFor()
      await screen('workflow choice')
      await click(/Start a new repository/, dlg)
      await q('.repo-report').waitFor()
      assert.equal(await sample.inputValue(), '-1')
      await click('Dark mode')
      await page.setViewportSize({ width: 360, height: 760 })
      await screen('mobile report')
      await sample.selectOption('2')
      if (useModel) await page.getByLabel('Repository planner').selectOption('literal')
      await click('Analyze report')
      await q('.repo-question').waitFor()
      assert.ok(await run.isDisabled())
      await screen('mobile abstention')
      await field.fill("shiftlog.elapsed_minutes('12:10', '11:05')")
      await ready()
      await run.click()
      await result('The behavior changed')
      await screen('mobile evidence')
      await click('Activity')
      await q('.repo-queue-row').first().waitFor()
      await screen('mobile activity')
      await done()
      await click('New report')
      await click('Open project')
      await screen('mobile project')
      await done()
      await page.setViewportSize({ width: 320, height: 670 })
      await screen('compact report')
      await click('Enter a call')
      await field.fill("shiftlog.elapsed_minutes('23:45', '00:15')")
      await page.getByLabel('Expected behavior').selectOption('value')
      await page.getByLabel('Python value').fill('30')
      await ready()
      await screen('compact review')
      await run.click()
      await result('The test now passes')
      await screen('compact evidence')
      if (useModel) {
        await page.setViewportSize({ width: 1200, height: 870 })
        await click('New report')
        await sample.selectOption('1')
        await page.getByLabel('Repository planner').selectOption('model')
        await click('Analyze report')
        await click('Stop', q('.repo-progress'))
        await page.getByText(/Stopped\. You can/).waitFor({ timeout: 30000 })
        await click('Analyze report')
        await q('.repo-ready').waitFor({ timeout: 100000 })
        assert.equal(await page.getByLabel('Python value').inputValue(), '225')
        await run.click()
        await result('The test now passes')
        assert.deepEqual(await q('.repo-observation pre').allTextContents(), ['0', '225'])
        await click('Activity')
        const metrics = q('.repo-metrics strong')
        await metrics.first().waitFor()
        assert.ok(Number(await metrics.nth(1).innerText()) > 0)
        await done()
        await click('New report')
        await page.getByLabel('Repository planner').selectOption('model')
        const suggest = page.getByLabel('Find expected-result evidence')
        assert.equal(await suggest.isChecked(), false)
        await suggest.check()
        const requested = 'The result should be 30, not -1410.'
        await q('.repo-report')
          .getByLabel('Title', { exact: true })
          .fill('The old test assumes a negative duration')
        await q('.repo-report')
          .getByLabel('Description')
          .fill("assert shiftlog.elapsed_minutes('23:45', '00:15') == -1410\n" + requested)
        const previousChecks = checkCount()
        await click('Analyze report')
        await q('.repo-suggestion blockquote').waitFor({ timeout: 110000 })
        assert.equal(operations.filter((op) => op.op === 'investigate').at(-1).suggest, true)
        assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'observe')
        assert.equal(await q('.repo-suggestion blockquote').textContent(), requested)
        assert.equal(await q('.repo-suggestion button').count(), 0)
        assert.equal(await button('Use suggested result').count(), 0)
        await page.setViewportSize({ width: 360, height: 720 })
        await q('.repo-suggestion summary').click()
        assert.match(await q('.repo-suggestion details').innerText(), /-1410/)
        await screen('conflicting expectation on mobile')
        await page.getByLabel('Expected behavior').selectOption('value')
        assert.equal(await page.getByLabel('Python value').inputValue(), '')
        await page.getByLabel('Python value').fill('30')
        await ready()
        assert.equal(await q('.repo-suggestion blockquote').textContent(), requested)
        await screen('manually entered result before approval')
        await page.getByLabel('Expected behavior').selectOption('observe')
        await ready()
        await field.fill("shiftlog.elapsed_minutes('23:40', '00:15')")
        await ready()
        assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'observe')
        assert.equal(await q('.repo-suggestion').count(), 0)
        assert.equal(checkCount(), previousChecks)
        console.log(
          'Verified live MLX cancellation, replanning, 0 → 225, citation-only review, and model usage.',
        )
      }
    }
    assert.deepEqual(errors, [])
    assert.deepEqual(findings, [])
    console.log(
      'Repository flow passed on',
      checks.length,
      'screens.',
      accessibility ? 'Axe checked.' : 'Axe skipped.',
    )
    await context.close()
  },
  { workbench: useModel ? 'mlx' : 'literal' },
)

await checkDraftDownload()
console.log('Draft downloads and manual expectation entry passed.')
if (runnerAvailable) {
  await checkReceiptHandoff()
  console.log('Verified a new review after fixing an import.')
  await checkTypedReturns()
  console.log('Verified typed keys and large byte strings on a local checkout.')
}
