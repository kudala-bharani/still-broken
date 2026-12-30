// Full end-to-end check of the original 16 or one specified sample. Opt-in only.
// Requires the cached original issue text and checkouts, MLX, and macOS isolation.
// STILLBROKEN_REPORT_BASELINE selects literal examples in the same UI.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

if (process.env.STILLBROKEN_REPORTS !== '1')
  throw new Error('Set STILLBROKEN_REPORTS=1 to run the isolated report comparisons.')
const group = process.env.STILLBROKEN_REPORT_GROUP ?? 'G'
assert.match(group, /^[G-O]$/)

const useModel = process.env.STILLBROKEN_REPORT_BASELINE !== '1'
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex')
await withBrowser(
  async ({ browser, url, root }) => {
    const read = async (path) => JSON.parse(await readFile(join(root, 'benchmarks/grounding', path), 'utf8'))
    const path = group === 'O' ? group : ('KLMN'.includes(group) ? 'revised/' : 'claims/') + group
    const cases = await read(path + '/cases.json')
    const recorded = group === 'G' ? await read('setup/first-drafts.json') : []
    const arm = useModel ? ('GHIJ'.includes(group) ? 'repo-v9' : 'repo-v10') : 'without-model'
    const decisions = (await read(path + '/records.json')).filter((r) => r.arm === arm)
    assert.ok(cases.length > 0)
    assert.equal(decisions.length, cases.length)
    if (group === 'G') assert.equal(cases.length, 16)
    const context = await browser.newContext({
      viewport: { width: 1340, height: 932 },
      acceptDownloads: true,
      reducedMotion: 'reduce',
    })
    const page = await context.newPage()
    page.setDefaultTimeout(105000)
    const calls = []
    const errors = []
    page.on('pageerror', () => errors.push('Browser script error'))
    await context.route('**/*', (route) => {
      const req = route.request()
      if (/^https?:/.test(req.url()) && !req.url().startsWith(url)) {
        errors.push('Non-local request')
        return route.abort()
      }
      if (req.method() === 'POST' && req.url().endsWith('/api/repository')) calls.push(req.postDataJSON())
      return route.continue()
    })
    const btn = (name) => page.getByRole('button', { name, exact: true })
    const download = async (name) => {
      const file = page.waitForEvent('download')
      await btn(name).click()
      return readFile(await (await file).path())
    }
    const scan = async () => {
      const result = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
        .analyze()
      assert.deepEqual(
        result.violations.map((v) => v.id),
        [],
      )
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    }
    try {
      await page.goto(url)
      await page.getByLabel('Title', { exact: true }).fill('Original workspace')
      let tests = 0,
        checks = 0,
        success = 0,
        limited = 0
      for (const issue of cases) {
        const key = issue.case
        const scope = 'report-' + key
        const saved = recorded.find((x) => x.case === key)
        const expected = decisions.find((x) => x.case === key)
        const requests = (op) => calls.filter((c) => c.scope === scope && c.op === op)
        await btn('GitHub cases').click()
        await btn('Start from report').click()
        if (group !== 'G') await page.getByRole('combobox', { name: 'Report sample' }).selectOption(group)
        if (expected.status === 'source_error') {
          const entry = page.locator('.repo-first-report').filter({ hasText: key })
          assert.match(await entry.innerText(), /exceeded the study limit/)
          assert.equal(await entry.locator('button,summary').count(), 0)
          assert.equal(expected.proposal, null)
          assert.equal(expected.receipt, null)
          await page.keyboard.press('Escape')
          limited++
          console.log(key, 'matched', 'source limit')
          continue
        }
        const config = page.waitForResponse(
          (res) =>
            res.url().endsWith('/api/repository') &&
            res.request().method() === 'POST' &&
            res.request().postDataJSON().case === scope,
        )
        await btn('Start ' + key).click()
        const session = await (await config).json()
        assert.equal(session.replay, null)
        assert.equal(session.scope, scope)
        assert.equal(session.base.digest, issue.before_digest)
        assert.equal(session.target.digest, issue.after_digest)
        assert.deepEqual(Object.keys(session.starting_issue).sort(), [
          'body',
          'id',
          'reference',
          'title',
          'url',
        ])
        assert.equal(session.starting_issue.url, issue.url)
        await page.getByRole('heading', { name: 'GitHub report ' + key }).waitFor()
        const title = page.getByRole('textbox', { name: 'Title', exact: true })
        assert.equal(await title.inputValue(), session.starting_issue.title)
        assert.equal(requests('investigate').length, 0)
        assert.equal(requests('prepare').length, 0)
        assert.equal(requests('check').length, 0)
        if (key === 'G02') {
          await title.fill('Different issue')
          await btn('Restore original report').click()
          assert.equal(await title.inputValue(), session.starting_issue.title)
          await page.setViewportSize({ width: 320, height: 760 })
          await scan()
          await page.setViewportSize({ width: 1340, height: 932 })
        }
        if (!useModel)
          await page.getByRole('combobox', { name: 'Repository planner' }).selectOption('literal')
        await btn('Analyze report').click()
        if (!expected.proposal) await page.locator('.repo-question').waitFor()
        else if (!expected.artifact) await page.locator('.repo-ready').waitFor()
        else await btn('Preview test').waitFor({ timeout: 105000 })
        const actions = requests('investigate')
        assert.equal(actions.length, 1)
        const investigation = actions[0]
        assert.equal(investigation.use_model, useModel)
        assert.deepEqual(Object.keys(investigation.report).sort(), ['body', 'title'])
        const { title: heading, body } = investigation.report
        assert.equal(hash([heading, body].filter(Boolean).join('\n\n')), issue.sha256)
        assert.equal(
          requests('prepare').some((p) => 'receipt' in p),
          false,
        )
        assert.equal(requests('check').length, 0)
        if (!expected.proposal) {
          assert.equal(await page.getByRole('textbox', { name: 'Python call' }).inputValue(), '')
          assert.ok(await btn('Run on both').isDisabled())
          assert.equal(await btn('Preview test').count(), 0)
          await btn('Back to sample').click()
          assert.equal(await title.inputValue(), 'Original workspace')
          console.log(key, 'matched', 'abstention')
          continue
        }
        if (expected.artifact) {
          await btn('Preview test').click()
          const preview = await download('Save unverified draft')
          assert.equal(hash(preview), expected.artifact)
          if (saved) assert.equal(expected.artifact, saved.test.sha256)
          await page.keyboard.press('Escape')
          tests++
        } else {
          assert.equal(
            await page.getByRole('combobox', { name: 'Expected behavior' }).inputValue(),
            'observe',
          )
          assert.equal(await btn('Preview test').count(), 0)
        }
        if (key === 'G05' || key === 'G16') {
          await page.locator('.repo-readiness summary').click()
          await scan()
        }
        assert.equal(requests('check').length, 0)
        await btn('Run on both').click()
        await btn('Save receipt').waitFor({ timeout: 45000 })
        assert.equal(requests('check').length, 1)
        assert.equal(requests('check')[0].approved, true)
        const receipt = JSON.parse(await download('Save receipt'))
        assert.equal(receipt.sha256, expected.receipt)
        assert.equal(receipt.verdict, expected.verdict)
        if (expected.artifact && saved) assert.equal(receipt.sha256, saved.receipt.sha256)
        if (expected.artifact && session.starting_issue.reference === expected.artifact) {
          assert.match(
            await page.locator('.repo-live-case').innerText(),
            /matches the (earlier v9|study) file byte for byte/,
          )
        }
        if (expected.verdict === 'changed_to_expected') {
          assert.deepEqual(
            receipt.snapshots.map((v) => v.test),
            ['fail', 'pass'],
          )
          assert.equal(receipt.test_sha256, expected.artifact)
          success++
        } else if (expected.verdict === 'inconclusive' || !expected.artifact) {
          assert.equal(receipt.test_sha256, null)
        } else {
          assert.equal(receipt.test_sha256, expected.artifact)
        }
        checks++
        console.log(key, 'matched', receipt.verdict)
        await btn('Back to sample').click()
        assert.equal(await title.inputValue(), 'Original workspace')
      }
      assert.equal(limited, decisions.filter((r) => r.status === 'source_error').length)
      assert.equal(tests, decisions.filter((r) => r.artifact).length)
      assert.equal(checks, decisions.filter((r) => r.receipt).length)
      assert.equal(success, decisions.filter((r) => r.verdict === 'changed_to_expected').length)
      if (group === 'G') {
        assert.equal(tests, useModel ? 16 : 9)
        assert.equal(checks, useModel ? 16 : 10)
        assert.equal(success, useModel ? 11 : 7)
      }
      assert.deepEqual(errors, [])
      console.log(
        arm,
        'matched',
        group,
        cases.length,
        'cases,',
        limited,
        'source limits,',
        tests,
        'test files,',
        checks,
        'receipts,',
        success,
        'fail to pass.',
      )
    } finally {
      await context.close()
    }
  },
  { workbench: 'mlx' },
)
