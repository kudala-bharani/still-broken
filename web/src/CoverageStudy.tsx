import { useRef, useState } from 'react'
import { ArrowRight, ChevronDown, Download, FlaskConical } from 'lucide-react'
import record from '../../benchmarks/coverage-replication-card.json'
import consumers from '../../benchmarks/coverage-consumers.json'
import year from '../../benchmarks/coverage-2026-card.json'
import { download } from './api'
import { CoverageFollowups } from './CoverageFollowups'
import { External, cls } from './ui'
import type { ComposerSeed } from './types'
import './coverage.css'

type Group = keyof typeof record.cohorts
type Entry = (typeof record.cohorts)[Group]['cases'][number]
type Compose = (seed: ComposerSeed) => void
const options: { id: Group; name: string; note: string }[] = [
  {
    id: 'commands',
    name: 'Click',
    note: 'We took the next 20 eligible Click issues for each year from 2014 to 2023. Only 17 remained for 2023. Every topic counted, including feature requests and questions.',
  },
  {
    id: 'documents',
    name: 'Python-Markdown',
    note: 'We took the next 120 eligible issues in reverse creation order. This is the third separate sample from Python-Markdown.',
  },
  {
    id: 'calendar',
    name: 'python-dateutil',
    note: 'We took the next 120 eligible dateutil issues in reverse creation order, including calendar, integration and time-zone reports.',
  },
  {
    id: 'archive',
    name: 'Click · second sample',
    note: 'We took the next 15 eligible issues from each year between 2014 and 2023. The sample covers older Click reports across all topics.',
  },
  {
    id: 'render',
    name: 'Markdown · second sample',
    note: 'We took the next 120 eligible issues from Python-Markdown. This tests whether coverage extends to an earlier stretch of the same queue.',
  },
  {
    id: 'dates',
    name: 'dateutil · first sample',
    note: 'In trial four, we tested the dateutil reader on its 120 newest eligible issues. We used those misses to improve the calendar and parser checks for trial five.',
  },
  {
    id: 'continuation',
    name: 'Earlier Click',
    note: 'The first Click archive covered 15 issues per year from 2014 to 2023. We used the misses to improve recognition of command declarations and terminal output.',
  },
  {
    id: 'markdown',
    name: 'Earlier Markdown',
    note: 'The first 120 Python-Markdown issues tested the original renderer. These reports later guided improvements to extension settings and document recognition.',
  },
  {
    id: 'followup',
    name: 'Upstream mix',
    note: 'The second trial used unseen upstream issues, open and closed. These reports later guided changes. Click was sampled by calendar year. Earlier studies had exhausted the eligible jsonpath-ng issues.',
  },
  {
    id: 'reserve',
    name: 'Example search',
    note: 'A search by terms in issue bodies favored code examples and included downstream reports. Only the earlier run used these as unseen cases.',
  },
  {
    id: 'holdout',
    name: 'Initial sample',
    note: 'These were unseen in the first trial. The revised reader was developed on them, so only the first pass measures transfer to these reports.',
  },
  {
    id: 'development',
    name: 'Original 240',
    note: 'The 240 reports that exposed the original coverage gap. They guided implementation and count as development data.',
  },
]
const latest = options.filter((o) => record.cohorts[o.id].fresh || o.id === 'development')
const status: Record<string, string> = {
  reproduced: 'Symptom seen',
  measured: 'Check matched',
  unconfirmed: 'Fit not confirmed',
}
const pct = (a: number, b: number) => (b ? ((a * 100) / b).toFixed(1) + '%' : '—')
const count = (n: number, label: string) => n + ' ' + label + (n === 1 ? '' : 's')
const PAGE = 6

