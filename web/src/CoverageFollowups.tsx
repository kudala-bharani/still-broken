import { useState } from 'react'
import { ArrowRight, ChevronDown, Download } from 'lucide-react'
import data from '../../benchmarks/coverage-followups-card.json'
import merged from '../../benchmarks/coverage-upstream.json'
import { download } from './api'
import type { ComposerSeed } from './types'
import { External } from './ui'

type Source = { repo: string; number: number; sha256: string }
type Compose = (seed: ComposerSeed) => void

function inspect(row: Source): ComposerSeed {
  return {
    githubUrl: 'https://github.com/' + row.repo + '/issues/' + row.number,
    studyDigest: row.sha256,
    initialMode: 'local',
    fromStudy: true,
  }
}

const names = {
  keyword: 'Keyword',
  dense: 'Semantic',
  hybrid: 'Hybrid',
  unanimous: 'All three agree',
  highlight: 'Model highlight',
}
const methods = Object.keys(names) as (keyof typeof names)[]
const { click, markdown } = data
const example = click.leads.find((x) => x.number === 1064)!
const error = click.leads.find((x) => x.number === 1823)!
const pct = (n: number, total: number) => (total ? ((100 * n) / total).toFixed(1) + '%' : '—')

function ClickFollowup({ compose }: { compose: Compose }) {
  const { score: s, search } = click
  const { keyword, highlight } = search.methods
  return (
    <details className="panel coverage-method coverage-lookup">
      <summary>
        When no example fits · {highlight.total} Click reports <ChevronDown />
      </summary>
      <p>
        A separate Click study covered {s.total} unseen issues from 2014–2022. The ten curated tests matched{' '}
        {s.original}. Example replay matched {s.combined} and reproduced {s.symptom_observed} symptoms. The
        safety screen withheld {s.withheld} reports. The table covers the remaining {highlight.total} reports
        without either kind of proposed check.
      </p>
      <h3>Which test is worth opening?</h3>
      <p>
        A small local model can highlight one test from the three leading results, or stay silent. It learned
        from 418 earlier report and test pairs. Two AI reviewers independently read each new report and the
        actual function. A useful test checked the behavior directly or showed a reusable setup. The Click
        8.5.1 tests are newer than the reports.
      </p>
      <table>
        <thead>
          <tr>
            <th scope="col">First test</th>
            <th scope="col">Offered</th>
            <th scope="col">Useful</th>
            <th scope="col">Direct</th>
            <th scope="col">Useful share</th>
          </tr>
        </thead>
        <tbody>
          {methods.map((m) => {
            const score = search.methods[m]
            return (
              <tr key={m}>
                <th scope="row">{names[m]}</th>
                <td>{score.offered}</td>
                <td>{score.useful}</td>
                <td>{score.direct}</td>
                <td>{pct(score.useful, score.offered)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p>
        Direct matches are included in the useful count. The share uses tests offered. Highlighting found{' '}
        {highlight.gained} useful leads that Keyword missed, and left out {highlight.lost} useful defaults.
        Keyword still opens first. Both reviewers judged {highlight.unrelated} highlights unrelated, compared
        with {keyword.unrelated} default results. Search alone measures no release.
      </p>
      <h3>Inspect a hit and a miss</h3>
      <p>
        For Click #1064, the highlight checks the attributes of standard input. For #1823, both reviewers
        rejected the suggested test. Import either issue, analyze the report and open{' '}
        <strong>Find related tests</strong>.
      </p>
      {[example, error].map((row) => (
        <div className="coverage-links" key={row.number}>
          <button className="link-btn" onClick={() => compose(inspect(row))}>
            Inspect Click #{row.number}
            <ArrowRight />
          </button>
          <External href={row.url}>
            <code>{row.test}</code>
          </External>
        </div>
      ))}
      <button
        className="link-btn lookup-export"
        onClick={() => download('coverage-followups.json', JSON.stringify(data, null, 2), 'application/json')}
      >
        <Download /> Save follow-up results
      </button>
    </details>
  )
}

function ArchiveFollowup({ compose }: { compose: Compose }) {
  const older = markdown.revisited
  const fresh = markdown.mdhistory
  const example = fresh.examples.find((r) => r.number === 979)
  return (
    <details className="panel coverage-method coverage-versions">
      <summary>
        Testing earlier Markdown releases <ChevronDown />
      </summary>
      <p>
        In the fifth trial, every agreed affected Markdown version fell outside the 16 default releases. We
        added ten optional versions and reran all 17 matching checks. We also tested {fresh.standard.total}{' '}
        new issues from 2019–2020. Both comparisons here used Python 3.11.18 and the same symptom judgments
        for shared releases.
      </p>
      <h3>How many symptoms were visible?</h3>
      <table>
        <thead>
          <tr>
            <th scope="col">Sample</th>
            <th scope="col">Issues</th>
            <th scope="col">Matched</th>
            <th scope="col">16 releases</th>
            <th scope="col">26 releases</th>
          </tr>
        </thead>
        <tbody>
          {[older, fresh].map((trial, i) => (
            <tr key={i}>
              <th scope="row">{i ? 'Unseen' : 'Rechecked'}</th>
              <td>{trial.extended.total}</td>
              <td>{trial.extended.combined}</td>
              <td>{trial.standard.symptom_observed}</td>
              <td>{trial.extended.symptom_observed}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        The last two columns count reports where both AI reviewers saw the symptom on a shared release in that
        set. These grades are separate from the original Python 3.12 results. A match means the test fits the
        report.
      </p>
      <p>
        All seven new recoveries depended on Markdown 3.2.2. Running this version locally needs Python 3.11.
        The extended set included one of the six agreed affected versions in the unseen sample.
      </p>
      {example && (
        <div className="coverage-links">
          <button className="link-btn" onClick={() => compose(inspect(example))}>
            Inspect Markdown #{example.number}
            <ArrowRight />
          </button>
          <small>Symptom on {example.observed.join(', ')}</small>
        </div>
      )}
    </details>
  )
}

function MergedAssertions({ compose }: { compose: Compose }) {
  const linked = merged.cases.filter((r) => r.comparison)
  const [chosen, setChosen] = useState(1712)
  const example = linked.find((r) => r.number === chosen)!
  const descriptions: Record<number, string> = {
    1712: 'Heading label',
    1694: 'Unpaired asterisks',
    1668: 'Inline backticks',
    1657: 'Emphasis in Korean',
    1647: 'HTML attribute',
  }
  return (
    <details className="panel coverage-method coverage-merged">
      <summary>
        Merged tests for 2026 issues <ChevronDown />
      </summary>
      <p>
        We checked all {merged.cases.length} proposed examples from the first Markdown and dateutil queues
        filed in 2026. Five used the same literal input and settings as an HTML assertion in a merged Markdown
        test. Six had related tests with different inputs. For ten we found no linked assertion.
      </p>
      <h3>How did the measured HTML compare?</h3>
      <p>
        Each issue was tested on 16 releases. The links open the exact lines of the upstream assertion.
        Different includes exceptions. Symptom counts the releases where both AI reviewers identified the
        complaint.
      </p>
      <table>
        <thead>
          <tr>
            <th scope="col">Issue</th>
            <th scope="col">Merged test</th>
            <th scope="col">Same</th>
            <th scope="col">Different</th>
            <th scope="col">Symptom</th>
          </tr>
        </thead>
        <tbody>
          {linked.map((row) => {
            const c = row.comparison!
            const root = 'https://github.com/' + row.repo
            return (
              <tr key={row.number}>
                <th scope="row">
                  <External href={root + '/issues/' + row.number}>#{row.number}</External>
                </th>
                <td>
                  <External
                    href={root + '/blob/' + row.commit + '/' + row.path + '#L' + c.line + '-L' + c.end}
                  >
                    #{row.pr}
                  </External>
                </td>
                <td>{c.same.length}</td>
                <td>{c.different.length}</td>
                <td>{c.symptom.length}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p>
        For #1694, 14 releases differed from the expected HTML, but only three showed the specific symptom.
        This comparison covers just the HTML assertion. It omits other checks such as table-of-contents
        metadata.
      </p>
      <p>
        Import one of the five reports, review the example and run it. In <strong>Check expected HTML</strong>
        , use the output from 3.11.4. It matched the merged HTML in all five cases. You can then download a
        Python test.
      </p>
      <div className="coverage-links">
        <select
          aria-label="Markdown issue to inspect"
          value={chosen}
          onChange={(e) => setChosen(Number(e.target.value))}
        >
          {linked.map((row) => (
            <option value={row.number} key={row.number}>
              #{row.number} · {descriptions[row.number]}
            </option>
          ))}
        </select>
        <button className="link-btn" onClick={() => compose(inspect(example))}>
          Inspect Markdown #{example.number} <ArrowRight />
        </button>
        <button
          className="link-btn"
          onClick={() =>
            download('merged-test-audit.json', JSON.stringify(merged, null, 2), 'application/json')
          }
        >
          <Download /> Save assertion audit
        </button>
      </div>
    </details>
  )
}

export function CoverageFollowups({ compose }: { compose: Compose }) {
  return (
    <>
      <ClickFollowup compose={compose} />
      <ArchiveFollowup compose={compose} />
      <MergedAssertions compose={compose} />
    </>
  )
}
