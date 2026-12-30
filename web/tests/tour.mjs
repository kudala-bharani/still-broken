import { createHash } from 'node:crypto'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { readFile, mkdir } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { AxeBuilder } from '@axe-core/playwright'
import { withBrowser } from './browser.mjs'

await withBrowser(
  async ({ browser, root }) => {
    const context = await browser.newContext({
      offline: true,
      reducedMotion: 'reduce',
      viewport: { width: 1440, height: 952 },
      acceptDownloads: true,
    })
    const page = await context.newPage()
    page.setDefaultTimeout(4200)
    const folder = join(root, '.work', 'tour')
    const issues = []
    let scans = 0
    let downloads = 0
    const widths = new Set()
    await mkdir(folder, { recursive: true })
    const take = async (name) => page.screenshot({ path: join(folder, name + '.png') })
    const get = (id) => page.locator('#' + id)
    const click = async (name) => page.getByRole('button', { name, exact: typeof name === 'string' }).click()
    const scan = async (name) => {
      const result = await new AxeBuilder({ page }).analyze()
      scans++
      for (const problem of result.violations) {
        issues.push([
          name,
          problem.id,
          problem.nodes.slice(0, 2).map((node) => [node.target, node.failureSummary]),
        ])
      }
    }
    const download = async (id) => {
      const stored = page.waitForEvent('download')
      await get(id).click()
      const path = await (await stored).path()
      downloads++
      return path
    }
    const replay = (file) => {
      const result = JSON.parse(
        execFileSync(process.env.PYTHON || 'python3', ['-B', '-m', 'stillbroken', 'replay', file], {
          cwd: root,
          encoding: 'utf8',
        }),
      )
      assert.equal(result.matches, true)
      assert.equal(result.complete, true)
    }
    const checkWidth = async (width, state) => {
      widths.add(width)
      const overflow = await page.evaluate(() =>
        [
          ...document.querySelectorAll(
            'h1,header,nav,.hero,.case-panel,main,button,th,td,body,.lab,section,aside,#walkthrough pre,.step-pair,.step-header',
          ),
        ]
          .filter((e) => e.clientWidth > 0 && e.scrollWidth - e.clientWidth > 2)
          .map((e) => [e.tagName, e.className, e.scrollWidth - e.clientWidth]),
      )
      if (overflow.length) issues.push({ width, state, overflow })
    }
    page.on('pageerror', (error) => issues.push(error.message))
    page.on('request', (req) => {
      if (/^https?:/i.test(req.url())) issues.push(req.url())
    })
    try {
      await page.goto(pathToFileURL(join(root, 'dist', 'Still Broken - Interactive.html')).href)
      await page.evaluate(() => document.fonts.ready)
      await take('desktop')
      assert.equal(await get('recommendation').innerText(), 'Verified on 1.9.1')
      assert.match(await get('actual').innerText(), /TypeError/)
      assert.equal(await get('matrix').locator('button').count(), 20)
      await scan('Desktop')
      assert.equal(await get('lab-before').innerText(), "[('', 'extra')]")
      assert.equal(await get('lab-after').innerText(), '[]')
      assert.equal(
        await get('lab-credit').locator('a').first().getAttribute('href'),
        'https://github.com/marshmallow-code/marshmallow/issues/2869',
      )
      await get('lab-trace').click()
      assert.match(await get('contents').innerText(), /Two AI reviewers/)
      await page.keyboard.press('Escape')
      await get('lab-inspect').click()
      const python = await readFile(await download('lab-download'), 'utf8')
      assert.match(python, /OneOf/)
      await page.keyboard.press('Escape')
      const featuredProof = JSON.parse(await readFile(await download('lab-receipt'), 'utf8'))
      const ledger = JSON.parse(await readFile(join(root, 'benchmarks/repository/replays.json'), 'utf8'))
      assert.deepEqual(featuredProof, ledger.items.find((entry) => entry.case === 'E11').receipt)
      assert.equal(createHash('sha256').update(python).digest('hex'), featuredProof.test_sha256)
      await click('Night shift')
      assert.equal(await get('lab-before').innerText(), '0')
      assert.equal(await get('lab-after').innerText(), '225')
      await get('lab-trace').click()
      assert.match(await get('contents').innerText(), /local model call/)
      await page.keyboard.press('Escape')
      await get('lab-inspect').click()
      assert.match(await get('contents').innerText(), /assertEqual/)
      const exported = await readFile(await download('lab-download'), 'utf8')
      assert.match(exported, /billable/)
      await page.keyboard.press('Escape')
      const receipt = JSON.parse(await readFile(await download('lab-receipt'), 'utf8'))
      assert.deepEqual(
        receipt.snapshots.map((s) => s.test),
        ['fail', 'pass'],
      )
      await click('Midnight')
      assert.equal(await get('lab-after').innerText(), '30')
      await click('Wrong total')
      assert.match(await get('lab-last').innerText(), /failed/i)
      await click('Too vague')
      assert.ok(await get('lab-outcomes').isHidden())
      assert.match(await get('lab-verdict').innerText(), /Nothing ran/)
      await click('Night shift')
      const control = JSON.parse(await readFile(join(root, 'benchmarks/repository/public.json'), 'utf8'))
      for (const group of ['D', 'E', 'F', 'G']) {
        const data = JSON.parse(
          await readFile(join(root, 'benchmarks', 'followup', group, 'public.json'), 'utf8'),
        )
        await page.locator('[data-cohort="' + group + '"]').click()
        assert.equal(await get('lab-arms').locator('strong').count(), 5)
        assert.equal(
          await get('lab-arms').locator('strong').first().innerText(),
          data.summary.arms.workbench.primary + ' / ' + data.summary.n,
        )
        assert.match(await get('lab-question').innerText(), /Predicted/)
        const row = get('lab-arms').locator('tbody tr').first()
        assert.deepEqual(await row.locator('td').allTextContents(), [
          String(data.summary.arms.workbench.proposed),
          String(data.summary.arms.workbench.visible),
          data.summary.arms.workbench.primary + ' / ' + data.summary.n,
        ])
      }
      for (const group of ['C', 'B', 'A']) {
        await page.locator('[data-cohort="' + group + '"]').click()
        const value = control.groups[group]
        assert.equal(
          await get('lab-arms').locator('strong').first().innerText(),
          value.arms.workbench.primary + ' / ' + value.n,
        )
      }
      await click('Filter only')
      assert.equal(await get('recommendation').innerText(), 'Verified on 1.8.0')
      await click('Both')
      await get('target').selectOption('3.10')
      assert.equal(await get('recommendation').innerText(), 'No eligible upgrade verified')
      await click('Update only')
      assert.equal(await get('matrix').locator('button').count(), 10)
      await click('Update a list, 1.9.1, pass')
      assert.match(await get('actual').innerText(), /Expected \['c'\]/)
      const saved = await download('save')
      const decoded = JSON.parse(await readFile(saved, 'utf8'))
      assert.equal(decoded.matrix.params.operations, 'update')
      assert.equal(decoded.decision.target_python, '3.10')
      replay(saved)
      await get('inspect').click()
      await page.getByRole('dialog').waitFor()
      assert.match(await get('contents').innerText(), /print\(named_field/)
      await scan('Check detail')
      await click('Close')
      await get('target').selectOption('3.12')
      await click('Both')
      await click('Update a list, 1.8.0, fail')
      const scroll = async (id) => get(id).evaluate((el) => el.scrollIntoView())
      const groupButtons = page.locator('[data-prediction]')
      const samples = await groupButtons.evaluateAll((nodes) => nodes.map((n) => n.dataset.prediction))
      assert.deepEqual(samples, [...'GHIJKLMNO'])
      assert.equal(await get('draft-choice').inputValue(), 'G02')
      await scroll('drafting')
      await take('new-reader')
      for (const key of samples) {
        await page.locator('[data-prediction="' + key + '"]').click()
        const dir = join(root, 'benchmarks', 'grounding')
        const current = 'KLMNO'.includes(key)
        const path = key === 'O' ? key : join(current ? 'revised' : 'claims', key)
        const study = JSON.parse(await readFile(join(dir, path, 'summary.json'), 'utf8'))
        const planner = current ? 'repo-v10' : 'repo-v9'
        const results = study.arms[planner]
        const drafts = JSON.parse(await readFile(join(dir, 'drafts', key, 'verified.json'), 'utf8'))
        assert.equal(await get('draft-choice').locator('option').count(), study.reports)
        assert.equal(
          await get('draft-rows').locator('strong').last().innerText(),
          results.success + ' / ' + study.reports,
        )
        const bundle = JSON.parse(await readFile(await download('draft-export'), 'utf8'))
        assert.deepEqual(bundle.summary, results)
        assert.equal(bundle.planner, planner)
        assert.equal(bundle.literal, study.arms['without-model'].success)
        assert.deepEqual(bundle.model_pair, study.paired['without-model'])
        const intake = JSON.parse(await readFile(join(dir, 'selection', key, 'manifest.json'), 'utf8'))
        assert.equal(bundle.selection.selected, study.reports)
        assert.equal(bundle.selection.target, intake.target)
        assert.equal(bundle.selection.shortfall + study.reports, intake.target)
        assert.deepEqual(
          bundle.cards.map((c) => c.url),
          intake.rows.map((r) => r.url),
        )
        const predictions = JSON.parse(await readFile(join(dir, path, 'records.json'), 'utf8'))
        assert.equal(bundle.cards.length, study.reports)
        assert.equal(bundle.phase, key === 'O' ? 'unseen' : key === 'N' ? 'secondary' : 'development')
        const { reasons } = JSON.parse(await readFile(join(dir, 'diagnostics.json'), 'utf8'))
        const earlier = JSON.parse(await readFile(join(dir, 'setup', 'original-reader.json'), 'utf8'))
        for (const card of bundle.cards) {
          assert.deepEqual(card.reasons, reasons[card.decision.receipt])
          await get('draft-choice').selectOption(card.case)
          const control = predictions.find((r) => r.case === card.case && r.arm === 'without-model')
          assert.deepEqual(card.without_model, control)
          assert.deepEqual(
            card.decision,
            predictions.find((r) => r.case === card.case && r.arm === planner),
          )
          assert.equal(control.turns, 0)
          const outcomes = get('mode-outcomes').locator('div')
          assert.deepEqual(
            await outcomes.evaluateAll((nodes) => nodes.map((n) => n.dataset.stage)),
            card.stages,
          )
          for (const [i, arm] of [planner, 'without-model'].entries()) {
            assert.equal(
              ['narrow', 'full'].includes(card.stages[i]),
              study.arms[arm].success_ids.includes(card.case),
            )
            assert.ok((await outcomes.nth(i).locator('dd').first().textContent()).length)
          }
          assert.equal(await get('draft-original').isVisible(), key === 'G')
          assert.deepEqual(card.original, earlier[card.case])
          assert.equal(await get('draft-origin').textContent(), earlier[card.case]?.explanation || '')
          if (card.case === 'G02') {
            await get('draft-model').locator('summary').click()
            assert.match(await get('model-difference').innerText(), /Same verified file/)
            assert.deepEqual(card.stages, ['full', 'full'])
            assert.equal(control.artifact, card.decision.artifact)
            await get('mode-examples').locator('a').first().click()
            assert.equal(await get('draft-choice').inputValue(), 'G01')
            assert.match(await get('model-difference').innerText(), /only with the model/)
            assert.match(await get('mode-outcomes').innerText(), /No call proposed/)
            await scroll('draft-groups')
            await take('model-comparison')
            await scan('with and without the model')
            await get('draft-model').locator('summary').click()
            await get('draft-choice').selectOption('G02')
            await get('draft-original').locator('summary').click()
            assert.match(await get('draft-origin').innerText(), /right translation/)
            await scan('missing result diagnosis')
            await get('draft-original').locator('summary').click()
          }
          const draft = drafts.find((r) => r.case === card.case)
          assert.equal(await get('draft-proof').isVisible(), !!draft)
          assert.equal(await get('draft-upstream').isVisible(), !!draft)
          assert.equal(await get('draft-report').getAttribute('href'), card.url)
          assert.equal(await get('draft-anchor').getAttribute('href'), '#case-' + card.case)
          const help = (key === 'G' && !draft) || card.case === 'K08'
          assert.equal(await get('draft-assisted').isVisible(), help)
          if (help) {
            assert.deepEqual(card.reasons, ['import', 'import'])
            const raw = JSON.parse(await readFile(join(dir, 'drafts', 'assisted.json'), 'utf8'))[card.case]
            assert.deepEqual(card.followup, raw)
            for (const stage of ['first', 'assisted']) {
              const attempt = raw[stage]
              const initial = stage === 'first'
              await get(initial ? 'assist-first' : 'assist-replay').click()
              assert.equal(await get('draft-assisted').getAttribute('data-stage'), stage)
              assert.equal(
                await get('draft-anchor').getAttribute('href'),
                '#case-' + card.case + (initial ? '' : '-assisted'),
              )
              assert.equal(await get('assist-call').textContent(), attempt.call)
              assert.equal(
                await get('assist-before').textContent(),
                initial ? 'Package import failed' : attempt.before,
              )
              assert.equal(await get('assist-after').textContent(), attempt.expected)
              const detail = await get('assist-detail').innerText()
              if (initial) assert.match(detail, /could not run/)
              else assert.equal(detail, raw.detail)
              await get('assist-inspect').click()
              assert.ok((await get('contents').textContent()).includes(attempt.test.source))
              await click('Close')
              assert.equal(await readFile(await download('assist-test'), 'utf8'), attempt.test.source)
              assert.equal(await readFile(await download('assist-receipt'), 'utf8'), attempt.receipt)
            }
            await scan('Assisted replay ' + card.case)
          }
          if (!draft) continue
          assert.equal(await get('draft-call').textContent(), draft.call)
          assert.equal(await get('draft-want').textContent(), draft.expected)
          assert.equal(await get('draft-was').textContent(), draft.before)
          assert.deepEqual(card.draft, draft)
        }
      }
      await get('draft-diagnosis').click()
      assert.equal(await get('draft-choice').inputValue(), 'G15')
      assert.match(await get('assist-detail').innerText(), /105 commits/)
      assert.match(await get('assist-state').innerText(), /excluded from score/)
      await scroll('drafting')
      await take('earlier-revision')
      await page.locator('[data-prediction="J"]').click()
      await get('draft-choice').selectOption('J01')
      const example = JSON.parse(
        await readFile(join(root, 'benchmarks', 'grounding', 'drafts', 'J', 'verified.json'), 'utf8'),
      )[0]
      await get('draft-inspect').click()
      assert.equal(await get('contents').locator('pre').first().textContent(), example.test.source)
      await scan('Generated regression test')
      await click('Close')
      assert.equal(await readFile(await download('draft-test'), 'utf8'), example.test.source)
      assert.equal(await readFile(await download('draft-receipt'), 'utf8'), example.receipt)
      await get('draft-choice').selectOption('J02')
      assert.match(await get('draft-explain').innerText(), /Source unavailable/)
      await get('draft-choice').selectOption('J06')
      await scan('Narrow property')
      await checkWidth(1440, 'new proof')
      await page.locator('[data-prediction="G"]').click()
      await scroll('model')
      await take('ranking')
      const best = () => get('bars').locator('.match').first().innerText()
      assert.match(await best(), /Needs more detail/)
      const initial = await get('report').inputValue()
      assert.match(await get('insight').innerText(), /Which API call or option failed/)
      assert.equal(await get('walkthrough').isVisible(), false)
      await click('Preview #3130')
      assert.match(await get('contents').innerText(), /--number.*flag_value=1/)
      await page.keyboard.press('Escape')
      assert.equal(await get('report').inputValue(), initial)
      await get('include').press('Enter')
      const combined = await get('report').inputValue()
      assert.match(combined, /Linked report #3130/)
      assert.match(await best(), /Option without an explicit value/)
      assert.equal(await get('step-title').evaluate((e) => e === document.activeElement), true)
      assert.match(await get('step-source').innerText(), /Recorded plan.*Local classifier/)
      assert.match(await get('declaration').innerText(), /--number.*flag_value=1/)
      assert.deepEqual(await get('checks').locator('code').allTextContents(), ['1', '0', '77'])
      assert.equal(await get('recording').isVisible(), false)
      await take('click-plan')
      await scan('Recorded plan')
      await click('View Python test')
      const preview = await get('contents').locator('pre').textContent()
      assert.match(preview, /def test_symptom_bare/)
      await page.keyboard.press('Escape')
      await click('Show recorded results')
      await take('click-results')
      await scan('Recorded results')
      assert.equal(await get('step-title').innerText(), 'Verified on 8.3.2')
      assert.match(await get('step-source').innerText(), /Recorded on Python/)
      assert.equal(await get('click-results').locator('tbody tr').count(), 5)
      assert.equal(await get('click-results').locator('td .fail').count(), 2)
      assert.match(await get('reported-error').innerText(), /8.3.1.*--number.*requires an argument/)
      const draft = await get('reply').inputValue()
      assert.match(draft, /Could you try 8\.3\.2/)
      const edited = 'Private reply edit <b>saved as text</b>'
      await get('reply').fill(edited)
      assert.equal(await readFile(await download('save-reply'), 'utf8'), edited)
      const clickExport = await download('save-click')
      const evidence = JSON.parse(await readFile(clickExport, 'utf8'))
      assert.equal(evidence.decision.reported, '8.3.1')
      assert.equal(evidence.decision.candidate, '8.3.2')
      assert.deepEqual(evidence.matrix.params, { name: 'number', kind: 'integer' })
      assert.equal(evidence.draft, draft)
      assert.equal(evidence.test.trim(), preview)
      assert.equal(await readFile(await download('save-click-test'), 'utf8'), evidence.test)
      replay(clickExport)
      await click('Back to plan')
      await click('Show recorded results')
      assert.equal(await get('reply').inputValue(), edited)
      await click('Reset draft')
      assert.equal(await get('reply').inputValue(), draft)
      await get('report').fill(combined + ' ')
      assert.match(await best(), /Option without an explicit value/)
      assert.equal(await get('walkthrough').isVisible(), false)
      assert.equal(await get('context-actions').isVisible(), false)
      await get('report').fill(combined)
      assert.equal(await get('review-plan').isVisible(), true)
      assert.equal(await get('recording').isVisible(), false)
      await click('Remove #3130')
      assert.equal(await get('report').inputValue(), initial)
      assert.match(await best(), /Needs more detail/)
      await click('Click flag')
      assert.match(await best(), /Boolean flag/)
      await click('Known miss')
      assert.match(await get('insight').innerText(), /false match/)
      await get('report').fill('')
      assert.equal(await get('bars').locator('.match').count(), 0)
      await get('report').fill('Click FloatRange with clamp=True returns an int when above the upper bound.')
      assert.match(await best(), /FloatRange/)
      await click('Missing detail')
      await scroll('evaluation')
      await take('evaluation')
      assert.equal(await get('hazard').locator('strong').innerText(), '5 of 19')
      assert.match(await get('case-quote').innerText(), /Saving it as JSON/)
      await click(/Without pair model/)
      assert.equal(await get('hazard').locator('strong').innerText(), '6 of 20')
      await click(/Evidence check/)
      assert.equal(await get('hazard').locator('strong').innerText(), '16 of 28')
      await click('Missed by all five')
      assert.match(await get('case-quote').innerText(), /--audit/)
      await click(/Try in the classifier/)
      assert.match(await get('report').inputValue(), /--audit/)
      await click('Missing detail')
      await click('Caught by the model')
      await scan('Challenge case')
      const challenge = JSON.parse(await readFile(await download('dataset'), 'utf8'))
      assert.equal(challenge.cases.length, 90)
      assert.equal(challenge.records.length, 52)
      await click('Earlier study · 60')
      assert.equal(await get('hazard').locator('strong').innerText(), '3 of 15')
      await click(/Local classifier/)
      assert.equal(await get('hazard').locator('strong').innerText(), '6 of 18')
      await click(/Keyword rules/)
      assert.equal(await get('hazard').locator('strong').innerText(), '2 of 13')
      for (const [key, property] of [
        ['dataset', 'cases'],
        ['audit', 'plans'],
      ]) {
        assert.ok(JSON.parse(await readFile(await download(key), 'utf8'))[property].length > 0)
      }
      await click('New challenge · 90')
      await get('exercise').locator('summary').click()
      assert.equal(await get('pair-result').isVisible(), false)
      assert.match(await get('expression').innerText(), /strip\(\)/)
      await click('Both reports')
      assert.match(await get('pair-feedback').innerText(), /^Only A/)
      await click('Only A')
      assert.match(await get('pair-feedback').innerText(), /^Correct/)
      assert.match(await get('pair-lesson').innerText(), /6 of 14 to 0 of 9/)
      assert.match(await get('field-lesson').innerText(), /new GitHub issues/)
      await scroll('exercise')
      await scan('Paired report review')
      await take('pair-review')
      const audit = JSON.parse(await readFile(await download('pair-download'), 'utf8'))
      assert.deepEqual(audit.detects, [true, false])
      assert.equal(audit.current.pairs.after.upgrades, 9)
      assert.equal(audit.current.pairs.paired.correct_kept, 8)
      assert.equal(audit.measurements.releases.p18['8.2.0'].raw_output, '')
      assert.equal(audit.reports.length, 30)
      assert.equal(audit.results.runs.length, 79)
      await get('repairs').locator('summary').click()
      await scroll('repairs')
      await scan('All six recommendations')
      await take('recheck')
      assert.equal(await get('repair-choices').locator('button').count(), 6)
      assert.match(await get('repair-overview').innerText(), /6 of 14 to 0 of 9/)
      assert.match(await get('repair-field').innerText(), /240 new GitHub reports/)
      const changed = audit.results.rows.filter((r) => r.kind && r.editor.candidate && !r.editor.exact)
      assert.equal(changed.length, 6)
      for (const { id, editor } of changed) {
        const choice = page.locator('[data-repair="' + id + '"]')
        await choice.click()
        assert.equal(await choice.getAttribute('aria-pressed'), 'true')
        const [pair, side] = id.split('-')
        assert.equal(
          await get('repair-report').textContent(),
          audit.reports.find((row) => row.id === pair)[side],
        )
        assert.ok((await get('repair-original').innerText()).endsWith(editor.candidate))
        const current = audit.current.rows.find((row) => row.id === id)
        if (current.candidate) {
          assert.equal(id, 'p16-clear')
          assert.equal(await get('repair-decision').innerText(), '8.2.0 → 8.2.1')
          assert.match(await get('repair-question').innerText(), /exit code 4/)
        } else {
          assert.equal(await get('repair-decision').innerText(), 'Ask for details')
          assert.equal(await get('repair-question').innerText(), current.question)
        }
      }
      assert.deepEqual(JSON.parse(await readFile(await download('repair-save'), 'utf8')), audit)
      await page.locator('[data-repair="p21-ambiguous"]').click()
      await scroll('examples')
      await take('examples')
      await scan('Recorded examples and sample counts')
      assert.equal(await get('sample-choose').locator('button').count(), 5)
      assert.equal(await get('sample-periods').locator('button').count(), 3)
      assert.match(await get('sample-readout').innerText(), /TypeError/)
      assert.match(await get('sample-source').getAttribute('href'), /markdown\/issues\/1712$/)
      const exampleReceipt = await readFile(await download('sample-save'), 'utf8')
      const rec = JSON.parse(exampleReceipt)
      assert.equal(rec.package, 'markdown')
      assert.equal(rec.releases.length, 16)
      assert.ok(!('report' in rec))
      const measured = JSON.parse(
        execFileSync(process.env.PYTHON || 'python3', ['-EsBS', '-m', 'stillbroken.lab', 'replay'], {
          cwd: root,
          encoding: 'utf8',
          input: exampleReceipt,
        }),
      )
      assert.ok(measured.comparison.matches)
      await get('sample-periods').locator('button').last().click()
      assert.match(await get('sample-readout').innerText(), /<h1/)
      assert.equal(await get('sample-readout').locator('h1').count(), 0)
      for (const [pkg, n] of Object.entries({
        'jsonpath-ng': 17,
        click: 28,
        pydash: 7,
        'python-dateutil': 9,
        markdown: 16,
      })) {
        await get('sample-choose')
          .locator('[data-key="' + pkg + '"]')
          .click()
        assert.equal(
          await get('sample-count')
            .innerText()
            .then((t) => t.toLowerCase()),
          n + ' releases',
        )
        assert.equal(await get('sample-source').isVisible(), pkg !== 'python-dateutil')
        if (pkg === 'python-dateutil') assert.match(await get('sample-readout').innerText(), /2024-03-02/)
      }
      const record = JSON.parse(await readFile(await download('sample-evidence'), 'utf8'))
      const locked = JSON.parse(
        await readFile(join(root, 'benchmarks/coverage-replication-card.json'), 'utf8'),
      )
      assert.deepEqual(record, locked)
      assert.match(await get('sample-recent').innerText(), /24 of 125 slots.+symptom in 3 reports/)
      await page.locator('.sample-followups summary').click()
      const assertions = JSON.parse(await readFile(await download('sample-tests'), 'utf8'))
      assert.deepEqual(
        assertions,
        JSON.parse(await readFile(join(root, 'benchmarks/coverage-upstream.json'), 'utf8')),
      )
      assert.match(
        await get('sample-upstream').innerText(),
        /21 proposals.+5 used.+15 releases.+3\.11\.3 raised/,
      )
      const additional = JSON.parse(await readFile(await download('sample-additional'), 'utf8'))
      assert.deepEqual(
        additional,
        JSON.parse(await readFile(join(root, 'benchmarks/coverage-followups-card.json'), 'utf8')),
      )
      assert.match(
        await get('sample-archive').innerText(),
        /120 further unseen.+10 reported symptoms.+17 with 26/,
      )
      assert.match(await get('sample-fallback').innerText(), /168 had no proposed check.+47 of 76.+13 direct/)
      await scan('follow-up experiments')
      for (const [id, c] of Object.entries(record.cohorts)) {
        if (!c.fresh) continue
        const choice = get('sample-studies').locator('[data-key="' + id + '"]')
        await choice.click()
        assert.ok((await choice.innerText()).includes(c.score.combined + ' / ' + c.score.total))
        assert.ok(
          (await get('sample-score').innerText()).includes('in ' + c.score.symptom_observed + ' cases'),
        )
      }
      await get('sample-studies').locator('[data-key="commands"]').click()
      await scroll('patch')
      await take('patch')
      assert.equal(await get('tally').innerText(), '6 of 6 passed')
      await get('extra').check()
      assert.equal(await get('tally').innerText(), '6 of 7 passed')
      assert.match(await get('patch-rows').innerText(), /'c': 1/)
      await scan('Added mapping control')
      await take('patch-with-control')
      await click(/Use the guard from/)
      assert.equal(await get('tally').innerText(), '7 of 7 passed')
      assert.match(await get('patch-rows').innerText(), /'c': 2/)
      await click(/Skip all updates/)
      assert.equal(await get('tally').innerText(), '5 of 7 passed')
      await click(/Bypass the guard/)
      assert.equal(await get('tally').innerText(), '5 of 7 passed')
      await click(/Unchanged 1.9.1/)
      assert.equal(await get('tally').innerText(), '7 of 7 passed')
      await click(/Require a dict/)
      assert.equal(JSON.parse(await readFile(await download('study'), 'utf8')).variants.length, 6)
      const regression = await readFile(await download('extended'), 'utf8')
      assert.ok(regression.includes('UserDict'))
      assert.equal((regression.match(/def test_/g) || []).length, 7)
      await get('patch').locator('summary').click()
      assert.match(await get('state-result').innerText(), /7\/8.*8\/8/)
      assert.equal(
        ((await readFile(await download('state-test'), 'utf8')).match(/def test_/g) || []).length,
        8,
      )
      await get('patch').locator('summary').click()
      await scroll('search')
      await take('test-search')
      const files = get('test-files')
      assert.match(await files.innerText(), /test_shell_completion/)
      await files.locator('summary').first().click()
      assert.match(await files.innerText(), /test_hidden_group/)
      await scan('Additional file matches')
      await files.locator('summary').first().click()
      assert.match(
        await files.locator('a').first().getAttribute('href'),
        /^https:\/\/github\.com\/pallets\/click\/blob\/[a-f0-9]{40}\/tests\/test_basic\.py#L\d+-L\d+$/,
      )
      assert.match(await get('hit-rates').innerText(), /56 \/ 80/)
      await click('Click · 49 issues')
      assert.match(await get('rank-note').innerText(), /7 of 49/)
      assert.match(await get('hit-rates').innerText(), /40 \/ 49/)
      const studies = JSON.parse(await readFile(await download('save-search'), 'utf8'))
      assert.equal(studies.pytest.rows.length, 80)
      assert.equal(studies.click.rows.length, 49)
      await click('Semantic')
      assert.equal(await files.locator('li').count(), 3)
      await click('Hybrid')
      assert.match(await files.innerText(), /Test ranks/)
      await click('Regex filters')
      assert.equal(await get('library').inputValue(), 'jsonpath-ng')
      await click('Keyword')
      assert.match(await files.innerText(), /regular_expression/)
      await click('Rounding')
      assert.match(await files.innerText(), /test_round_/)
      await get('query').fill('   ')
      await get('found').filter({ hasText: 'Describe the problem' }).waitFor()
      assert.equal(await files.locator('li').count(), 0)
      await get('query').fill('<img src=x onerror=alert(1)> Rounding decimals to a given precision.')
      await files.locator('li').first().waitFor()
      assert.equal(await files.locator('img').count(), 0)
      await get('use-report').click()
      assert.equal(await get('query').inputValue(), await get('report').inputValue())
      await get('library').selectOption('click')
      await get('query').fill('tests/test_shell_completion.py::test_add_completion_class')
      await get('approach').filter({ hasText: 'exact test name' }).waitFor()
      assert.equal(await files.locator('li').count(), 1)
      assert.match(await files.innerText(), /test_add_completion_class/)
      await click('Shell completion')
      await scan('Three search methods')
      await click('pytest · 80 issues')
      await get('hit-rates').evaluate((el) => el.scrollIntoView({ block: 'center' }))
      await take('file-study')
      await scroll('workbench')
      await take('workbench')
      await get('enlarge').click()
      await get('contents').locator('img').waitFor()
      await page.keyboard.press('Escape')
      await get('credits').click()
      assert.match(await get('contents').innerText(), /SIL OPEN FONT LICENSE/)
      assert.match(await get('contents').innerText(), /Potion embedding model/)
      assert.match(await get('contents').innerText(), /Upstream test index notices/)
      await page.keyboard.press('Escape')
      for (const width of [1440, 1280, 1024, 921, 920, 768, 711, 672, 495, 390, 360, 320]) {
        await page.setViewportSize({ width, height: width < 500 ? 844 : 840 })
        await page.evaluate(() => window.scrollTo(0, 0))
        await checkWidth(width, 'default')
        if ([1280, 921, 390, 320].includes(width)) await take('view-' + width)
        if (width === 390 || width === 320) {
          await get('matrix').evaluate((el) => el.scrollIntoView({ block: 'center' }))
          await take('matrix-' + width)
          await scroll('draft-rows')
          await take('new-reader-' + width)
          await page.locator('[data-prediction="H"]').click()
          await get('draft-choice').selectOption('H06')
          await get('draft-model').locator('summary').click()
          await checkWidth(width, 'long prediction with baseline')
          await get('draft-model').locator('summary').click()
          await get('draft-diagnosis').click()
          await checkWidth(width, 'earlier revision and caveat')
          await get('assist-first').click()
          await checkWidth(width, 'blocked first attempt')
          await get('assist-replay').click()
          await scroll('draft-assisted')
          await take('assisted-' + width)
          if (width === 320) await scan('Assisted replay on a narrow screen')
          await page.locator('[data-prediction="G"]').click()
          await scroll('model')
          await take('model-' + width)
          await scroll('evaluation')
          await take('results-' + width)
          await scroll('exercise')
          await take('pair-' + width)
          await scroll('repairs')
          await take('repairs-' + width)
          await scroll('examples')
          await take('examples-' + width)
          await scroll('patch')
          await take('patch-' + width)
          await scroll('search')
          await take('test-search-' + width)
          await get('hit-rates').evaluate((el) => el.scrollIntoView({ block: 'center' }))
          await take('file-study-' + width)
          await scan('Phone ' + width)
        }
        await get('include').click()
        await checkWidth(width, 'review')
        const capture = async (name) => {
          if ([1280, 921, 390, 320].includes(width)) {
            await get('walkthrough').screenshot({ path: join(folder, name + '-' + width + '.png') })
          }
        }
        await capture('click-plan')
        await get('reveal').click()
        await checkWidth(width, 'results')
        const heading = await get('step-title').boundingBox()
        assert.ok(
          heading.y >= 0 && heading.y + heading.height <= page.viewportSize().height,
          'Result heading at ' + width,
        )
        assert.ok(
          await get('reply').evaluate((el) => el.scrollHeight <= el.clientHeight + 1),
          'Full draft at ' + width,
        )
        if (width === 320) await scan('Phone results')
        await capture('click-results')
        await click('Missing detail')
      }
      // Test a real file reload and same-document navigation. Unknown ids
      // and impossible assisted variants must never pick a different case.
      const base = pathToFileURL(join(root, 'dist', 'Still Broken - Interactive.html')).href
      const linked = async (id, suffix = '') => {
        const url = base + '#case-' + id + suffix
        await page.goto(url)
        await page.waitForFunction((target) => document.getElementById('draft-anchor').href === target, url)
        assert.equal(await get('draft-choice').inputValue(), id)
        const box = await get('draft-choice').boundingBox()
        assert.ok(box.y >= 0 && box.y + box.height <= page.viewportSize().height)
      }
      await page.setViewportSize({ width: 1440, height: 952 })
      await get('model-example').click()
      await page.waitForURL(base + '#case-O16')
      assert.equal(await get('draft-choice').inputValue(), 'O16')
      assert.ok(await get('mode-outcomes').isVisible())
      assert.match(await get('model-example-detail').innerText(), /instead should be/)
      await take('ai-contrast')
      await get('mode-examples')
        .getByRole('link', { name: /Same test without AI/ })
        .click()
      await page.waitForURL(base + '#case-O03')
      assert.match(await get('model-difference').innerText(), /Same verified file/)
      assert.match(await get('model-example-detail').innerText(), /version strings/)
      await page.goto('about:blank')
      await linked('G15', '-assisted')
      assert.equal(await get('draft-assisted').getAttribute('data-stage'), 'assisted')
      await get('assist-first').click()
      await get('draft-anchor').click()
      await page.waitForURL(base + '#case-G15')
      assert.equal(await get('draft-assisted').getAttribute('data-stage'), 'first')
      await get('draft-choice').selectOption('G02')
      await get('draft-anchor').click()
      await page.waitForURL(base + '#case-G02')
      await get('draft-anchor').click()
      await page.setViewportSize({ width: 1440, height: 952 })
      await linked('J02')
      assert.match(await get('draft-explain').textContent(), /Source unavailable/)
      await page.goto(base + '#case-G02-assisted')
      await page.goto(base + '#case-G99')
      assert.equal(await get('draft-choice').inputValue(), 'J02')
      assert.equal(issues.length, 0, JSON.stringify(issues, null, 2))
      console.log(
        `✓ Offline file, ${widths.size} responsive widths, ${scans} accessibility scans, classifier, per-case model comparison, offline case links, linked Click investigation, draft edits, release scenarios, both planning studies, paired review, six corrections, mutation analysis, live test search, 5 recorded package examples, ${downloads} downloads and 3 fresh Python replays`,
      )
    } finally {
      if (issues.length) console.log('Issues', JSON.stringify(issues).slice(0, 2200))
      await context.close()
    }
  },
  { standalone: true },
)
