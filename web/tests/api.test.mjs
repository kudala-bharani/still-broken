import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  api,
  chooseTest,
  disputed,
  draftFor,
  getSelection,
  markdown,
  pythonHints,
  refreshed,
  replayPreview,
  runTitle,
  scopedRun,
  selectionFor,
  testLabel,
} from '../src/api.ts'

const probe = { id: 'click-typed-flag', package: 'click', label: 'Typed flags', releases: ['8.1.8', '8.2.1'] }
const studio = {
  python: '3.12.14',
  targets: ['3.10', '3.11', '3.12'],
  catalog: [probe],
  packages: { click: ['8.1.8', '8.2.0', '8.2.1'].map((version) => ({ version })) },
}
const plan = { probe_id: probe.id, reported_version: '8.2.0', params: { name: 'foo', typed: true } }
const run = {
  report: { title: '', body: 'My flag stays False\nMore about my private code' },
  evidence: {
    schema: 1,
    fingerprint: '0'.repeat(64),
    created_at: '2026-12-01',
    decision: {
      reported: '8.2.0',
      target_python: '3.11',
      heading: 'Observed',
      detail: 'Reported version failed.',
      action: 'Review',
      warnings: [],
    },
    matrix: {
      package: probe.package,
      probe_id: plan.probe_id,
      label: probe.label,
      python: studio.python,
      params: plan.params,
      repeats: 3,
      releases: [
        {
          version: '8.2.0',
          status: 'fail',
          url: 'https://pypi.org/project/click/8.2.0/',
          checks: [
            { label: 'Pass --foo', expected: 'True', observed: 'False', status: 'fail' },
            { label: 'Omit --foo', expected: 'False', observed: 'False', status: 'pass' },
          ],
        },
      ],
    },
  },
}

test('preserves pinned order and includes a known reported release', () => {
  const pick = selectionFor(plan, studio)
  assert.deepEqual(pick.versions, ['8.1.8', '8.2.0', '8.2.1'])
  assert.equal(pick.target_python, '3.12')
  assert.equal(pick.reported, '8.2.0')
  assert.deepEqual(probe.releases, ['8.1.8', '8.2.1'])
})
test('does not attempt to download an unknown release or invent a fallback test', () => {
  const pick = selectionFor({ ...plan, reported_version: '9.0.0' }, studio)
  assert.deepEqual(pick.versions, probe.releases)
  assert.equal(pick.reported, '9.0.0')
  assert.throws(() => selectionFor({ ...plan, probe_id: null }, studio), /Choose/)
})
test('rerun sends the reviewed plan and target only', () => {
  assert.deepEqual(getSelection(run), {
    probe_id: probe.id,
    params: plan.params,
    reported: '8.2.0',
    target_python: '3.11',
    versions: ['8.2.0'],
  })
})
test('report export uses a catalog title, never text from the source', () => {
  assert.equal(runTitle(run), 'My flag stays False')
  assert.equal(runTitle({ ...run, report: { title: '', body: '' } }), probe.label)
  const md = markdown(run)
  assert.match(md, /^# click · Typed flags/)
  assert.doesNotMatch(md, /My flag stays False|private header/)
  assert.doesNotMatch(markdown({ ...run, report: { title: 'private header', body: '' } }), /private header/)
  assert.match(md, /8.2.0 \| fail \| 1\/2/)
  assert.match(md, /Pass --foo/)
  assert.match(md, /fingerprint 0{64}/)
  assert.doesNotMatch(md, /private code/)
})
test('local preview ignores untrusted descriptions and checks case ID, versions and format', () => {
  const raw = JSON.stringify({ ...run.evidence, matrix: { ...run.evidence.matrix, label: 'Unsafe title' } })
  const shown = replayPreview(raw, studio)
  assert.equal(shown.probe.label, probe.label)
  assert.equal(shown.count, 1)
  assert.equal(shown.raw, raw)
  for (const bad of [
    'not json',
    'null',
    '{}',
    raw.replace('8.2.0","status', '9.9.9","status'),
    raw.replace(probe.id, 'other'),
  ]) {
    assert.throws(() => replayPreview(bad, studio))
  }
})
test('configured inference requires an explicit per-request opt-in', async (t) => {
  const requests = []
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push({ path, options })
    return Response.json({})
  })
  await api.plan(run.report, 'llm')
  await api.plan(run.report, 'llm', true)
  assert.deepEqual(
    requests.map((x) => JSON.parse(x.options.body).provider_consent),
    [false, true],
  )
  assert.ok(requests.every((x) => x.path === '/api/plan'))
})
test('replay transmits the original JSON for duplicate detection by the server', async (t) => {
  const raw = '{"schema":1, "schema":2}'
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(path, '/api/replay')
    assert.equal(options.body, raw)
    return Response.json({ error: 'Duplicate JSON fields.' }, { status: 400 })
  })
  await assert.rejects(api.replay(raw), /Duplicate JSON fields/)
})

