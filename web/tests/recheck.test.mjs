import assert from 'node:assert/strict'
import { test } from 'node:test'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

test(
  'the real editor and pinned releases reproduce the current regression sets without any network',
  { timeout: 300000 },
  (t) => {
    const result = execFileSync(
      process.env.PYTHON || 'python3',
      ['-EsBS', '-m', 'benchmarks.recheck', '--replay'],
      {
        cwd: fileURLToPath(new URL('../../', import.meta.url)),
        encoding: 'utf8',
        timeout: 285000,
      },
    )
    assert.match(result, /Reproduced current editor on 350 comparisons/)
    t.diagnostic(result.trim())
  },
)
