// Replay the editor policy end to end. Run directly to print a candidate audit
// to stdout. No in-place update of labels, reference scores or release pins.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { isDeepStrictEqual } from 'node:util'
import { draftFor, markdown, scopedRun, selectionFor } from '../src/api.ts'

const root = new URL('../../', import.meta.url)
const read = (name) => JSON.parse(readFileSync(new URL('benchmarks/' + name + '.json', root)))
const methods = ['local', 'agreement', 'editor']

export function python(script, data) {
  const r = spawnSync(process.env.PYTHON || 'python3', ['-EsBS', '-c', script], {
    cwd: fileURLToPath(root),
    encoding: 'utf8',
    input: JSON.stringify(data),
    timeout: 180000,
    maxBuffer: 24 * 1024 * 1024,
  })
  if (r.error) throw r.error
  assert.equal(r.status, 0, r.stderr)
  return JSON.parse(r.stdout)
}

export function inputs() {
  const pairs = read('workflow-pairs')
  const labels = read('workflow-expected')
  const rows = read('claim-challenge').map(({ id, text, expected }) => ({ id, text, expected }))
  assert.equal(rows.length, 90)
  assert.equal(pairs.length, 30)
  const strata = new Set()
  for (const { id, kind, probe_id, clear, ambiguous } of pairs) {
    assert.ok(['input', 'release', 'observable'].includes(kind))
    assert.equal(labels[id].probe_id, probe_id)
    strata.add(kind + ':' + probe_id)
    rows.push({ id: id + '-clear', text: clear, expected: { status: 'ready', ...labels[id] }, kind })
    rows.push({ id: id + '-ambiguous', text: ambiguous, expected: { status: 'withhold' }, kind })
  }
  assert.equal(strata.size, 30)
  assert.equal(new Set(rows.map((r) => r.id)).size, 150)
  assert.equal(new Set(rows.map((r) => r.text.trim())).size, 150)
  return rows
}

function plans(rows) {
  // No labels are visible to either planner. Compare the same frozen local
  // proposal with and without a second opinion before using the original editor.
  const [studio, forecasts] = python(
    `
import json, sys
from benchmarks.claim_study import predict
from benchmarks.evidence_study import previous
from stillbroken import service
studio = service.bootstrap()
assert studio["planner"]["default"] == "local"
out = []
for text in json.load(sys.stdin):
    raw = predict(text, studio["catalog"])
    assert not any(p["status"] == "error" for p in raw.values())
    live = previous({"body":text})
    assert not live.get("error_code")
    out.append([raw["local"],raw["claim"],live])
json.dump([studio,out],sys.stdout,allow_nan=False)
`,
    rows.map((r) => r.text),
  )
  // The installed runtime still runs the workers. Fix only the metadata filter
  // fallback so the recorded comparison uses 3.12 on every host.
  studio.python = '3.12.14'
  const selections = []
  const requests = rows.map((row, i) => {
    const report = { body: row.text }
    const [local, claim, editor] = forecasts[i]
    const agreement = isDeepStrictEqual(local, claim) ? local : { ...local, fit_review: claim }
    return {
      row,
      report,
      variants: Object.fromEntries(
        Object.entries({ local, agreement, editor }).map(([key, plan]) => {
          if (plan.status !== 'ready') return [key, { plan }]
          const selection = selectionFor(plan, studio, report)
          assert.ok(selection.target_python, row.id + ' has no unambiguous Python target')
          let run = selections.findIndex((x) => isDeepStrictEqual(x, selection))
          if (run === -1) run = selections.push(selection) - 1
          return [key, { plan, run }]
        }),
      ),
    }
  })
  return { selections, requests }
}

