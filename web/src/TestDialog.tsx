import { useState } from 'react'
import { Download, Terminal } from 'lucide-react'
import { api, download, request } from './api'
import type { Investigation, Matrix, Params } from './types'
import { CodeBlock, CopyButton, Dialog, External, Loading, Notice, errorMessage } from './ui'
import './test-dialog.css'

type Variant = 'matrix' | 'mapping' | 'strength'
type Patch = Awaited<ReturnType<typeof api.patchStudy>>
type Study = {
  test: string
  version: string
  params: Params
  prior_total: number
  extra_total: number
  variants: { kind: 'release' | 'mutant'; prior_passed: number; extra_passed: number }[]
}

// Each experiment exports a fixed script. Even one different input would change the reproduction.
function sameInputs(actual: Params, expected: Params) {
  return (
    Object.keys(actual).length === Object.keys(expected).length &&
    Object.entries(expected).every(([key, value]) => actual[key] === value)
  )
}

async function loadStrength(matrix: Matrix) {
  const studies = await request<Record<string, Study>>('benchmarks/strength')
  const study = studies[matrix.probe_id]
  const mutant = study?.variants.find((v) => v.kind === 'mutant')
  const release = study?.variants.find((v) => v.kind === 'release')
  if (!study?.test || !mutant || !release || !sameInputs(matrix.params, study.params)) {
    throw new Error('The extra checks are unavailable for these inputs.')
  }
  const total = study.prior_total + study.extra_total
  const score = (row: Study['variants'][number]) => `${row.prior_passed + row.extra_passed}/${total}`
  return { test: study.test, version: study.version, total, mutant: score(mutant), release: score(release) }
}

function MappingResult({ patch }: { patch: Patch }) {
  const shortcut = patch.variants.find((v) => v.id === 'dict-only')
  const guard = patch.variants.find((v) => v.id === 'pr-guard')
  const passed = (v: Patch['variants'][number]) => v.recipe_passed + v.extra_passed
  if (!shortcut || !guard) return <p>The extra check inspects the original UserDict after the update.</p>
  return (
    <p>
      In a 1.8.0 simulation, a fix limited to <code>dict</code> skips UserDict and passes {passed(shortcut)}/7
      checks. The guard from{' '}
      <External href="https://github.com/jsonpath-ng/jsonpath-ng/pull/259">PR #259</External> passes{' '}
      {passed(guard)}/7.
    </p>
  )
}

export function TestDialog({ run, close }: { run: Investigation; close: () => void }) {
  const { matrix: m, test } = run.evidence
  const jsonpath =
    m.probe_id === 'jsonpath-nonmapping' &&
    sameInputs(m.params, { field: 'c', operations: 'both', inputs: 'both' })
  const click = m.probe_id === 'click-typed-flag' && sameInputs(m.params, { name: 'version', typed: true })
  const [variant, setVariant] = useState<Variant>('matrix')
  const [patch, setPatch] = useState<Patch>()
  const [study, setStudy] = useState<Awaited<ReturnType<typeof loadStrength>>>()
  const [loading, setLoading] = useState<Variant>()
  const [error, setError] = useState<string>()

  async function select(next: Variant) {
    if (loading) return
    setError(undefined)
    setLoading(next)
    try {
      if (next === 'mapping' && !patch) setPatch(await api.patchStudy())
      if (next === 'strength' && !study) setStudy(await loadStrength(m))
      setVariant(next)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(undefined)
    }
  }

  function action(next: Variant, label: string) {
    return (
      <button className="btn" type="button" aria-disabled={!!loading} onClick={() => select(next)}>
        {loading === next ? <Loading>Loading</Loading> : label}
      </button>
    )
  }

  const mapping = variant !== 'matrix' ? patch : undefined
  const extra = variant === 'strength' ? study : undefined
  const file = extra?.test ?? mapping?.extended_test ?? test
  const name = extra
    ? click
      ? 'test_click_callback.py'
      : 'test_jsonpath_state.py'
    : mapping
      ? 'test_jsonpath_mapping.py'
      : 'test_' + m.package.replaceAll('-', '_') + '.py'
  const command = `python3 -B ${name} --checkout .`

  return (
    <Dialog title="Reproduction test" kicker={m.package} onClose={close} className="wide test-dialog">
      <div className="dialog-body stack">
        <p className="muted" role="status">
          {mapping || extra ? (
            <>
              This file now runs <strong>{extra?.total ?? 7} checks</strong>. Your release evidence and advice
              stay unchanged.
            </>
          ) : (
            'Run this unittest file directly to test the package in your Python environment.'
          )}
        </p>
        {(jsonpath || click) && (
          <div className="scope-note patch-note">
            {jsonpath && (
              <div className="test-choice">
                <div>
                  <strong>Can a bad fix pass?</strong>
                  {mapping ? (
                    <MappingResult patch={mapping} />
                  ) : (
                    <p>A fix that skips dictionary-like objects such as UserDict can pass all six checks.</p>
                  )}
                </div>
                {mapping
                  ? action('matrix', extra ? 'Remove both checks' : 'Remove extra check')
                  : action('mapping', 'Add UserDict check')}
              </div>
            )}
            {(mapping || click) && (
              <div className="test-choice">
                <div>
                  <strong>
                    {click ? 'What reaches the callback?' : 'Does the dictionary change in place?'}
                  </strong>
                  {extra ? (
                    <p>
                      {click ? (
                        <>
                          Converting flags to strings gives the callback a truthy <code>'False'</code> when{' '}
                          <code>--version</code> is absent.
                        </>
                      ) : (
                        'Updating a copy leaves the original dictionary unchanged.'
                      )}{' '}
                      The simulation passes {extra.mutant} checks. The published release {extra.version}{' '}
                      passes {extra.release}.
                    </p>
                  ) : click ? (
                    <p>
                      <code>False</code> and <code>'False'</code> print alike. Check that the callback gets a
                      boolean with and without <code>--version</code>.
                    </p>
                  ) : (
                    <p>An update can return a changed copy. Check the original dictionary after the call.</p>
                  )}
                </div>
                {extra
                  ? action(
                      click ? 'matrix' : 'mapping',
                      click ? 'Remove callback checks' : 'Remove in-place check',
                    )
                  : action('strength', click ? 'Add callback checks' : 'Add in-place check')}
              </div>
            )}
          </div>
        )}
        {error && <Notice error>{error}</Notice>}
        <section className="checkout">
          <h3>
            <Terminal aria-hidden="true" /> Run on your checkout
          </h3>
          <p className="muted">
            Save the file in the repository root. Run it there with the project’s dependencies installed.
            Check the package path it prints.
          </p>
          <div className="checkout-command">
            <code>{command}</code>
            <CopyButton key={name} iconOnly className="ghost" text={command} label="Copy command" />
          </div>
        </section>
        <CodeBlock key={name} source={file} title={name} />
      </div>
      <footer className="dialog-actions">
        <CopyButton key={name} text={file} label="Copy file" />
        <button className="btn primary" onClick={() => download(name, file)} disabled={!!loading}>
          <Download />
          Download test
        </button>
      </footer>
    </Dialog>
  )
}
