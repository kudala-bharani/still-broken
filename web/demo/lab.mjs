import assert from 'node:assert/strict'

export const labStory = [
  [
    5.5,
    'The problem',
    'A shift worth zero minutes?',
    'A timesheet drops an overnight shift. This original sample starts with a description and no code.',
  ],
  [
    6,
    'Local planning',
    'Find the call.',
    'Qwen3 reads a local index on this Mac. It finds the method, the break length and the expected 225 minutes.',
  ],
  [
    5,
    'Trace',
    'Show the evidence.',
    'Inspect the report line, the source and the model’s actions. No package code has run yet.',
  ],
  [
    5.5,
    'Approval',
    'Review the test.',
    'The generated unittest checks both the value and its Python type. The maintainer can edit the check before running it.',
  ],
  [
    6,
    'Isolated execution',
    'Run it six times.',
    'Two observations and one test per revision. The old code returns 0 minutes. The new code returns 225.',
  ],
  [
    5.5,
    'Source comparison',
    'Where did the day go?',
    'The fix adds a day when the finish time is earlier than the start. The test covers this one input.',
  ],
  [
    5.5,
    'Reproducibility',
    'Keep the proof.',
    'Save the exact Python test and a receipt tied to both snapshots. The receipt can be checked again locally.',
  ],
]

export async function labScenes({ app, scene, point, click, back, hold, move, scroll, locator, snap }) {
  await scene(1, async () => {
    await point(locator('.repo-report textarea'))
    await hold(2.7)
    await point('Analyze report')
  })
  await scene(2, async () => {
    await click('Analyze report')
    await locator('.repo-ready').waitFor({ timeout: 100000 })
    await locator('.repo-source-code').waitFor()
    await app.waitForTimeout(350)
    assert.equal(await app.getByLabel('Python value').inputValue(), '225')
    await snap()
    await point(locator('.repo-review textarea'))
  })
  await scene(3, async () => {
    await click(locator('.repo-trace summary'))
    await scroll(2000)
    await move(1030, 530)
  })
  await scene(4, async () => {
    await click('Preview test', 'dialog .code')
    await move(1031, 617)
  })
  await scene(5, async () => {
    await back()
    await click('Run on both')
    await locator('.repo-artifact').waitFor({ timeout: 30000 })
    await app.waitForTimeout(300)
    assert.deepEqual(await app.locator('.repo-observation pre').allTextContents(), ['0', '225'])
    await snap()
    await point(locator('.repo-observation.is-bad pre'))
    await hold(1.5)
    await point(locator('.repo-observation.is-good pre'))
  })
  await scene(6, async () => {
    await click(
      app.locator('.repo-file').filter({ hasText: 'elapsed_minutes' }).first(),
      '.repo-source .added',
    )
    await click('Expand source', 'dialog .repo-lines')
    await point(locator('dialog .added'))
  })
  await scene(7, async () => {
    await back()
    await scroll(560)
    await point('Download test')
    await hold(2)
    await point('Save receipt')
  })
}