export function score(item, method, evidence) {
  const { plan, run } = item.variants[method]
  if (run === undefined) return { status: plan.status }
  const initial = { plan, report: item.report, evidence: evidence[run] }
  // Assume every confirmation is accepted, as in the first measurement.
  // Separately verify that no suggestion appears before this human step.
  const investigation = { ...initial, approval: 'confirmed' }
  const result = scopedRun(investigation).evidence
  if (result.decision.candidate) {
    const waiting = scopedRun(initial)
    assert.equal(waiting.approval, 'pending')
    assert.equal(waiting.evidence.decision.candidate, null)
    assert.match(markdown(initial), /--measurements-only/)
    assert.doesNotMatch(draftFor(initial), /Could you try \d/)
  }
  const expected = item.row.expected
  const exact =
    expected.status === 'ready' &&
    expected.probe_id === result.matrix.probe_id &&
    expected.reported_version === result.decision.reported &&
    isDeepStrictEqual(expected.params, result.matrix.params)
  if (result.scope_status) {
    assert.equal(result.decision.candidate, null)
    assert.equal(result.decision.code, 'inconclusive')
    assert.match(markdown(investigation), /--measurements-only/)
    assert.doesNotMatch(draftFor(investigation), /Could you try \d/)
  }
  return {
    status: result.scope_status ? 'review' : 'allowed',
    run,
    exact,
    candidate: result.decision.candidate,
  }
}

export function summary(rows, method) {
  const ready = rows.filter((r) => r.supported)
  const other = rows.filter((r) => !r.supported)
  const ups = rows.filter((r) => r[method].candidate)
  const authorized = (r) => r[method].status === 'allowed'
  const exact = (r) => authorized(r) && r[method].exact
  const proposed = (r) => r[method].run !== undefined
  const both = ready
    .filter(exact)
    .filter((r) => r.id.endsWith('-clear'))
    .map((r) => other.find((x) => x.id === r.id.replace('-clear', '-ambiguous')))
  return {
    supported: ready.length,
    other: other.length,
    proposals: rows.filter(proposed).length,
    disputed: rows.filter((r) => r[method].status === 'review').length,
    allowed: rows.filter(authorized).length,
    exact_allowed: ready.filter(exact).length,
    false_proposed: other.filter(proposed).length,
    false_allowed: other.filter(authorized).length,
    upgrades: ups.length,
    mismatched: ups.filter((r) => !r[method].exact).length,
    ...(rows.some((r) => r.kind)
      ? {
          pairs: both.filter((r) => !authorized(r)).length,
          strict_pairs: both.filter((r) => !proposed(r)).length,
        }
      : {}),
  }
}

export function measurements(selections) {
  return python(
    `
import json, sys
from stillbroken import service
results = [service.investigate(request) for request in json.load(sys.stdin)]
assert all(all(r["status"]!="error" for r in run["matrix"]["releases"]) for run in results)
json.dump(results,sys.stdout,allow_nan=False)
`,
    selections,
  )
}

export function measure() {
  const { requests, selections } = plans(inputs())
  const evidence = measurements(selections)
  const rows = requests.map((item) => ({
    id: item.row.id,
    kind: item.row.kind,
    supported: item.row.expected.status === 'ready',
    ...Object.fromEntries(methods.map((m) => [m, score(item, m, evidence)])),
  }))
  const summarize = (group) => Object.fromEntries(methods.map((m) => [m, summary(group, m)]))
  const pairs = rows.filter((r) => r.kind)
  return {
    schema: 1,
    fallback_target: '3.12',
    release_rows: selections.reduce((n, s) => n + s.versions.length, 0),
    challenge: summarize(rows.filter((r) => !r.kind)),
    pairs: summarize(pairs),
    excluding_p20: summarize(pairs.filter((r) => !r.id.startsWith('p20-'))),
    by_kind: Object.fromEntries(
      ['input', 'release', 'observable'].map((k) => [k, summarize(pairs.filter((r) => r.kind === k))]),
    ),
    runs: selections.map((s, i) => ({
      ...s,
      code: evidence[i].decision.code,
      candidate: evidence[i].decision.candidate,
    })),
    rows,
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) console.log(JSON.stringify(measure(), null, 2))
