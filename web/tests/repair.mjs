// Identical editor actions for the earlier and revised planner. A report enters
// this file without an expected answer. Labels enter the separate scoring step.
import assert from 'node:assert/strict'
import { isDeepStrictEqual } from 'node:util'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { selectionFor } from '../src/api.ts'
import { measurements, python, score } from './workflow.mjs'

const policies = ['before', 'after']

export function compare(reports) {
  const [studio, plans] = python(
    `
import json, sys
from benchmarks.evidence_study import predict
from stillbroken import service
result = [predict(item) for item in json.load(sys.stdin)]
json.dump([service.bootstrap(), result], sys.stdout, allow_nan=False)
`,
    reports.map(({ title, body, repo, component }) => ({ title, body, repo, component })),
  )
  assert.equal(studio.planner.default, 'local')
  studio.python = '3.12.14'
  const selected = []
  const actions = plans.map((forecasts, i) => {
    if (reports[i].component) return
    return Object.fromEntries(
      policies.map((name) => {
        const plan = forecasts[name]
        if (plan.status !== 'ready') return [name, { plan }]
        const selection = selectionFor(plan, studio, reports[i])
        if (!selection.target_python) return [name, { plan, needsTarget: true }]
        let run = selected.findIndex((x) => isDeepStrictEqual(x, selection))
        if (run === -1) run = selected.push(selection) - 1
        return [name, { plan, run }]
      }),
    )
  })
  const evidence = selected.length ? measurements(selected) : []
  const outcomes = plans.map((p, i) => {
    if (!actions[i]) return p
    const item = { report: reports[i], row: { expected: { status: 'unscored' } }, variants: actions[i] }
    return {
      sha256: p.sha256,
      ...Object.fromEntries(
        policies.map((name) => {
          const { plan, needsTarget, run } = actions[i][name]
          if (needsTarget) return [name, { status: 'target' }]
          const result = score(item, name, evidence)
          // No label has been loaded. Only observations and the displayed policy
          // decision leave this process. Package release rows are de-duplicated.
          return [
            name,
            {
              status: result.status,
              ...(plan.finding ? { finding: plan.finding } : {}),
              ...(run === undefined
                ? {}
                : {
                    run: selected[run],
                    code: evidence[run].decision.code,
                    measured: evidence[run].decision.candidate,
                    candidate: result.candidate,
                  }),
            },
          ]
        }),
      ),
    }
  })
  return outcomes
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const rows = JSON.parse(readFileSync(0, 'utf8'))
  console.log(JSON.stringify(compare(rows)))
}
