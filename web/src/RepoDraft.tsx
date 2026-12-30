import { Download } from 'lucide-react'
import { download } from './api'
import type { Artifact } from './repoApi'
import { CodeBlock, CopyButton } from './ui'

function filenameFor(test: Artifact) {
  if (!/^[0-9a-f]{64}$/.test(test.sha256)) return null
  const expected = 'test_regression_' + test.sha256.slice(0, 12) + '.py'
  return expected === test.filename ? expected : null
}

export function RepoTestCommand({ test }: { test: Artifact }) {
  // Only an application-generated basename can enter the copyable command.
  const filename = filenameFor(test)
  if (!filename) return null
  const command = 'python -m unittest -v ' + filename
  return (
    <div className="repo-note repo-test-command">
      <strong>Run the downloaded test</strong>
      <p>
        Review the file first. In a trusted environment with the intended package installed, run this from the
        file’s directory. Check that Python ran exactly one test.
      </p>
      <div className="repo-command">
        <code>{command}</code>
        <CopyButton label="Copy test command" iconOnly text={command} />
      </div>
    </div>
  )
}

export function RepoDraft({ test }: { test: Artifact }) {
  // Keep the source byte-for-byte intact, outside Python's automatic test discovery.
  const filename = 'unverified-' + test.filename + '.txt'
  const reviewedName = filenameFor(test)
  return (
    <>
      <div className="repo-row repo-draft-save">
        <p className="repo-help">
          Review the call and expectation before using this draft.
          {reviewedName && (
            <>
              {' '}
              To let Python discover the test, rename the file to <code>{reviewedName}</code>.
            </>
          )}{' '}
          Run it only in a trusted environment with the intended package installed.
        </p>
        <button className="btn" onClick={() => download(filename, test.source)}>
          <Download />
          Save unverified draft
        </button>
      </div>
      <CodeBlock source={test.source} title={filename} />
    </>
  )
}
