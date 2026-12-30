// Render a repository and portfolio preview from real observations in the offline tour.
import assert from 'node:assert/strict'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { readFile, stat } from 'node:fs/promises'
import { withBrowser } from '../tests/browser.mjs'

await withBrowser(
  async ({ browser, root }) => {
    const page = await browser.newPage({
      viewport: { width: 1280, height: 640 },
      deviceScaleFactor: 1,
      offline: true,
      reducedMotion: 'reduce',
    })
    const tour = join(root, 'dist', 'Still Broken - Interactive.html')
    await page.goto(pathToFileURL(tour).href)
    await page.locator('#repository h1').first().waitFor()
    const css = await readFile(new URL('./cover.css', import.meta.url), 'utf8')
    await page.addStyleTag({ content: css })
    const proof = await page.evaluate(async () => {
      const byId = (id) => document.getElementById(id)
      const make = (tag, text) => {
        const node = document.createElement(tag)
        node.textContent = text
        return node
      }
      const logo = document.querySelector('.brand img')
      const title = make('h1', 'Still Broken')
      title.append(make('em', '?'))
      const kicker = make('div', 'AI PRODUCT ENGINEERING')
      kicker.prepend(logo)
      const author = make('footer', 'Bharani Kudala')
      author.append(make('span', '@kudala-bharani'))
      const intro = make('article')
      intro.append(
        kicker,
        title,
        make('p', 'Turn a bug report into a Python test. Run it against both revisions, locally.'),
        author,
      )
      const study = JSON.parse(byId('payload').textContent).repository
      const item = study.rows[0]
      const card = make('section')
      const heading = make('div', 'shiftlog')
      heading.append(make('em', '/ sample'), make('span', 'Python ' + study.python))
      const quote = make('blockquote', '“After a late shift the timesheet says I worked zero minutes”')
      const code = make('pre', item.call)
      const compare = make('div')
      compare.className = 'run-grid'
      for (let i = 0; i < 2; i++) {
        const side = make('div')
        const name = make('strong', i ? 'After' : 'Before')
        name.append(make('b', item.receipt.snapshots[i].test.toUpperCase()))
        const value = make('div', item.outputs[i])
        value.append(make('span', 'min'))
        side.append(name, value)
        compare.append(side)
      }
      const result = make(
        'p',
        '✓  Expected ' + item.expected + ' minutes · ' + item.probes + ' isolated runs',
      )
      card.append(heading, quote, code, compare, result)
      const canvas = make('main')
      canvas.append(intro, card)
      document.body.replaceChildren(canvas)
      await document.fonts.ready
      const overflow = Array.from(
        document.querySelectorAll('body,h1,main,section,article,footer,table,button,div,th'),
      )
        .filter((e) => e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 1)
        .map((e) => [
          e.tagName,
          e.textContent.slice(0, 20),
          e.scrollWidth,
          e.clientWidth,
          e.scrollHeight,
          e.clientHeight,
        ])
      return { tests: item.receipt.snapshots.map((s) => s.test), result: result.textContent, overflow }
    })
    assert.deepEqual(proof.tests, ['fail', 'pass'])
    assert.equal(proof.result, '✓  Expected 225 minutes · 6 isolated runs')
    assert.deepEqual(proof.overflow, [])
    const file = join(root, 'dist', 'Still Broken - Cover.png')
    await page.screenshot({ path: file })
    assert.ok((await stat(file)).size < 1000000)
    console.log('1280 × 640 cover rendered from the verified repository lab walkthrough.')
  },
  { standalone: true },
)
