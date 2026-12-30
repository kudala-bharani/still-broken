import { draftFor } from '../src/api.ts'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { inputEdits, median, reviewLog, scopeFor, scopeQuestion } from '../src/review.ts'

const testID = 'click-typed-flag'
const reviewed = {
  id: 'private-id',
  report: { url: 'https://example.com/private', title: 'private', body: 'private' },
  plan: {
    status: 'ready',
    probe_id: testID,
    mode: 'local',
    model: 'private-weights',
    reported_version: '8.2.0',
    params: { name: 'private-field', typed: true },
    duration_ms: 2.45,
  },
  evidence: {
    matrix: {
      probe_id: testID,
      params: { name: 'private-field', typed: false },
      duration_ms: 117,
      package: 'click',
    },
    decision: { reported: '8.2.0', code: 'not_reproduced' },
    draft: 'private draft',
  },
  feedback: 'needs-work',
  reviewMs: 2300,
  reason: 'scope',
  review: { verdict: 'gap', excerpt: 'private' },
  reply: 'private changes',
}

test('categorical feedback excludes identifiers, examples, replays and unrated work', () => {
  const log = reviewLog([
    reviewed,
    { ...reviewed, example: 'demo' },
    { ...reviewed, replay: {} },
    { ...reviewed, feedback: undefined },
  ])
  assert.equal(log.entries.length, 1)
  const sourced = (origin) => ({ ...reviewed, report: { ...reviewed.report, edited: true, origin } })
  const edited = reviewLog([
    sourced('example'),
    sourced('benchmark'),
    sourced('replay'),
    sourced('github'),
    { ...reviewed, report: { ...reviewed.report, id: 'old-demo', short: 'Old version' } },
  ])
  assert.equal(edited.entries.length, 1)
  assert.equal(edited.entries[0].source, 'edited-github')
  assert.doesNotMatch(JSON.stringify(edited), /secret|private/)
  assert.doesNotMatch(JSON.stringify(log), /private|https|8\.2\.0/)
  assert.deepEqual(log.entries[0], {
    package: 'click',
    source: 'github',
    planner: 'local',
    proposed_status: 'ready',
    selected_test: testID,
    changes: { test: false, inputs: true, reported_version: false },
    decision: 'inconclusive',
    planner_ms: 2.45,
    runner_ms: 117,
    result_to_first_rating_ms: 2300,
    rating: 'needs-work',
    reason: 'scope',
    edited_reply: true,
    cross_check: 'gap',
  })
  assert.equal(reviewLog([{ ...reviewed, feedback: 'accepted' }]).entries[0].reason, null)
})

test('manual work and changed tests do not claim comparable input edits', () => {
  assert.equal(inputEdits({ ...reviewed, plan: undefined }), null)
  assert.equal(inputEdits({ ...reviewed, plan: { status: 'clarify' } }), null)
  const plan = { ...reviewed.plan, probe_id: 'click-float-clamp', reported_version: null }
  assert.deepEqual(inputEdits({ ...reviewed, plan }), { test: true, inputs: null, reported_version: true })
})

test('medians ignore ordering without mutating the log', () => {
  const odd = [500, 900, 400]
  assert.equal(median(odd), 500)
  assert.deepEqual(odd, [500, 900, 400])
  assert.equal(median([25, 0]), 12.5)
  assert.equal(median([]), null)
})

test('scope notes disclose representative data and limitations', () => {
  assert.match(scopeFor({ id: 'pydash-sample-size' }), /bias/)
  assert.match(scopeQuestion({ id: 'pydash-sample-size' }), /which items/)
  assert.match(scopeQuestion({ id: 'jsonpath-full-path' }), /simple field/)
  assert.match(scopeFor({ id: 'jsonpath-nonmapping' }), /one-item list/)
  assert.equal(scopeFor({ id: 'unlisted', description: 'explain' }), 'explain')
})

test('editing and restoring the visible clarification counts as an unchanged draft', () => {
  const current = { ...reviewed, plan: { ...reviewed.plan, fit_review: { question: 'What failed?' } } }
  const log = reviewLog([{ ...current, reply: draftFor(current) }])
  assert.equal(log.entries[0].edited_reply, false)
  const restored = { ...current, reply: undefined, followup: draftFor(current) }
  assert.equal(reviewLog([restored]).entries[0].edited_reply, false)
  const offer = {
    ...reviewed,
    review: undefined,
    evidence: { ...reviewed.evidence, decision: { code: 'verified', candidate: '8.2.1' } },
  }
  const two = reviewLog([offer, { ...offer, approval: 'confirmed' }])
  assert.deepEqual(
    two.entries.map((r) => [r.match_review, r.decision]),
    [
      ['pending', 'inconclusive'],
      ['confirmed', 'verified'],
    ],
  )
  assert.doesNotMatch(JSON.stringify(two), /private|8\.2\.1/)
  assert.equal(log.entries[0].decision, 'inconclusive')
})
