import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'
import { checkProvenance } from './provenance.mjs'

const live = process.env.STILLBROKEN_REPLAY_ISSUE === '1'
const model = live && process.env.STILLBROKEN_MLX === '1'
const errors = []
let scans = 0
let freshRuns = 0
let assistedRuns = 0
await withBrowser(
  async ({ browser, url, root }) => {
    const catalog = JSON.parse(await readFile(join(root, 'benchmarks/repository/replays.json'), 'utf8'))
    assert.equal(catalog.default, 'E11')
    const context = await browser.newContext({
      viewport: { width: 1330, height: 900 },
      reducedMotion: 'reduce',
    })
    const calls = []
    await context.route('**/*', (route) => {
      const req = route.request()
      if (/^https?:/.test(req.url()) && !req.url().startsWith(url)) {
        errors.push('Off-device request')
        return route.abort()
      }
      if (req.method() === 'POST' && req.url().endsWith('/api/repository')) calls.push(req.postDataJSON())
      return route.continue()
    })
    const page = await context.newPage()
    page.setDefaultTimeout(10000)
    page.on('pageerror', (e) => errors.push(e.message))
    const button = (name, p = page) => p.getByRole('button', { name, exact: true })
    async function scan(where) {
      await page.evaluate(() => document.fonts.ready)
      assert.ok(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            [...document.querySelectorAll('dialog[open] .dialog-body')].every(
              (el) => el.scrollWidth <= el.clientWidth + 1,
            ),
        ),
        where + ' horizontal overflow',
      )
      if (process.env.SKIP_AXE === '1') return
      const report = await new AxeBuilder({ page }).analyze()
      for (const v of report.violations)
        errors.push([where, v.id, v.nodes.slice(0, 2).map((n) => [n.target, n.failureSummary])])
      scans++
    }
    await page.goto(url)
    await page.getByLabel('Title', { exact: true }).fill('Retain my sample report')
    const checks = () => calls.filter((c) => c.op === 'check')
    await button('GitHub cases').click()
    const dialog = page.getByRole('dialog', { name: 'Replay a GitHub issue' })
    await dialog.waitFor()
    const items = dialog.locator('.repo-case-item')
    assert.equal(await items.count(), catalog.items.length)
    assert.deepEqual(
      await items.locator('h3 + small').allTextContents(),
      catalog.items.map((row) => row.case),
    )
    assert.equal(catalog.items[0].case, catalog.default)
    assert.equal(await items.first().getByText('First proposal · fail → pass').count(), 1)
    assert.equal(await dialog.getByText('First proposal · one snapshot').count(), 1)
    await scan('picker')
    await page.setViewportSize({ width: 360, height: 784 })
    await scan('narrow picker')
    // The classic G02 and the independently saved v8 G02 have different
    // provenance and approval scopes, despite having identical test bytes.
    const catalogNotes = JSON.parse(
      await readFile(join(root, 'benchmarks', 'grounding', 'upstream.json'), 'utf8'),
    )
    const predictions = dialog.locator('.repo-prediction')
    const field = dialog.getByRole('searchbox', { name: 'Find a test' })
    const phase = dialog.getByLabel('Study phase')
    await button('Verified predictions').click()
    await predictions.first().waitFor()
    assert.equal(await predictions.count(), Object.keys(catalogNotes).length)
    await phase.selectOption('unseen')
    assert.equal(await predictions.count(), Object.keys(catalogNotes).filter((k) => /^O/.test(k)).length)
    await phase.selectOption('secondary')
    assert.equal(await predictions.count(), Object.keys(catalogNotes).filter((k) => /^N/.test(k)).length)
    await phase.selectOption('development')
    await field.fill('j01')
    assert.equal(await predictions.count(), 1)
    assert.equal(await predictions.locator('h3').innerText(), catalogNotes.J01.title)
    await scan('verified prediction on narrow screen')
    await field.fill('no-matching-prediction-available')
    assert.equal(await predictions.count(), 0)
    await button('Clear filters').click()
    assert.equal(await predictions.count(), Object.keys(catalogNotes).length)
    assert.equal(await phase.inputValue(), 'all')
    assert.equal(checks().length, 0)
    await button('Assisted cases').click()
    const assisted = dialog.locator('.repo-assisted')
    await assisted.first().waitFor()
    assert.equal(await assisted.count(), 6)
    assert.match(await dialog.innerText(), /outside that score/)
    assert.equal(checks().length, 0)
    await scan('assisted cases with setup disclosure')
    await button('Start from report').click()
    const reports = dialog.locator('.repo-first-report')
    await reports.first().waitFor()
    assert.equal(await reports.count(), 16)
    assert.equal(await reports.nth(1).locator('h3').innerText(), 'Zero in Turkish')
    assert.equal(checks().length, 0)
    await scan('start from the original GitHub reports')
    const sample = dialog.getByRole('combobox', { name: 'Report sample' })
    const findReport = dialog.getByRole('searchbox', { name: 'Find a report' })
    await sample.selectOption('I')
    assert.equal(await reports.count(), 14)
    const missing = reports.filter({ hasText: 'I06' })
    assert.match(await missing.innerText(), /exceeded the study limit/)
    assert.equal(await missing.locator('button, summary').count(), 0)
    await findReport.fill('h02')
    assert.equal(await sample.inputValue(), 'H')
    assert.equal(await reports.count(), 1)
    await findReport.fill('no-such-report-in-the-study')
    assert.equal(await reports.count(), 0)
    await sample.selectOption('J')
    assert.equal(await reports.count(), 20)
    assert.equal(await findReport.inputValue(), '')
    await scan('search original reports at phone width')
    assert.equal(checks().length, 0)
    await button('Classic cases').click()
    assert.equal(await items.count(), catalog.items.length)
    if (!live) {
      assert.equal(checks().length, 0)
      assert.equal(await dialog.locator('.repo-case-item button').count(), catalog.items.length)
      await page.keyboard.press('Escape')
    } else {
      const other = await context.newPage()
      await other.goto(url)
      await button('GitHub cases', other).click()
      await button('Inspect A55', other).click()
      await other.getByRole('heading', { name: 'GitHub case A55' }).waitFor()
      await button('Inspect E11').click()
      await page.getByRole('heading', { name: 'GitHub case E11' }).waitFor()
      await button('Re-run receipt').waitFor()
      assert.equal(checks().length, 0)
      await scan('narrow case preview')
      await button('Re-run receipt').click()
      await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
      assert.equal(checks().length, 1)
      assert.equal(checks()[0].scope, 'E11')
      assert.equal(checks()[0].approved, true)
      assert.deepEqual(await page.locator('.repo-observation pre').allTextContents(), [
        "[('', 'extra')]",
        '[]',
      ])
      await scan('case results')
      const archive = page.locator('.repo-archive')
      await archive.getByText(/First proposal from the local evaluation/).waitFor()
      await button('Edit check').click()
      // The reference stays active until the editor actually changes.
      await button('Re-run receipt').waitFor()
      await page.getByLabel('Python value').fill("['changed']")
      await archive.getByText(/separate from the saved evaluation/).waitFor()
      assert.equal(await archive.getByText(/First proposal from the local evaluation/).count(), 0)
      await button('Review saved call').click()
      await button('Re-run receipt').waitFor()
      await archive.getByText(/First proposal from the local evaluation/).waitFor()
      await button('New report').click()
      await archive.getByText(/A new report uses this case/).waitFor()
      await button('Review saved call').click()
      await archive.getByText(/First proposal from the local evaluation/).waitFor()
      assert.equal(checks().length, 1)
      await button('Activity', other).click()
      await other.locator('.repo-metrics').waitFor()
      assert.equal(await other.locator('dialog .repo-job').count(), 0)
      await other.close()
      await page.setViewportSize({ width: 1330, height: 900 })
      await button('Back to sample').click()
      assert.equal(await page.getByLabel('Title', { exact: true }).inputValue(), 'Retain my sample report')
      for (const id of ['C12', 'B01', 'F02']) {
        await button('GitHub cases').click()
        await button('Inspect ' + id).click()
        await page.getByRole('heading', { name: 'GitHub case ' + id }).waitFor()
        await button('Re-run receipt').click()
        await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
        assert.equal(checks().at(-1).scope, id)
        if (id === 'F02') {
          await button('Try a simplified report').click()
          await page.getByText(/editable example paraphrases/).waitFor()
          await button('Analyze report').click()
          await page
            .getByText(/describes a lossless round trip/)
            .first()
            .waitFor({ timeout: 30000 })
          await scan('report-only round trip')
          assert.equal(checks().length, 4)
          await page.locator('.repo-review-actions button.primary:enabled').click()
          await page.getByText(/new check produced the same receipt/).waitFor({ timeout: 45000 })
          await page
            .getByText(/The test now passes/)
            .first()
            .waitFor()
          const difference = page.locator('.repo-text-difference')
          assert.match(await difference.locator('summary').innerText(), /First at index \d+/)
          await difference.locator('summary').click()
          assert.deepEqual((await difference.locator('dd:first-of-type code').allTextContents()).sort(), [
            'U+0020',
            'U+005D',
          ])
          assert.deepEqual((await difference.locator('mark').allTextContents()).sort(), [']', '␠'])
          await scan('new result distinguished from archive')
        }
        await button('Back to sample').click()
      }
      assert.equal(checks().length, 5)
      await button('GitHub cases').click()
      await button('Inspect G02').click()
      await page.getByRole('heading', { name: 'GitHub case G02' }).waitFor()
      if (model) {
        await button('Try a simplified report').click()
        await page.getByRole('combobox', { name: 'Repository planner' }).selectOption('model')
        const option = page.getByRole('checkbox', { name: 'Find expected-result evidence' })
        assert.equal(await option.isChecked(), false)
        await option.check()
        await button('Analyze report').click()
        await page.locator('.repo-suggestion blockquote').waitFor({ timeout: 95000 })
        assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'observe')
        assert.equal(await page.locator('.repo-suggestion blockquote').textContent(), '`sıfır`')
        assert.equal(await page.locator('.repo-suggestion button').count(), 0)
        await page.locator('.repo-suggestion summary').click()
        assert.match(await page.locator('.repo-suggestion details').innerText(), /Expected output/)
        await scan('Turkish citation without an answer')
        await page.getByLabel('Expected behavior').selectOption('value')
        assert.equal(await page.getByLabel('Python value').inputValue(), '')
        await page.getByLabel('Python value').fill("'sıfır'")
        assert.equal(await page.getByLabel('Python value').inputValue(), "'sıfır'")
        assert.equal(checks().length, 5)
        await page.locator('.repo-review-actions button.primary:enabled').click()
        await page.getByText(/new check produced the same receipt/).waitFor({ timeout: 45000 })
      } else {
        await button('Re-run receipt').click()
        await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
      }
      assert.equal(checks().length, 6)
      assert.equal(checks().at(-1).scope, 'G02')
      assert.deepEqual(await page.locator('.repo-observation pre').allTextContents(), ["''", "'sıfır'"])
      await scan('Turkish revision and Unicode output')
      if (!(await button('Try a paired example').count())) {
        await button('Review saved call').click()
      }
      await button('Try a paired example').click()
      await button('Analyze report').click()
      const evidence = page.getByRole('region', { name: 'Expected result source' })
      await evidence.waitFor({ timeout: 95000 })
      assert.equal(await evidence.locator('blockquote').textContent(), '0 -> sıfır')
      assert.equal(await page.getByLabel('Expected behavior').inputValue(), 'value')
      assert.equal(await page.getByLabel('Python value').inputValue(), "'sıfır'")
      assert.equal(checks().length, 6)
      await scan('report supplies a typed prediction with no run')
      await page.locator('.repo-review-actions button.primary:enabled').click()
      await page.getByText(/new check produced the same receipt/).waitFor({ timeout: 45000 })
      assert.equal(checks().length, 7)
      assert.deepEqual(await page.locator('.repo-observation pre').allTextContents(), ["''", "'sıfır'"])
      await scan('paired prediction verifies independently')
      await button('Back to sample').click()
      assert.equal(await page.getByLabel('Title', { exact: true }).inputValue(), 'Retain my sample report')
      await scan('sample restored')
      const fresh =
        process.env.STILLBROKEN_HOLDOUTS === '1'
          ? Object.keys(catalogNotes).filter((id) => /^[KLMNO][0-9]{2}$/.test(id))
          : []
      for (const id of ['J01', 'G02', ...fresh]) {
        const current = fresh.includes(id)
        const code = (current ? 'app-' : 'v8-') + id
        await button('GitHub cases').click()
        await button('Verified predictions').click()
        if (current)
          await phase.selectOption(
            id.startsWith('O') ? 'unseen' : id.startsWith('N') ? 'secondary' : 'development',
          )
        await field.fill(id)
        await button('Inspect ' + id).click()
        await page.getByRole('heading', { name: 'GitHub case ' + id }).waitFor()
        await page
          .getByText(
            current
              ? /Verified v10 prediction from the (unseen|secondary|development) sample/
              : /Verified v8 prediction from the development sample/,
          )
          .waitFor()
        await button('Re-run receipt').waitFor()
        const total = checks().length
        assert.equal(calls.filter((op) => op.op === 'open_case').at(-1).case, code)
        await scan('review saved prediction ' + code)
        await button('Re-run receipt').click()
        await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
        assert.equal(checks().length, total + 1)
        assert.equal(checks().at(-1).scope, code)
        if (current) freshRuns++
        assert.equal(checks().at(-1).approved, true)
        await button('Back to sample').click()
        assert.equal(await page.getByLabel('Title', { exact: true }).inputValue(), 'Retain my sample report')
      }
      assert.equal(freshRuns, fresh.length)
      if (process.env.STILLBROKEN_ASSISTED === '1') {
        const attempts = JSON.parse(
          await readFile(join(root, 'benchmarks', 'grounding', 'drafts', 'assisted.json'), 'utf8'),
        )
        const featured = ['G05', 'G13', 'G14', 'G15', 'G16', 'K08']
        assert.deepEqual(Object.keys(attempts), featured)
        for (const id of featured) {
          const prior = checks().length
          await button('GitHub cases').click()
          await button('Assisted cases').click()
          await button('Inspect ' + id).click()
          await page.getByRole('heading', { name: 'GitHub case ' + id }).waitFor({ timeout: 45000 })
          await page.getByText(/Assisted reproduction. Excluded from the benchmark score./).waitFor()
          await button('Re-run receipt').waitFor()
          assert.equal(checks().length, prior)
          assert.equal(calls.filter((op) => op.op === 'open_case').at(-1).case, 'assisted-' + id)
          await scan('assisted preview ' + id)
          if (id === 'G16') {
            await button('Open project').click()
            const setup = page.getByRole('dialog')
            await setup.getByText('Did the index skip a large dictionary?').click()
            await button('Use the current dictionary paths', setup).click()
            assert.equal(await setup.getByLabel('Compare').inputValue(), 'pair')
            const files = await setup.getByLabel('Dictionary files, one per line').inputValue()
            assert.deepEqual(files.split('\n').sort(), [
              'pypinyin/phrases_dict.py',
              'pypinyin/pinyin_dict.py',
            ])
            const rebuild = setup.getByLabel('Rebuild the dictionaries in smaller modules')
            assert.equal(await rebuild.isChecked(), false)
            assert.equal(await rebuild.isEnabled(), true)
            await scan('reuse current dictionary paths')
            await page.keyboard.press('Escape')
            await setup.waitFor({ state: 'hidden' })
            assert.equal(checks().length, prior)
          }
          await button('Re-run receipt').click()
          await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
          assert.equal(checks().length, prior + 1)
          assert.equal(checks().at(-1).scope, 'assisted-' + id)
          assert.equal(checks().at(-1).approved, true)
          // A first-attempt receipt cannot verify a different setup. Exercise a
          // deliberate handoff into a new approval using the same public check.
          await button('New report').click()
          const blocked = attempts[id].first
          const picker = page.waitForEvent('filechooser')
          await button('Replay receipt').click()
          await (
            await picker
          ).setFiles({
            name: id + '-first.json',
            mimeType: 'application/json',
            buffer: Buffer.from(blocked.receipt),
          })
          await button('Reuse as new draft').click()
          if (id === 'G13') {
            // The package root changed. The former call must not be silently rewritten.
            await page.getByText(/Could not copy this check/).waitFor()
            assert.equal(checks().length, prior + 1)
          } else {
            await page.getByText(/New draft from a receipt/).waitFor()
            const start = page.locator('.repo-review-actions button.primary:enabled')
            await start.waitFor()
            assert.equal(checks().length, prior + 1)
            assert.equal(await page.getByLabel('Python call').inputValue(), blocked.call)
            assert.equal(await page.getByLabel('Python value').inputValue(), blocked.expected)
            assert.equal(await button('Re-run receipt').count(), 0)
            await start.click()
            await page.getByText(/new check produced the same receipt/).waitFor({ timeout: 45000 })
            assert.equal(checks().length, prior + 2)
            assert.notEqual(checks().at(-1).ticket, checks().at(-2).ticket)
            assert.equal(checks().at(-1).scope, 'assisted-' + id)
            const saved = page.waitForEvent('download')
            await button('Download test').click()
            assert.equal(await readFile(await (await saved).path(), 'utf8'), blocked.test.source)
          }
          await scan('blocked draft on new setup ' + id)
          assistedRuns++
          await button('Back to sample').click()
          assert.equal(
            await page.getByLabel('Title', { exact: true }).inputValue(),
            'Retain my sample report',
          )
        }
      }
    }
    if (!(await page.getByText('Execution unavailable', { exact: true }).count())) {
      // Use the bundled sample so this regression also runs without GitHub snapshots.
      await page.getByLabel('Choose a sample report').selectOption('0')
      await button('Analyze report').click()
      await button('Run on both').click()
      await button('Save receipt').waitFor({ timeout: 45000 })
      const download = page.waitForEvent('download')
      await button('Save receipt').click()
      const buffer = await readFile(await (await download).path())
      const reference = JSON.parse(buffer.toString())
      delete reference.sha256
      for (const side of reference.snapshots) side.backend = side.backend === 'macos' ? 'docker' : 'macos'
      reference.sha256 = createHash('sha256').update(JSON.stringify(reference)).digest('hex')
      const original = {
        name: 'other-backend.json',
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(reference)),
      }
      await button('New report').click()
      await page.getByLabel('Receipt file').setInputFiles(original)
      await button('Re-run receipt').click()
      const mismatch = page.getByText('The replay could not confirm the saved result.')
      await mismatch.waitFor({ timeout: 45000 })
      const approvals = checks().length
      await button('New report').click()
      await button('Activity').click()
      await button('Open', page.locator('.repo-queue-row').first()).click()
      await mismatch.waitFor()
      const steps = page.getByRole('navigation', { name: 'Investigation steps' })
      const review = page.locator('.repo-review')
      const open = button('Open receipt', review)
      const prepares = () => calls.filter((op) => op.op === 'prepare')
      const before = prepares().length
      await button('Edit check').click()
      await open.waitFor()
      assert.ok((await review.innerText()).includes(reference.sha256.slice(0, 10)))
      await steps.getByRole('button', { name: /Evidence/ }).click()
      await mismatch.waitFor()
      await steps.getByRole('button', { name: /Review/ }).click()
      await open.waitFor()
      await scan('restored receipt required before replay')
      assert.equal(prepares().length, before)
      const value = page.getByLabel('Python value')
      await value.fill('31')
      await review.locator('.repo-ready').waitFor()
      assert.ok(await button('Run new check').isEnabled())
      assert.ok(await steps.getByRole('button', { name: /Evidence/ }).isDisabled())
      await value.fill('(30)')
      await open.waitFor()
      await button('Reset', review).click()
      assert.equal(await value.inputValue(), '30')
      await open.waitFor()
      const wrong = page.waitForEvent('filechooser')
      await open.click()
      await (await wrong).setFiles({ ...original, name: 'measured.json', buffer })
      await page.getByText('Choose the original receipt ' + reference.sha256.slice(0, 10)).waitFor()
      assert.equal(await button('Run on both').count(), 0)
      const choose = page.waitForEvent('filechooser')
      await open.click()
      await (await choose).setFiles(original)
      await button('Re-run receipt').waitFor()
      await review.locator('.repo-ready').waitFor()
      assert.equal(JSON.parse(prepares().at(-1).receipt).sha256, reference.sha256)
      assert.equal(checks().length, approvals)
      await button('Re-run receipt').click()
      await mismatch.waitFor({ timeout: 45000 })
      assert.equal(checks().length, approvals + 1)
      await checkProvenance(page, url, scan)
    }
    await context.close()
  },
  { workbench: model ? 'mlx' : 'literal' },
)
assert.deepEqual(errors, [])
console.log(
  'Verified the replay picker and ' +
    scans +
    ' accessibility scans. ' +
    (live
      ? 'Five classic and two development prediction receipts matched.' +
        (freshRuns ? ' Matched ' + freshRuns + ' v10 predictions.' : '') +
        (assistedRuns ? ' Matched ' + assistedRuns + ' assisted cases.' : '') +
        (model ? ' Verified the citation-only review for Turkish zero.' : '')
      : 'No live source required.'),
)
