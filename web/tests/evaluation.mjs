import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

const issues = [],
  live = process.env.STILLBROKEN_REPLAY_ISSUE === '1'
let scans = 0
const run = async ({ browser, url, root }) => {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 920 },
    acceptDownloads: true,
    reducedMotion: 'reduce',
  })
  const page = await context.newPage()
  page.setDefaultTimeout(9000)
  await context.route('**/*', (route) => {
    const uri = route.request().url()
    if (/^https?:/.test(uri) && !uri.startsWith(url)) {
      issues.push('Unexpected request beyond localhost')
      return route.abort()
    }
    return route.continue()
  })
  page.on('pageerror', (e) => issues.push(e.message))
  const q = (s) => page.locator(s)
  const click = async (name, scope = page) =>
    scope
      .getByRole('button', { name, exact: typeof name === 'string' })
      .first()
      .click()
  async function scan(label) {
    await page.evaluate(() => document.fonts.ready)
    const ok = await page.evaluate(
      () =>
        document.documentElement.scrollWidth <= innerWidth &&
        [...document.querySelectorAll('dialog[open] .dialog-body')].every(
          (el) => el.scrollWidth <= el.clientWidth + 1,
        ),
    )
    assert.ok(ok, label + ' overflows')
    if (process.env.SKIP_AXE === '1') return
    const axe = await new AxeBuilder({ page }).analyze()
    scans++
    for (const rule of axe.violations)
      issues.push([label, rule.id, rule.nodes.slice(0, 2).map((n) => [n.target, n.failureSummary])])
  }
  const study = JSON.parse(await readFile(join(root, 'benchmarks/repository/public.json'), 'utf8'))
  await page.goto(url)
  if (live) {
    await q('.repo-archive').waitFor()
    await q('.repo-review-actions button.primary:enabled').waitFor()
    assert.equal(await q('.repo-proof').count(), 0)
    await scan('case review')
    await click('Re-run receipt')
    await page.getByText('Receipt matched the fresh run.').waitFor({ timeout: 45000 })
    await scan('case evidence')
    await click('New report')
  }
  await click('View repository evaluation')
  await q('.trial-intro').waitFor()
  const published = []
  for (const path of [
    'G',
    'dev/G',
    'semantic/G',
    'paired/G',
    'claims/G',
    'H',
    'dev/H',
    'semantic/H',
    'paired/H',
    'claims/H',
    'I',
    'semantic/I',
    'paired/I',
    'claims/I',
    'J',
    'semantic/J',
    'paired/J',
    'claims/J',
    'K',
    'paired/K',
    'claims/K',
    'app/K',
    'revised/K',
    'L',
    'claims/L',
    'app/L',
    'revised/L',
    'M',
    'revised/M',
    'N',
    'revised/N',
    'O',
  ]) {
    const group = path.at(-1)
    const [summary, cases, records] = await Promise.all(
      ['summary', 'cases', 'records'].map(async (name) =>
        JSON.parse(await readFile(join(root, 'benchmarks', 'grounding', path, name + '.json'), 'utf8')),
      ),
    )
    published.push({ group, path, summary, cases, records })
  }
  const diagnostics = JSON.parse(
    await readFile(join(root, 'benchmarks', 'grounding', 'diagnostics.json'), 'utf8'),
  )
  const picker = q('.ground-picker')
  assert.deepEqual(await picker.locator('.ground-letter').allTextContents(), [
    ...new Set(published.map((g) => g.group)),
  ])
  assert.equal(
    await picker.locator('[aria-pressed="true"] .ground-letter').innerText(),
    published.at(-1).group,
  )
  for (const { group, path, summary, cases, records } of published) {
    const main = Object.keys(summary.arms).find((key) => !Object.hasOwn(summary.paired, key))
    assert.ok(main)
    const label = main === 'repo-v9-review.1' ? 'Reviewed v9' : main.slice(5)
    const arms = [main, ...Object.keys(summary.paired)]
    const total = summary.arms[main]
    const choose = page.getByLabel('Case status')
    const metric = page.getByLabel('Comparison metric')
    await picker.getByText(group, { exact: true }).click()
    if (published.filter((p) => p.group === group).length > 1) {
      const option = page
        .getByRole('group', { name: 'Experiment on these reports' })
        .getByRole('button', { name: new RegExp('^' + label + ' ') })
      await option.click()
      assert.equal(await option.getAttribute('aria-pressed'), 'true')
    }
    await q('.ground-study .trial-intro p')
      .filter({ hasText: 'Group ' + group })
      .waitFor()
    assert.equal(
      (await q('.trial-total strong').innerText()).replace(/\s/g, ''),
      total.success + '/' + summary.reports,
    )
    const stops = q('.ground-stops button')
    assert.equal(
      (await stops.locator('b').allTextContents()).reduce((sum, n) => sum + Number(n), 0),
      summary.reports,
    )
    for (const button of await stops.all()) {
      await button.click()
      assert.equal(await choose.inputValue(), await button.getAttribute('data-stage'))
      assert.equal(await q('.ground-rows .trial-row').count(), Number(await button.locator('b').innerText()))
      await button.click()
      assert.equal(await choose.inputValue(), 'all')
    }
    if (summary.membership) {
      for (const [key, segment] of Object.entries(summary.strata)) {
        if (!segment) continue
        const button = q('.ground-segments button').filter({
          hasText: key === 'new' ? 'New projects' : 'Returning projects',
        })
        assert.equal(
          await button.locator('b').innerText(),
          segment.arms[main].success + ' / ' + segment.reports + ' passed',
        )
        await button.click()
        assert.deepEqual(
          await q('.ground-rows .trial-row > span:first-child').allTextContents(),
          cases.filter((c) => summary.membership[c.case] === key).map((c) => c.case),
        )
        await button.click()
      }
    }
    const table = q('.ground-comparison tbody tr')
    assert.equal(await table.count(), arms.length)
    for (const [i, arm] of arms.entries()) {
      const score = summary.arms[arm]
      const tr = table.nth(i)
      assert.deepEqual((await tr.locator('td:not(.ground-marks)').allTextContents()).map(Number), [
        score.direct_or_exception,
        score.success - score.direct_or_exception,
        score.success,
      ])
      assert.equal(await tr.locator('i.full, i.narrow').count(), score.success)
    }
    await metric.selectOption('review')
    assert.deepEqual((await table.first().locator('td').allTextContents()).map(Number), [
      total.proposed,
      total.with_expectation,
      total.both_accept_test,
    ])
    await metric.selectOption('cost')
    assert.equal(await table.first().locator('td').last().innerText(), String(total.turns))
    await metric.selectOption('results')
    const visible = () => q('.ground-rows .trial-row > span:first-child').allTextContents()
    for (const [arm, pair] of Object.entries(summary.paired)) {
      await page.getByLabel('Paired comparison').selectOption(arm)
      const other = summary.arms[arm].success_ids
      const shared = total.success_ids.filter((id) => other.includes(id))
      const neither = cases
        .map((c) => c.case)
        .filter((id) => !other.includes(id) && !total.success_ids.includes(id))
      assert.equal(shared.length + neither.length, pair.ties)
      const expected = { gained: pair.gained, lost: pair.lost, shared, neither }
      assert.equal(pair.gained.length, pair.wins)
      assert.equal(pair.lost.length, pair.losses)
      for (const [key, ids] of Object.entries(expected)) {
        const button = q('.pair-outcomes button[data-outcome="' + key + '"]')
        assert.equal(Number(await button.locator('strong').innerText()), ids.length)
        assert.equal(await button.isEnabled(), ids.length > 0)
        if (!ids.length) continue
        await button.click()
        assert.equal(await choose.inputValue(), key)
        assert.deepEqual((await visible()).sort(), [...ids].sort())
        assert.equal(await button.getAttribute('aria-pressed'), 'true')
        await button.click()
        assert.equal(await choose.inputValue(), 'all')
      }
      await choose.selectOption('disagree')
      assert.deepEqual((await visible()).sort(), [...pair.gained, ...pair.lost].sort())
    }
    await choose.selectOption('success')
    assert.deepEqual(await visible(), total.success_ids)
    await choose.selectOption('narrow')
    assert.equal((await visible()).length, total.success - total.direct_or_exception)
    await choose.selectOption('absent')
    assert.deepEqual(
      await visible(),
      records.filter((r) => r.arm === main && !r.proposal && r.status === 'ok').map((r) => r.case),
    )
    await choose.selectOption('all')
    const issue = cases.find((c) => total.success_ids.includes(c.case)) ?? cases[0]
    await page.getByLabel('Search repository cases').fill(issue.case)
    await q('.ground-rows .trial-row').click()
    const links = await q('dialog .trial-links a').evaluateAll((nodes) =>
      nodes.map((el) => el.getAttribute('href')),
    )
    assert.equal(links[0], issue.url)
    assert.ok(links[1].endsWith('/tree/' + issue.base))
    assert.ok(links[2].endsWith('/pull/' + issue.pr))
    assert.ok(links[3].includes('/blob/' + issue.merge + '/'))
    assert.equal(await q('dialog .trial-detail').count(), arms.length)
    if (group === 'N') {
      assert.match(await q('dialog .ground-original').innerText(), /Separate review of the issue/)
      assert.match(await q('.ground-study .trial-intro').innerText(), /Only 3 of those/)
    }
    if (total.success) assert.match(await q('dialog .trial-detail').first().innerText(), /fail → pass/)
    if (path === 'claims/G') {
      assert.match(await q('dialog .ground-original').innerText(), /right translation/)
    }
    if (['repo-v8', 'repo-v9', 'repo-v9-review.1', 'repo-v10'].includes(main) && total.success) {
      const draft = JSON.parse(
        await readFile(join(root, 'benchmarks', 'grounding', 'drafts', group, 'verified.json'), 'utf8'),
      ).find((row) => row.case === issue.case)
      const sample = q('dialog .ground-draft')
      await sample.waitFor()
      assert.equal(await sample.locator(':scope > code').textContent(), draft.call)
      assert.deepEqual(await sample.locator('dd').allTextContents(), [draft.before, draft.expected])
      const upstream = JSON.parse(
        await readFile(join(root, 'benchmarks', 'grounding', 'upstream.json'), 'utf8'),
      )[issue.case]
      assert.equal(await sample.locator('.ground-compare p').textContent(), upstream.summary)
      assert.ok(
        (await sample.locator('.ground-compare a').getAttribute('href')).endsWith(
          '/' + upstream.path.split('/').map(encodeURIComponent).join('/') + '#L' + upstream.line,
        ),
      )
      await sample.getByText('Read the generated unittest').click()
      assert.equal(await sample.locator('pre').textContent(), draft.test.source)
      for (const [button, name, expected] of [
        ['Save Python test', draft.test.filename, draft.test.source],
        ['Save test receipt', draft.case + '-receipt.json', draft.receipt],
      ]) {
        const got = page.waitForEvent('download')
        await click(button, sample)
        const file = await got
        assert.equal(file.suggestedFilename(), name)
        assert.equal(await readFile(await file.path(), 'utf8'), expected)
      }
      const replay = sample.locator('.ground-command')
      await replay.locator('summary').click()
      const command =
        `"$(sh './Launch Still Broken.command' --python)" -IBS scripts/replay_prediction.py ` + issue.case
      assert.equal(await replay.locator('code').textContent(), command + ' --open')
      await replay.getByRole('checkbox').check()
      assert.equal(await replay.locator('code').textContent(), command + ' --fetch --open')
      assert.equal(await replay.getByRole('button', { name: 'Copy command' }).count(), 1)
      await scan('verified test ' + path)
    } else assert.equal(await q('dialog .ground-draft').count(), 0)
    await scan('prediction ' + path)
    await page.keyboard.press('Escape')
    if (path === 'claims/G' || path === 'revised/K') {
      const evidence = JSON.parse(
        await readFile(join(root, 'benchmarks', 'grounding', 'drafts', 'assisted.json'), 'utf8'),
      )
      assert.deepEqual(Object.keys(evidence), ['G05', 'G13', 'G14', 'G15', 'G16', 'K08'])
      for (const [key, replay] of Object.entries(evidence)) {
        if (!key.startsWith(group)) continue
        await page.getByLabel('Search repository cases').fill(key)
        await q('.ground-rows .trial-row').click()
        const preview = q('dialog .ground-assisted')
        await preview.waitFor()
        assert.equal(await preview.locator('h3').textContent(), replay.title)
        assert.match(await q('dialog .trial-detail').first().innerText(), /import failed → import failed/)
        assert.equal(await preview.locator(':scope > code').first().textContent(), replay.first.call)
        assert.deepEqual(await preview.locator('dd').allTextContents(), [
          replay.assisted.before,
          replay.assisted.expected,
        ])
        assert.ok((await preview.innerText()).includes('excluded from the score'))
        assert.ok((await preview.innerText()).includes(key === 'G13' ? 'Rewritten test' : 'Same test'))
        if (key === 'G05') {
          assert.match(await q('dialog .ground-original').innerText(), /bypassed the model/)
        }
        if (key === 'G14') {
          assert.match(await q('dialog .ground-original').innerText(), /failed on both revisions/)
        }
        if (key === 'G15') {
          assert.ok(
            (await preview.locator('a').getAttribute('href')).endsWith('/tree/' + replay.assisted.base),
          )
          assert.match(await preview.innerText(), /105 commits/)
        }
        for (const [i, stage] of ['first', 'assisted'].entries()) {
          const part = preview.locator('.ground-file').nth(i)
          const attempt = replay[stage]
          await part.locator('summary').click()
          assert.equal(await part.locator('pre').textContent(), attempt.test.source)
          for (const [button, name, expected] of [
            ['Save ' + stage + ' test', attempt.test.filename, attempt.test.source],
            ['Save ' + stage + ' receipt', key + '-' + stage + '-receipt.json', attempt.receipt],
          ]) {
            const ready = page.waitForEvent('download')
            await click(button, part)
            const file = await ready
            assert.equal(file.suggestedFilename(), name)
            assert.equal(await readFile(await file.path(), 'utf8'), expected)
          }
        }
        await preview.locator('.ground-command summary').click()
        assert.equal(
          await preview.locator('.ground-command code').textContent(),
          `"$(sh './Launch Still Broken.command' --python)" -IBS scripts/replay_assisted.py ` +
            key +
            ' --open',
        )
        await scan('assisted ' + key)
        if (key === 'G15') {
          await page.setViewportSize({ width: 320, height: 750 })
          await scan('assisted compact ' + key)
          await page.setViewportSize({ width: 1440, height: 920 })
        }
        await page.keyboard.press('Escape')
      }
    }
    await page.getByLabel('Search repository cases').fill('')
    await q('.ground-study summary').click()
    const ready = page.waitForEvent('download')
    await click('Save summary and cases')
    const file = await ready
    const reasons = Object.fromEntries(
      records
        .filter((r) => r.proposal && !r.stable.every(Boolean))
        .map((r) => {
          assert.ok(diagnostics.reasons[r.receipt])
          return [r.receipt, diagnostics.reasons[r.receipt]]
        }),
    )
    assert.deepEqual(JSON.parse(await readFile(await file.path(), 'utf8')), {
      summary,
      cases,
      records,
      ...(group === 'N'
        ? {
            reportFit: JSON.parse(
              await readFile(join(root, 'benchmarks', 'grounding', 'setup', 'report-fit-N.json'), 'utf8'),
            ),
          }
        : {}),
      reasons,
    })
    assert.ok(file.suggestedFilename().includes(label))
    await scan('report evidence ' + path)
  }
  await click('Dark mode')
  for (const width of [920, 540, 320]) {
    await page.setViewportSize({ width, height: 840 })
    await scan('compact predictions ' + width)
  }
  await q('.ground-rows .trial-row').first().click()
  await scan('compact prediction dialog')
  await page.keyboard.press('Escape')
  await page.setViewportSize({ width: 1440, height: 920 })
  await click('Light mode')
  for (const [which, expression] of [
    ['A', /^Recent issues/],
    ['B', /^Linked fixes/],
    ['C', /^Other projects/],
  ]) {
    await click(expression)
    const panel = study.groups[which]
    const value = panel.arms.workbench
    const numerators = q('.trial-comparison .trial-bar:first-child b')
    const set = page.getByLabel('Comparison metric')
    for (const metric of [
      'primary',
      'proposed',
      'stable',
      'visible',
      ...(which === 'A' ? [] : ['red_green']),
    ]) {
      await set.selectOption(metric)
      const displayed = await numerators.innerText()
      assert.equal(displayed.replace(/\s+/g, ''), value[metric] + '/' + panel.n)
    }
    await set.selectOption('primary')
    await click('Next cases')
    assert.equal(await q('.trial-row>span:first-child').first().innerText(), which + '09')
    await click('Previous cases')
    await page.getByLabel('Case status').selectOption('disagree')
    const wanted = study.cases.filter(
      (r) =>
        r.case.startsWith(which) &&
        Object.values(r.arms).some(
          (a) => (a.reason === 'success') !== (r.arms.workbench.reason === 'success'),
        ),
    )
    assert.equal(await q('.trial-row').count(), Math.min(8, wanted.length))
    await page.getByLabel('Case status').selectOption('all')
    await page.getByLabel('Search repository cases').fill(which + '04')
    await q('.trial-row').click()
    const issue = study.cases.find((row) => row.case === which + '04')
    assert.equal(await q('dialog .trial-links a').first().getAttribute('href'), issue.url)
    assert.equal(await q('dialog .trial-detail').count(), 4)
    if (which === 'B') await scan('linked comparison')
    await page.keyboard.press('Escape')
    await page.getByLabel('Search repository cases').fill('')
    if (which === 'A') await scan('real issues')
  }
  for (const s of await q('.trial-methods summary').all()) await s.click()
  await scan('numbers and methods')
  const ready = page.waitForEvent('download')
  await click('Save summary and cases')
  const file = await ready
  const exported = JSON.parse(await readFile(await file.path(), 'utf8'))
  assert.deepEqual(exported, study)
  for (const [which, name] of [
    ['D', /^New repositories/],
    ['E', /^Stated expectations/],
    ['F', /^Small examples/],
    ['G', /^Exact outputs/],
  ]) {
    const round = JSON.parse(
      await readFile(join(root, 'benchmarks', 'followup', which, 'public.json'), 'utf8'),
    )
    await click(name)
    const grid = q('.trial-grid')
    assert.equal(await grid.locator('tbody tr').count(), 5)
    const order = [
      'workbench',
      which === 'G' ? 'v3' : which === 'F' ? 'v2' : 'v1',
      'literal',
      'mini',
      'aider',
    ]
    for (const [i, key] of order.entries()) {
      const values = round.summary.arms[key]
      assert.deepEqual(
        await grid.locator('tbody tr').nth(i).locator('td').allTextContents(),
        ['proposed', 'stable', 'visible', 'primary'].map((k) => values[k] + ' of ' + round.summary.n),
      )
    }
    await scan('overview ' + which)
    assert.equal(
      await q('.trial-total strong')
        .innerText()
        .then((s) => s.replace(/\s+/g, '')),
      round.summary.arms.workbench.primary + '/' + round.summary.n,
    )
    for (const metric of [
      'primary',
      'proposed',
      'stable',
      'visible',
      'primary_visible',
      'primary_exact',
      'relevant_change',
      'characterized',
    ]) {
      await page.getByLabel('Comparison metric').selectOption(metric)
      for (const [i, arm] of [
        'workbench',
        which === 'G' ? 'v3' : which === 'F' ? 'v2' : 'v1',
        'literal',
        'mini',
        'aider',
      ].entries()) {
        const value = (await q('.trial-bar b').nth(i).innerText()).replace(/\s+/g, '')
        assert.equal(value, round.summary.arms[arm][metric] + '/' + round.summary.n)
      }
    }
    await page.getByLabel('Comparison metric').selectOption('primary')
    for (const [filter, test] of [
      ['success', (v) => v.reason === 'success'],
      ['change', (v) => v.relevant_change],
      ['post', (v) => v.characterized],
      ['miss', (v) => v.reason !== 'success'],
    ]) {
      await page.getByLabel('Case status').selectOption(filter)
      const matches = round.cases.filter((row) => test(row.arms.workbench))
      assert.deepEqual(
        await q('.trial-row>span:first-child').allInnerTexts(),
        matches.slice(0, 8).map((r) => r.case),
      )
    }
    await page.getByLabel('Case status').selectOption('all')
    const trial =
      round.cases.find((r) => r.arms.workbench.red_green) ??
      round.cases.find((r) => r.arms.workbench.api) ??
      round.cases[0]
    await page.getByLabel('Search repository cases').fill(trial.case)
    await q('.trial-row').click()
    assert.equal(await q('dialog .trial-detail').count(), 5)
    assert.equal(await q('dialog .trial-links a').first().getAttribute('href'), trial.url)
    assert.ok((await q('dialog .trial-links a').last().getAttribute('href')).includes(trial.merge))
    if (trial.arms.workbench.red_green)
      assert.match(await q('dialog .trial-detail').first().innerText(), /fail → pass/)
    await scan('revised case ' + which)
    await page.keyboard.press('Escape')
    await page.getByLabel('Search repository cases').fill('')
    for (const s of await q('.trial-methods summary').all()) await s.click()
    if (which === 'G') {
      const editor = q('.trial-editor')
      assert.match(await editor.innerText(), /12 of these 16 reports/)
      assert.match(await editor.locator('.trial-field').innerText(), /Only 1 of 14 suggestions matched/)
      const pairs = JSON.parse(
        await readFile(join(root, 'benchmarks/assistance/transfer-summary.json'), 'utf8'),
      )
      for (const [i, arm] of ['original', 'rules', 'local'].entries()) {
        const v = pairs.totals[arm]
        assert.deepEqual(await editor.locator('tbody tr').nth(i).locator('td').allTextContents(), [
          v.complete_pairs + ' / ' + pairs.pairs,
          v.exact + ' / ' + v.offered,
          v.overreach + ' / ' + pairs.pairs,
        ])
      }
    } else assert.equal(await q('.trial-editor').count(), 0)
    const current = page.waitForEvent('download')
    await click('Save summary and cases')
    const output = await current
    assert.deepEqual(JSON.parse(await readFile(await output.path(), 'utf8')), round)
    await scan('revised results ' + which)
  }
  await page.getByLabel('Comparison metric').selectOption('overview')
  await click('Dark mode')
  for (const width of [1100, 920, 768, 540, 390, 320]) {
    await page.setViewportSize({ width, height: 840 })
    await scan('open tables ' + width)
  }
  await q('.trial-row').first().click()
  await scan('compact case')
  await context.close()
}
await withBrowser(run, { workbench: live ? 'replay' : 'literal' })
assert.deepEqual(issues, [])
console.log(
  'Verified holdout scores, historical comparisons, per-case evidence, filters, export and ' +
    scans +
    ' accessibility scans.' +
    (live ? ' Live case matched.' : ''),
)
