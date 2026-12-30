// Keep training, blind review packets and the browser on the same feature extractor.
import { featureNames, features, pointTo } from '../src/pointer.ts'
import { readFileSync } from 'node:fs'
const { pairs, model } = JSON.parse(readFileSync(0, 'utf8'))
const rows = pairs.map(({ report, results }) => ({
  options: features(report, results).map(({ hit, method, values }) => ({ node: hit.node, method, values })),
  selection: model ? (pointTo(report, results, model)?.hit.node ?? null) : null,
}))
process.stdout.write(JSON.stringify({ names: featureNames, rows }))
