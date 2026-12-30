import test from 'node:test'
import assert from 'node:assert/strict'
import { compareHTML, htmlText } from '../src/htmlCheck.ts'

const sample = {
  package: 'markdown',
  spec: { operation: 'convert' },
  releases: [
    { version: 'a', result: { value: { html: '<p>1</p>', toc_tokens: [] } } },
    { version: 'b', result: { value: { html: '<p>1</p>\n' } } },
    { version: 'c', result: { exception: 'TypeError' } },
    { version: 'd', result: null, error: 'Worker failed' },
    { version: 'e', result: { value: { html: '' } } },
    { version: 'f', result: { value: { toc: 'abc' } } },
    { version: 'g', result: { value: { html: '<p>1</p>' } }, error: 'Failed verification' },
  ],
}

test('only literal final HTML matches, even when empty', () => {
  assert.deepEqual(compareHTML(sample, '<p>1</p>'), {
    same: ['a'],
    different: ['b', 'e'],
    exceptions: ['c'],
    missing: ['d', 'f', 'g'],
  })
  assert.deepEqual(compareHTML(sample, '<p>1</p>\n').same, ['b'])
  assert.deepEqual(compareHTML(sample, '').same, ['e'])
  assert.deepEqual(compareHTML(sample, '<p>1</p>\r\n').same, [])
  assert.equal(htmlText(sample.releases[4]), '')
  assert.equal(htmlText(sample.releases[5]), undefined)
})

test('the HTML tool cannot interpret other observers or packages', () => {
  assert.equal(compareHTML({ ...sample, package: 'pydash' }, ''), null)
  assert.equal(compareHTML({ ...sample, spec: { operation: 'slugify' } }, ''), null)
  assert.equal(compareHTML({ ...sample, spec: { operation: 'render' } }, '').same.length, 1)
})