test('the primary Python target is a hint, conflicting or unknown versions need review', () => {
  const report = {
    title: 'Python version: 3.10.9',
    body: 'CPython 3.10 fails again. Package 1.9.1.',
    linked: [{ body: 'Python 3.12' }],
  }
  assert.deepEqual(pythonHints(report), ['3.10'])
  assert.equal(selectionFor(plan, studio, report).target_python, '3.10')
  for (const body of ['Python 3.9.8', 'Python 3.10 and Python 3.12']) {
    assert.equal(selectionFor(plan, studio, { title: '', body }).target_python, '')
  }
  assert.deepEqual(pythonHints({ body: 'Click 8.3.0 on Python.', title: 'Update' }), [])
})

test('requires a choice for runtime lists and ignores package releases and linked context', () => {
  for (const body of [
    'Python 3.12 and 3.10, Click 8.3.1',
    'Python versions: 3.12.0, 3.10.11',
    "python-version: ['3.12', '3.10']",
    'CPython 3.12 / 3.10',
    'Python 3.12–3.10',
    'Python v3.12 or 3.10',
  ]) {
    const r = { title: '', body, linked: [{ body: 'Python 3.11' }] }
    assert.deepEqual(pythonHints(r), ['3.12', '3.10'], body)
    assert.equal(selectionFor(plan, studio, r).target_python, '', body)
  }
  assert.deepEqual(pythonHints({ body: 'Python versions: 3.10, 3.11, and 3.12.' }), ['3.10', '3.11', '3.12'])
  for (const body of [
    'python_version = 3.10.1',
    'python3.10 --version',
    'Python 3.10, 8.2.0 is the last affected release',
    'Python 3.10 and Click 8.2.0',
    'Python 3.10,\n3.12 is a package version.',
    'CPython 3.10.0, 3.10.9',
  ])
    assert.deepEqual(pythonHints({ body }), ['3.10'], body)
})

test('switching tests preserves environment edits without crossing package boundaries', () => {
  const other = { ...probe, id: 'click-other', defaults: { mode: 'a' } }
  const next = { id: 'pydash-foo', package: 'pydash', defaults: {}, releases: ['8.1.0'] }
  const env = {
    ...studio,
    catalog: [probe, other, next],
    packages: { ...studio.packages, pydash: [{ version: '8.1.0' }] },
  }
  const prior = { ...selectionFor(plan, env), versions: ['8.2.1'], reported: '8.4.0', target_python: '3.10' }
  const pick = chooseTest(other, env, plan, {}, prior)
  assert.deepEqual(pick, { ...prior, probe_id: other.id, params: other.defaults })
  const moved = chooseTest(next, env, plan, {}, pick)
  assert.equal(moved.target_python, '3.10')
  assert.equal(moved.reported, null)
  assert.deepEqual(moved.versions, next.releases)
  const unclear = { package: 'click', probe_id: null, status: 'clarify', reported_version: '8.12.1' }
  assert.equal(chooseTest(other, env, unclear, {}).reported, '8.12.1')
})

test('same observations cannot preserve a rating or old draft when advice changes', () => {
  const previous = { ...run, feedback: 'accepted', reply: 'Try the first pass', reviewMs: 1000, resultsAt: 2 }
  assert.equal(refreshed(previous, run.evidence, 99).reply, previous.reply)
  const different = { ...run.evidence, decision: { ...run.evidence.decision, candidate: null } }
  const reset = refreshed(previous, different, 99)
  assert.equal(reset.reply, undefined)
  assert.equal(reset.feedback, undefined)
  assert.equal(reset.reviewMs, undefined)
  assert.equal(reset.resultsAt, 99)
})

test('narrowed test labels describe the actual approved operation', () => {
  const m = run.evidence.matrix
  const label = (probe_id, params) => testLabel({ evidence: { matrix: { ...m, probe_id, params } } })
  assert.match(label(probe.id, { typed: false }), /inferred/)
  assert.equal(label('jsonpath-nonmapping', { operations: 'filter', inputs: 'string' }), 'Filter on a string')
})

test('switching operations restores the right defaults and an explicitly excluded release stays excluded', () => {
  const other = { ...probe, id: 'click-other', releases: ['8.2.1', '8.3.0'], defaults: { kind: 'integer' } }
  const env = {
    ...studio,
    catalog: [probe, other],
    packages: { click: [...studio.packages.click, { version: '8.3.0' }] },
  }
  const original = selectionFor(plan, env)
  const next = chooseTest(other, env, plan, {}, original)
  assert.deepEqual(next.versions, ['8.2.0', '8.2.1', '8.3.0'])
  const excluded = { ...original, versions: probe.releases }
  assert.deepEqual(chooseTest(other, env, plan, {}, excluded).versions, probe.releases)
  assert.deepEqual(chooseTest(other, env, plan, {}, original, true).versions, original.versions)
  assert.deepEqual(chooseTest(other, env, plan, {}, excluded, false).versions, next.versions)
  assert.deepEqual(Object.keys(next).sort(), ['params', 'probe_id', 'reported', 'target_python', 'versions'])
})

