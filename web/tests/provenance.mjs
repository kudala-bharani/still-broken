import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

// The public import is a fixture. Planning, approval, execution and receipt
// replay go through the real local workbench using only its sample library.
export async function checkProvenance(page, url, scan) {
  const button = (name, scope = page) => scope.getByRole('button', { name, exact: true })
  const click = (name, scope) => button(name, scope).click()
  const issue = 'https://github.com/example/shiftlog/issues/35'
  const title = 'Private case title'
  const body = "Expected output\n75 -> '1:15'\n\nSteps to reproduce\nshiftlog.format_duration(75)"
  const privateText = /Private case|example\/shiftlog|github\.com|private-query|75 ->|Steps to reproduce/
  const source = page.getByRole('region', { name: 'Expectation source', exact: true })
  const summary = page.locator('.repo-proof .plain-text')
  const run = async (text) => {
    await page.locator('.repo-review-actions button.primary:enabled').click()
    await button('Save receipt').waitFor({ timeout: 45000 })
    const note = await summary.textContent()
    assert.doesNotMatch(note, privateText)
    if (text) {
      assert.match(await source.innerText(), text)
      assert.match(note, text)
    } else {
      assert.equal(await source.count(), 0)
      assert.doesNotMatch(note, /Source    /)
    }
    return note
  }
  const download = async (name) => {
    const pending = page.waitForEvent('download')
    await click(name)
    const buffer = await readFile(await (await pending).path())
    assert.doesNotMatch(buffer.toString(), privateText)
    return buffer
  }
  await page.route(url + 'api/issue', (route) =>
    route.fulfill({
      json: { title, body, repository: 'example/shiftlog', number: 35, url: issue },
    }),
  )
  await click('New report')
  await page.getByLabel('Repository planner').selectOption('literal')
  await click('Import issue')
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('GitHub issue URL').fill(issue + '?private-query#details')
  await click('Import issue', dialog)
  await dialog.waitFor({ state: 'detached' })
  await click('Analyze report')
  await page.locator('.repo-ready').waitFor()
  const link = page.locator('.repo-original a')
  assert.equal(await link.getAttribute('href'), issue)
  await run(/Proposed from report line 4\./)
  await source.locator('summary').click()
  assert.equal(await source.locator('blockquote').textContent(), "75 -> '1:15'")
  await scan('expectation source on a new report')
  const receipt = await download('Save receipt')
  const test = await download('Download test')
  await click('Re-run check')
  await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
  assert.match(await source.innerText(), /Proposed from report line 4\./)

  // Manually restoring identical bytes must not revive a discarded citation.
  await click('Edit check')
  const value = page.getByLabel('Python value')
  await value.fill("'1:16'")
  await value.fill("'1:15'")
  assert.equal(await page.locator('.repo-quote').count(), 0)
  await run(/Entered manually\./)
  assert.deepEqual(await download('Download test'), test)
  assert.deepEqual(await download('Save receipt'), receipt)

  // Both sides return the same value. Only the button clicked identifies it.
  for (const side of ['base', 'target']) {
    await click('Edit check')
    await page.getByLabel('Expected behavior').selectOption('observe')
    await run()
    await click('Use as expectation', page.locator('.repo-observation').nth(side === 'base' ? 0 : 1))
    await run(new RegExp('Copied from the measured ' + side + ' result'))
  }
  await click('Back to report')
  await page.getByLabel('Title', { exact: true }).fill('Edited case')
  await click('Analyze report')
  await page.locator('.repo-ready').waitFor()
  assert.equal(await link.count(), 0)
  await click('Back to report')
  const alternative = 'assert shiftlog.format_duration(75) == "1:15"'
  await page
    .getByRole('textbox', { name: 'Description' })
    .fill('assert shiftlog.elapsed_minutes("23:45", "00:15") == 30  # fails\n' + alternative)
  await click('Analyze report')
  await click('shiftlog.format_duration(75)', page.locator('.repo-alternatives'))
  await run(/Proposed from report line 4\./)
  assert.equal(await source.locator('blockquote').textContent(), alternative)
  await click('New report')
  await page.getByLabel('Receipt file').setInputFiles({
    buffer: receipt,
    name: 'review.json',
    mimeType: 'application/json',
  })
  await run(/Original source unknown\./)
  await click('Activity')
  await click('Open', page.locator('.repo-queue-row').first())
  await dialog.waitFor({ state: 'detached' })
  assert.match(await source.innerText(), /Original source unknown\./)

  await click('New report')
  await page
    .getByRole('textbox', { name: 'Description' })
    .fill("assert shiftlog.elapsed_minutes('23:45', '00:15') is not None")
  await click('Analyze report')
  const limited = await run(/Proposed from report line 1\./)
  assert.match(limited, /Checks only whether the call returns a value other than None/)
  assert.match(await source.innerText(), /value other than None/)
  await scan('limited assertion with a report citation')
}
