import type { Decision } from './types'

// X encodes test order, not calendar time. Every point is an observed fraction.
// A setup failure breaks the line instead of pretending to be a zero.
export function Trend({ decision: d }: { decision: Decision }) {
  const rows = d.versions
  const left = 28,
    gap = (360 - left * 2) / Math.max(1, rows.length - 1)
  const points = rows.map((r, i) => ({
    x: rows.length === 1 ? 180 : left + gap * i,
    y: r.status === 'error' ? 56 : 84 - (r.passed.length / (r.passed.length + r.failed.length || 1)) * 59,
    ...r,
  }))
  const groups = points.reduce<(typeof points)[]>(
    (acc, p) => {
      if (p.status === 'error') acc.push([])
      else acc[acc.length - 1].push(p)
      return acc
    },
    [[]],
  )
  const label = points
    .map(
      (p) =>
        p.version +
        ': ' +
        (p.status === 'error'
          ? 'error'
          : `${p.passed.length} of ${p.passed.length + p.failed.length} symptoms passed`),
    )
    .join(', ')
  const labeled = new Set<number>()
  // Keep the candidate visible even when many releases are selected.
  const candidate = points.findIndex((p) => p.version === d.candidate)
  for (const i of [candidate, 0, points.length - 1, ...points.map((_, i) => i)]) {
    if (i >= 0 && [...labeled].every((j) => Math.abs(i - j) * gap > 54)) labeled.add(i)
  }
  return (
    <svg
      role="img"
      className="trend"
      aria-label={'Passing symptom checks by tested release. ' + label}
      viewBox="0 0 360 120"
    >
      <defs>
        <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity=".19" />
          <stop offset="100%" stopColor="currentColor" stopOpacity=".008" />
        </linearGradient>
      </defs>
      {[25, 54, 84].map((y) => (
        <path key={y} d={`M8 ${y}H352`} className="guide" strokeDasharray="3 4" />
      ))}
      {groups
        .filter((g) => g.length)
        .map((series, i) => {
          let line = `M${series[0].x},${series[0].y}`
          for (let j = 1; j < series.length; j++) {
            const a = series[j - 1],
              b = series[j],
              mid = (a.x + b.x) / 2
            line += ` C${mid},${a.y} ${mid},${b.y} ${b.x},${b.y}`
          }
          return (
            <g key={i}>
              <path d={line + `L${series.at(-1)!.x} 97 H${series[0].x} Z`} fill="url(#area)" />
              <path d={line} stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" fill="none" />
            </g>
          )
        })}
      {points.map(({ x, y, version, status, eligible }, i) => {
        const selected = version === d.candidate
        const point = points[i]
        const fraction =
          status === 'error' ? '?' : point.passed.length + '/' + (point.passed.length + point.failed.length)
        return (
          <g key={version}>
            <title>
              {version} · {status === 'error' ? 'Inconclusive' : fraction + ' passed'}
              {!eligible ? ' · excluded' : selected ? ' · first eligible pass' : ''}
            </title>
            <path d={`M${x} ${y}V96`} className="guide" strokeDasharray="3 4" />
            {selected && <circle cx={x} cy={y} r="11" fill="currentColor" opacity=".15" />}
            <circle
              cx={x}
              cy={y}
              r={selected ? 5 : 4}
              fill={status === 'error' ? 'var(--muted)' : !eligible ? 'var(--warning)' : 'var(--accent)'}
              stroke="var(--panel)"
              strokeWidth="2"
            />
            {labeled.has(i) && (
              <text
                x={x}
                y={y - 11}
                textAnchor="middle"
                fontWeight={selected ? 660 : 510}
                className="fraction"
                fill={!eligible ? 'var(--warning)' : 'var(--body)'}
              >
                {fraction}
              </text>
            )}
            {labeled.has(i) && (
              <text
                x={x}
                y={112}
                textAnchor="middle"
                fill={selected ? 'currentColor' : 'var(--muted)'}
                fontWeight={selected ? 650 : 450}
              >
                {version}
              </text>
            )}
          </g>
        )
      })}
    </svg>
  )
}
