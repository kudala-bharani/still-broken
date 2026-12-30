import type { Measurement, Outcome } from './examplesApi.ts'

// Compare the final rendered HTML only. Keep converter metadata, earlier
// conversions, library exceptions and incomplete measurements distinct.
export function htmlText(row: Measurement) {
  if (row.error || !row.result || !('value' in row.result)) return undefined
  const value = row.result.value
  return value && typeof value === 'object' && 'html' in value && typeof value.html === 'string'
    ? value.html
    : undefined
}
export function compareHTML(run: Outcome, expected: string) {
  if (run.package !== 'markdown' || !['convert', 'render'].includes(String(run.spec.operation))) return null
  const groups = {
    same: [] as string[],
    different: [] as string[],
    exceptions: [] as string[],
    missing: [] as string[],
  }
  for (const row of run.releases) {
    const html = htmlText(row)
    if (html !== undefined) groups[html === expected ? 'same' : 'different'].push(row.version)
    else if (!row.error && row.result && 'exception' in row.result) groups.exceptions.push(row.version)
    else groups.missing.push(row.version)
  }
  return groups
}