test('replay preview labels a narrowed plan using only whitelisted variants', () => {
  const preview = (params) =>
    replayPreview(JSON.stringify({ ...run.evidence, matrix: { ...run.evidence.matrix, params } }), studio)
      .label
  assert.equal(preview({ typed: false }), 'Boolean flag with an inferred type')
  for (const typed of ['false', 0, {}, null]) assert.equal(preview({ typed }), probe.label)
})

test('the Markdown reproduction preserves the tested selection and the interpreter lookup', () => {
  const md = markdown(run)
  assert.ok(md.includes('PYTHON="$(sh \'./Launch Still Broken.command\' --python)"'))
  assert.ok(
    md.includes(
      '"$PYTHON" -EsBS -m stillbroken run click-typed-flag --params \'{"name":"foo","typed":true}\' --versions 8.2.0 --reported 8.2.0 --target-python 3.11',
    ),
  )
  assert.ok(!md.includes(run.report.body))
})

test('a disputed plan cannot give an unqualified stock reply or leak the private evidence', () => {
  const one = {
    ...run,
    plan: { ...plan, fit_review: { question: 'Which operation fails?', evidence: ['secret'] } },
    evidence: { ...run.evidence, draft: 'Try 8.2.1' },
  }
  assert.equal(disputed(one), true)
  assert.match(draftFor(one), /Which operation fails/)
  assert.doesNotMatch(draftFor(one), /8\.2\.1|secret/)
  assert.match(markdown(one), /Scope needs review/)
  assert.doesNotMatch(markdown(one), /secret/)
  assert.equal(disputed({ ...one, plan: { ...one.plan, params: { ...plan.params, typed: false } } }), false)
  assert.equal(draftFor({ ...one, plan }), one.evidence.draft)
})

test('disagreement persists across environment changes and prevents conflicting advice in exports', () => {
  const original = {
    ...run,
    plan: { ...plan, fit_review: { question: 'Which operation fails?', evidence: ['secret'] } },
    evidence: {
      ...run.evidence,
      draft: 'Try 8.2.1',
      decision: {
        ...run.evidence.decision,
        reported: '8.1.8',
        candidate: '8.2.1',
        code: 'verified',
        heading: 'Verified on 8.2.1',
        action: 'Recommend the candidate',
        detail: 'Keep the report open.',
      },
    },
  }
  const shown = scopedRun(original)
  assert.equal(disputed(original), true)
  assert.match(draftFor(original), /Which operation fails/)
  assert.equal(shown.evidence.scope_status, 'needs_review')
  assert.equal(shown.evidence.decision.code, 'inconclusive')
  assert.equal(shown.evidence.decision.candidate, null)
  assert.equal(shown.evidence.matrix, run.evidence.matrix)
  assert.equal(scopedRun(shown).evidence.draft, shown.evidence.draft)
  for (const output of [markdown(original), JSON.stringify(shown.evidence)]) {
    assert.match(output, /Scope needs review/)
    assert.doesNotMatch(output, /secret|Verified on|Keep the report|Recommend the candidate|Try 8\.2\.1/)
  }
  assert.match(markdown(original), /--measurements-only/)
  assert.equal(scopedRun({ ...original, plan, approval: 'confirmed' }).evidence.decision.candidate, '8.2.1')
  assert.equal(scopedRun({ ...original, approval: 'confirmed' }).evidence.decision.candidate, null)
  assert.equal(scopedRun({ ...original, plan, replay: { matches: true } }).evidence.scope_status, 'unlinked')
  assert.equal(scopedRun({ ...shown, plan, replay: { matches: true } }).evidence.scope_status, 'needs_review')
})

test('a custom upgrade requires independent confirmation of the measured behavior', () => {
  const original = {
    ...run,
    plan,
    evidence: {
      ...run.evidence,
      draft: 'Try 8.2.1',
      decision: {
        ...run.evidence.decision,
        candidate: '8.2.1',
        code: 'verified',
        heading: 'Verified on 8.2.1',
      },
    },
  }
  const pending = scopedRun(original)
  assert.equal(pending.approval, 'pending')
  assert.equal(pending.evidence.decision.candidate, null)
  assert.doesNotMatch(draftFor(original) + markdown(original), /Try 8\.2\.1|Verified on/)
  assert.match(markdown(original), /--measurements-only/)
  const reviewed = {
    ...original,
    approval: 'confirmed',
    reply: 'custom recommendation',
    followup: 'custom question',
  }
  assert.equal(draftFor(reviewed), 'Try 8.2.1')
  assert.equal(scopedRun(reviewed).evidence.decision.candidate, '8.2.1')
  assert.equal(scopedRun({ ...reviewed, review: { verdict: 'gap' } }).evidence.decision.candidate, null)
  assert.equal(refreshed(reviewed, original.evidence, 200).approval, 'confirmed')
  const revised = refreshed(reviewed, { ...original.evidence, fingerprint: 'c'.repeat(64) }, 201)
  assert.equal(revised.approval, undefined)
  assert.equal(revised.reply, undefined)
  assert.equal(revised.followup, undefined)
  assert.equal(scopedRun(revised).evidence.decision.candidate, null)
  assert.equal(scopedRun({ ...reviewed, approval: 'pending' }).evidence.decision.candidate, null)
})