function Checks({ cases, compose }: { cases: Entry[]; compose: Compose }) {
  const [filter, setFilter] = useState('all')
  const [size, setSize] = useState(PAGE)
  const matches = (key: string, c: Entry) =>
    key === 'all' ||
    key === c.status ||
    key === c.arm ||
    (key === 'gained' && c.gained) ||
    (key === 'disputed' && c.grades[0] !== c.grades[1]) ||
    (key === 'named' && c.reported_tested && c.symptom.some((v) => v === c.reported))
  const items = cases.filter((c) => matches(filter, c))
  const names = [
    ['all', 'All proposals'],
    ['gained', 'New matches'],
    ['reproduced', 'Symptom seen'],
    ['named', 'Seen on named release'],
    ['measured', 'Fit only'],
    ['disputed', 'Fit disagreement'],
    ['unconfirmed', 'Unconfirmed fit'],
    ['fixed', 'Curated check'],
    ['example', 'Example replay'],
  ]
  return (
    <section className="coverage-checks">
      <div className="coverage-title">
        <h3>Inspect a proposed check</h3>
        <select
          aria-label="Filter proposed checks"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value)
            setSize(PAGE)
          }}
        >
          {names.map(([key, name]) => (
            <option value={key} key={key}>
              {name} ({cases.filter((c) => matches(key, c)).length})
            </option>
          ))}
        </select>
      </div>
      <p>
        Each row is one proposal. The total above counts each issue once. Open an issue to inspect its current
        text before running anything.
      </p>
      <div className="panel coverage-list">
        {items.slice(0, size).map((c) => {
          const url = 'https://github.com/' + c.repo + '/issues/' + c.number
          return (
            <details key={c.repo + c.number + c.arm}>
              <summary>
                <span className="issue-ref">
                  {c.repo.split('/')[1]} <b>#{c.number}</b>
                </span>
                <code>
                  {c.arm === 'fixed' ? 'Curated · ' : c.package + ' · '}
                  {c.operation}
                </code>
                <span className={'coverage-outcome ' + c.status}>{status[c.status]}</span>
                <ChevronDown aria-hidden />
              </summary>
              <div className="coverage-inspect">
                <p>
                  {c.gained && <b>New match. </b>}Reviewers graded the fit <b>{c.grades[0]}</b> and{' '}
                  <b>{c.grades[1]}</b>. The runner measured {count(c.tested, 'release')} with {c.failed}{' '}
                  unavailable or failed.{' '}
                  {c.status === 'unconfirmed'
                    ? 'Excluded from executable coverage.'
                    : c.symptom.length
                      ? 'Both reviewers saw the symptom on ' + c.symptom.join(', ') + '.'
                      : 'The reviewers did not confirm the reported symptom on any shared release.'}
                </p>
                <p>
                  {c.reported
                    ? 'Both readers identified ' +
                      c.reported +
                      ' as affected. ' +
                      (c.reported_tested ? 'We tested it.' : 'It was outside the measured set.')
                    : 'No single affected release was agreed.'}
                </p>
                <div className="coverage-links">
                  <External href={url}>
                    {c.repo} #{c.number}
                  </External>
                  <button
                    className="link-btn"
                    onClick={() => compose({ githubUrl: url, fromStudy: true, studyDigest: c.source_sha256 })}
                  >
                    Inspect issue <ArrowRight />
                  </button>
                </div>
              </div>
            </details>
          )
        })}
        {!items.length && <p className="empty">No proposals in this group.</p>}
      </div>
      {items.length > size && (
        <button className="btn coverage-more" onClick={() => setSize(size + PAGE)}>
          Show {Math.min(PAGE, items.length - size)} more
        </button>
      )}
    </section>
  )
}

