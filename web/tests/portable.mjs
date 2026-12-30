// Live recheck of five previously graded issues. Only the exported, reviewed
// unittest template is executed. The original GitHub text stays out of files.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { withBrowser } from './browser.mjs'

if (!process.argv.includes('--live')) throw Error('Pass --live to read five public GitHub reports.')

await withBrowser(async ({ browser, url, root }) => {
  const context = await browser.newContext({ reducedMotion: 'reduce', acceptDownloads: true })
  const page = await context.newPage()
  page.setDefaultTimeout(18000)
  const modal = page.getByRole('dialog')
  const click = (name) => page.getByRole('button', { name, exact: typeof name === 'string' }).click()
  const errors = []
  const imports = []
  const runs = []
  page.on('pageerror', (error) => errors.push(error.name))
  page.on('request', (req) => {
    if (!req.url().startsWith(url) && !req.url().startsWith('blob:'))
      errors.push('Unexpected browser request')
    if (req.url() === url + 'api/issue') imports.push(req.postDataJSON().url)
    if (req.url() === url + 'api/examples/run') runs.push(req.postDataJSON().confirmed)
    if (req.url() === url + 'api/run') errors.push('Unexpected curated test')
  })
  const audit = JSON.parse(await readFile(join(root, 'benchmarks/coverage-upstream.json'), 'utf8'))
  const cases = audit.cases.filter((row) => row.status === 'literal')
  assert.equal(cases.length, 5)
  const totals = { passed: 0, different_html: 0, exception: 0 }
  for (const { repo, number, comparison } of cases) {
    await page.goto(url + '#/benchmarks/coverage')
    await page.locator('.coverage-merged summary').click()
    await page.locator('.coverage-merged select').selectOption(String(number))
    await click('Inspect Markdown #' + number)
    const target = 'https://github.com/' + repo + '/issues/' + number
    assert.equal(await modal.locator('input[type=url]').inputValue(), target)
    const reading = page.waitForResponse(url + 'api/issue')
    await click('Import issue')
    const response = await reading
    assert.ok(response.ok(), 'GitHub import failed for #' + number + ' (' + response.status() + ')')
    await modal.getByText(/title and body match the study snapshot/).waitFor()
    assert.equal(imports.at(-1), target)
    await click('Analyze report')
    await click(/Compare this example on 16 releases/)
    const measured = page.waitForResponse(url + 'api/examples/run')
    await click('Run on 16 releases')
    const result = await (await measured).json()
    assert.equal(result.package, 'markdown')
    assert.equal(result.observed, 16)
    const box = page.locator('.html-check')
    await box.locator(':scope > summary').click()
    await box.locator('select').selectOption('3.11.4')
    const expected = await box.locator('textarea').inputValue()
    assert.equal(createHash('sha256').update(expected).digest('hex'), comparison.expected_sha256)
    await click('Check HTML')
    await box.locator('.markdown-unit summary').click()
    const pending = page.waitForEvent('download')
    await click('Download Python test')
    const file = await pending
    const code = await readFile(await file.path(), 'utf8')
    assert.equal(file.suggestedFilename(), 'test_markdown_' + result.digest.slice(0, 12) + '.py')
    assert.equal(code, await box.locator('[aria-label="Python test preview"]').textContent())
    assert.ok(code.includes(result.digest))
    await file.delete()
    const output = execFileSync(
      process.env.PYTHON || 'python3',
      ['-IBS', 'scripts/check_markdown_export.py'],
      {
        cwd: root,
        encoding: 'utf8',
        input: JSON.stringify({ number, spec: result.spec, expected, code }),
      },
    )
    const counts = JSON.parse(output.trim().split('\n').at(-1))
    assert.equal(counts.passed, comparison.same.length)
    assert.equal(counts.different_html + counts.exception, comparison.different.length)
    for (const k of Object.keys(totals)) totals[k] += counts[k]
    console.log('#' + number, counts)
  }
  await context.close()
  assert.equal(imports.length, 5)
  assert.deepEqual(runs, Array(5).fill(true))
  assert.deepEqual(totals, { passed: 50, different_html: 29, exception: 1 })
  assert.deepEqual(errors, [])
  console.log('Five downloaded tests reproduced the 80 recorded HTML comparisons on local wheels.')
})