function RecentApplications({ compose }: { compose: Compose }) {
  const reports = Object.values(consumers.groups).flat()
  const projects = new Set(reports.map((row) => row.repo.toLowerCase()))
  const live = reports.find((r) => r.repo.toLowerCase() === 'openvoiceos/ovos-utils' && r.number === 477)
  const archives = {
    reserve: 'Example search · trial 2',
    markdown: 'Markdown · trial 3',
    dates: 'dateutil · trial 4',
  }
  const libraries: Record<string, string> = {
    click: 'Click',
    'jsonpath-ng': 'jsonpath-ng',
    pydash: 'pydash',
    markdown: 'Python-Markdown',
    'python-dateutil': 'python-dateutil',
  }
  return (
    <details className="panel coverage-method coverage-consumers">
      <summary>
        Issues filed in 2026 · {year.unseen_in_year} unseen reports <ChevronDown />
      </summary>
      <p>
        Across the studies, {year.unseen_in_year} of {year.unseen.toLocaleString('en-US')} previously unseen
        reports were filed in 2026. We looked back at the first results for each after scoring. Each sample
        used a different selection or reader. We excluded the {year.development_in_year} reports from 2026 in
        the original development set.
      </p>
      <h3>2026 issues in the earlier trials</h3>
      <table className="coverage-year">
        <thead>
          <tr>
            <th scope="col">Sample</th>
            <th scope="col">Issues</th>
            <th scope="col">Proposed</th>
            <th scope="col">Matched</th>
            <th scope="col">Symptom seen</th>
          </tr>
        </thead>
        <tbody>
          {(Object.keys(archives) as (keyof typeof archives)[]).map((key) => {
            const s = year.samples[key]
            return (
              <tr key={key}>
                <th scope="row">{archives[key]}</th>
                <td>{s.total}</td>
                <td>{s.proposed}</td>
                <td>{s.matched}</td>
                <td>{s.observed}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p>
        The first search favored reports with examples. The other two samples included every topic from their
        respective issue trackers. All three rows are subsets of the earlier trials.
      </p>
      <button
        className="link-btn"
        onClick={() => download('coverage-by-year.json', JSON.stringify(year, null, 2), 'application/json')}
      >
        <Download /> Save year breakdown
      </button>
      <h3>2026 issues from other projects</h3>
      <p>
        Does the reader work outside the library’s own issue tracker? We tested the same version on{' '}
        {reports.length} unseen issues from {projects.size} other repositories. Each body included an import
        for one of the five libraries. We kept cases where that library was incidental to the complaint.
      </p>
      <table className="coverage-imports">
        <thead>
          <tr>
            <th scope="col">Import</th>
            <th scope="col">Issues</th>
            <th scope="col">Proposed</th>
            <th scope="col">Matched</th>
            <th scope="col">Symptom seen</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(consumers.scores).map(([key, { revised: s }]) => (
            <tr key={key}>
              <th scope="row">{libraries[key]}</th>
              <td>{s.total}</td>
              <td>{s.total - s.no_candidate}</td>
              <td>{s.combined}</td>
              <td>{s.symptom_observed}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        We took up to 25 reports per import and at most two per repository for each import. The newest
        eligible reports came first. Only {reports.length} of 125 slots filled before the searches ran out or
        reached their limits. Twenty reports mention dateutil. A zero with no reports means we have no
        evidence for that package.
      </p>
      <p>
        Three symptoms were visible on every tested release. Two matches came from repositories that appear to
        be practice copies or forks. In OpenVoiceOS, the same date string was interpreted month first. No
        match established an upgrade.
      </p>
      <div className="coverage-links">
        {live && (
          <button
            className="link-btn"
            onClick={() =>
              compose({
                githubUrl: 'https://github.com/' + live.repo + '/issues/' + live.number,
                fromStudy: true,
                studyDigest: live.sha256,
              })
            }
          >
            Inspect OpenVoiceOS #477 <ArrowRight />
          </button>
        )}
        <button
          className="link-btn"
          onClick={() =>
            download('2026-application-issues.json', JSON.stringify(consumers, null, 2), 'application/json')
          }
        >
          <Download /> Download 2026 data
        </button>
      </div>
    </details>
  )
}

export function CoverageStudy({ compose }: { compose: Compose }) {
  const [group, setGroup] = useState<Group>('commands')
  const panel = useRef<HTMLElement>(null)
  function inspect(id: Group) {
    setGroup(id)
    requestAnimationFrame(() => {
      panel.current?.focus({ preventScroll: true })
      panel.current?.scrollIntoView({ block: 'start' })
    })
  }
  const chosen = options.find((o) => o.id === group)!
  const cohort = record.cohorts[group]
  const { score: s, previous, triage, fresh, paired, initial } = cohort
  const { example: ex } = s
  const screened =
    (triage.categories as Record<string, number>)[
      group === 'development' ? 'new_check_sufficient' : 'testable'
    ] ?? 0
  const audit = record.diagnosis
  const lost: Pick<Entry, 'repo' | 'number'>[] = cohort.losses
  return (
    <div className="coverage">
      <div className="coverage-title">
        <div>
          <h2>Can an issue supply its own test?</h2>
          <p>
            The original ten tests matched 0 of 240 reports. We added a way to run examples from the issues
            themselves. The fifth trial used 437 unseen issues from three library archives. Below, explore the
            2026 sample, Click test suggestions and earlier Markdown releases.
          </p>
        </div>
        <button
          className="btn"
          onClick={() =>
            download('example-coverage.json', JSON.stringify(record, null, 2), 'application/json')
          }
        >
          <Download /> Results
        </button>
      </div>
      <div className="coverage-cohorts" role="group" aria-label="Issue sample">
        {latest.map((o) => (
          <button key={o.id} aria-pressed={group === o.id} onClick={() => setGroup(o.id)}>
            <span>{o.name}</span>
            <small>
              {record.cohorts[o.id].score.combined} / {record.cohorts[o.id].score.total} matched ·{' '}
              {record.cohorts[o.id].fresh ? 'Unseen' : 'Reused'}
            </small>
          </button>
        ))}
      </div>
      <section
        ref={panel}
        tabIndex={-1}
        className="panel coverage-panel"
        aria-live="polite"
        aria-label={chosen.name + ' results'}
      >
        <div className="coverage-title">
          <div>
            <div className="eyebrow">
              {chosen.name} · {fresh ? 'Unseen at evaluation' : 'Reused for development'} ·{' '}
              {cohort.start.slice(0, 4)}
              {cohort.start.slice(0, 4) !== cohort.end.slice(0, 4) && '–' + cohort.end.slice(0, 4)}
            </div>
            <h3>
              {s.combined} of {s.total} issues had a matching test
            </h3>
          </div>
          <strong className="coverage-rate">{pct(s.combined, s.total)}</strong>
        </div>
        <div className="coverage-strip" aria-hidden>
          {Array.from({ length: s.total }, (_, i) => (
            <i key={i} className={cls(i < s.combined && 'fit', i < s.symptom_observed && 'seen')} />
          ))}
        </div>
        <div className="coverage-key">
          <span>Symptom seen on {s.symptom_observed}</span>
          <span>{s.combined - s.symptom_observed} fit only</span>
          <span>{s.total - s.combined} without a match</span>
        </div>
        <p>{chosen.note}</p>
        <p className="coverage-paired">
          The previous reader matched{' '}
          <b>
            {previous.combined} of {s.total}
          </b>
          . The latest reader kept {paired.kept}, gained {paired.gained} and lost {paired.lost}.
          {initial && !fresh ? (
            <>
              {' '}
              In its first trial, Example replay matched {initial.combined} issues and showed the symptom on{' '}
              {initial.symptom_observed}.
            </>
          ) : null}
          {fresh && (
            <>
              {' '}
              The gain over curated tests {cohort.target_met ? 'met' : 'fell short of'} the target of ten
              percentage points.
            </>
          )}
        </p>
        {lost.length > 0 && (
          <p className="coverage-lost">
            Previously matched issues that no longer qualified{' '}
            {lost.map((c) => (
              <External key={c.repo + c.number} href={'https://github.com/' + c.repo + '/issues/' + c.number}>
                {c.repo.split('/')[1]} #{c.number}
              </External>
            ))}
          </p>
        )}
        <dl className="coverage-facts">
          <div>
            <dt>Curated alone</dt>
            <dd>
              {s.original}
              <small> / {s.total}</small>
            </dd>
          </div>
          <div>
            <dt>Symptom observed</dt>
            <dd>
              {s.symptom_observed}
              <small> / {s.total}</small>
            </dd>
          </div>
          <div>
            <dt>Matching examples</dt>
            <dd>
              {ex.executable}
              <small> / {ex.presented} proposed</small>
            </dd>
          </div>
          <div>
            <dt>Curated upgrades</dt>
            <dd>{s.upgrade_actions}</dd>
          </div>
        </dl>
        <p>
          Two AI reviewers had to agree on the fit before seeing results. A match needs stable measurements on
          at least two releases. A symptom counts only when both reviewers saw it on the same release. Only
          curated tests can suggest an upgrade.
        </p>
        <p>
          {group === 'development' ? 'The original audit' : 'A separate AI review'} identified {screened}{' '}
          reports with enough information for a possible test. The app matched {triage.inside} of those
          {triage.outside > 0 ? ' and ' + triage.outside + (triage.outside === 1 ? ' other' : ' others') : ''}
          .
        </p>
        <a className="link-btn" href="#/replay">
          <FlaskConical /> Try example replay <ArrowRight />
        </a>
      </section>
      <RecentApplications compose={compose} />
      <CoverageFollowups compose={compose} />
      <details className="panel coverage-method coverage-history">
        <summary>
          Compare all five trials <ChevronDown />
        </summary>
        <p>
          Each cell shows matched issues out of the full sample. The highlighted cell marks the first unseen
          test for that sample. Later results reuse those reports. The original 240 guided development from
          the start. Select a sample to inspect its latest results.
        </p>
        <table>
          <thead>
            <tr>
              <th scope="col">Sample</th>
              {[1, 2, 3, 4, 5].map((n) => (
                <th scope="col" key={n}>
                  Trial {n}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {options.map((o) => {
              const sample = record.cohorts[o.id]
              const first = o.id === 'development' ? -1 : sample.history.findIndex(Boolean)
              return (
                <tr key={o.id}>
                  <th scope="row">
                    <button className="link-btn" aria-pressed={o.id === group} onClick={() => inspect(o.id)}>
                      {o.name}
                    </button>
                  </th>
                  {sample.history.map((reading, i) => (
                    <td className={i === first ? 'coverage-blind' : undefined} key={i}>
                      {reading ? (
                        <>
                          {reading.combined}
                          <span>/{sample.score.total}</span>
                          {i === first && <small>Unseen</small>}
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
        <p>
          We kept these samples separate because they cover different libraries, time periods and search
          criteria. A dash marks a sample that had yet to enter the study.
        </p>
      </details>
      <details className="panel coverage-method coverage-rules">
        <summary>
          How were the issues counted? <ChevronDown />
        </summary>
        <p>
          Every issue stays in the denominator, including incomplete reports and {s.withheld} withheld. We
          scored only the first proposed example, with no manual edits. Each measured release passed controls
          before and after three consistent runs across two fresh Python {record.runtime} processes.
        </p>
        <table>
          <thead>
            <tr>
              <th scope="col">Source</th>
              <th scope="col">Issues</th>
              <th scope="col">Curated</th>
              <th scope="col">Matched</th>
              <th scope="col">Symptom seen</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(cohort.packages).map(([k, v]) => (
              <tr key={k}>
                <th scope="row">{k}</th>
                <td>{v.total}</td>
                <td>{v.original}</td>
                <td>{v.combined}</td>
                <td>{v.symptom_observed}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p>
          The reader proposed {ex.presented} examples. We excluded {cohort.not_accepted} for lack of agreement
          or measurements. The runner returned {ex.measurements} stable measurements and left {ex.failed}{' '}
          releases unmeasured. Across matching examples, {ex.different_without_paths} varied by release after
          ignoring JSONPath path formatting. Both reviewers identified a single affected release in{' '}
          {ex.affected_named} cases. We tested that release in {ex.affected_tested} cases and saw the symptom
          on it in {ex.symptom_on_affected}.
        </p>
        <p>
          A separate reviewer read the reports without seeing proposed checks. That assessment helps explain
          the gaps. Every report counted in the main result. All reviews are provisional. Maintainers did not
          validate them.
        </p>
        <p>
          In the original 240, {audit.non_behavior} lacked a runtime discrepancy,{' '}
          {audit.environment_or_integration} depended on an environment or another app,{' '}
          {audit.new_check_sufficient} suggested new checks,{' '}
          {audit.different_behavior_incomplete + audit.existing_check_incomplete} lacked inputs and{' '}
          {audit.out_of_scope} were withheld.
        </p>
        <p>
          Some check results vary only because of formatting or a change in an unrelated field. These samples
          are selected and have different age and package mixes. The results do not estimate coverage across
          GitHub.
        </p>
      </details>
      <Checks key={group} cases={cohort.cases} compose={compose} />
    </div>
  )
}
