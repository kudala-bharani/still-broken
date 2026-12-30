// Run a real workbench on an ephemeral loopback port, operate it with Playwright,
// and add a separate caption rail. No prerecorded results or user profiles.
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { withBrowser } from '../tests/browser.mjs'
import { story as releases } from './story.mjs'
import { labStory, labScenes } from './lab.mjs'
const lab = process.argv.includes('--repository')
const story = lab ? labStory : releases

const fps = 24,
  preview = !process.argv.includes('--encode')
const ease = (t) => t * t * (3 - 2 * t)
const path = (name) => new URL(name, import.meta.url)
const data = async (file, type) =>
  'data:' + type + ';base64,' + (await readFile(path(file))).toString('base64')
const stamp = (n) => new Date(Math.round((n / fps) * 1000)).toISOString().slice(11, 23)

await withBrowser(
  async ({ browser, url, root }) => {
    const out = join(root, '.work', lab ? 'repo-film' : 'film')
    await mkdir(out, { recursive: true })
    const context = await browser.newContext({
      deviceScaleFactor: 1.25,
      reducedMotion: 'reduce',
      viewport: { width: 1110, height: 790 },
    })
    const app = await context.newPage()
    app.setDefaultTimeout(6500)
    const board = await context.newPage()
    await board.setViewportSize({ width: 1536, height: 864 })
    const template = (await readFile(path('frame.html'), 'utf8'))
      .replace(
        'FONT_DATA',
        await data(
          '../node_modules/@fontsource-variable/geist/files/geist-latin-wght-normal.woff2',
          'font/woff2',
        ),
      )
      .replace(
        'MONO_DATA',
        await data(
          '../node_modules/@fontsource-variable/geist-mono/files/geist-mono-latin-wght-normal.woff2',
          'font/woff2',
        ),
      )
      .replace('MARK_DATA', await data('../public/favicon.svg', 'image/svg+xml'))
    await board.setContent(template)
    await board.evaluate(() => document.fonts.ready)
    await app.goto(url, { waitUntil: 'networkidle' })
    const locator = (s) => app.locator(s).first()
    const button = (name) => app.getByRole('button', { name, exact: typeof name === 'string' }).first()
    const visible = async (s) => locator(s).waitFor({ state: 'visible' })
    if (lab) {
      await visible('.repo-source-code')
      if ((await locator('select[aria-label="Repository planner"]').inputValue()) !== 'model')
        throw new Error('Local MLX model needed')
      await button('Toggle sidebar').click()
      await app.waitForTimeout(200)
    } else await visible('.matrix-table')
    const encoder = preview
      ? null
      : spawn(
          process.env.FFMPEG || 'ffmpeg',
          [
            '-hide_banner',
            '-loglevel',
            'error',
            '-y',
            '-f',
            'image2pipe',
            '-framerate',
            String(fps),
            '-vcodec',
            'mjpeg',
            '-i',
            'pipe:0',
            '-an',
            '-vf',
            'scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p',
            '-c:v',
            'libx264',
            '-crf',
            '16',
            '-preset',
            'medium',
            '-threads',
            '4',
            '-movflags',
            '+faststart',
            '-color_primaries',
            'bt709',
            '-color_trc',
            'bt709',
            '-colorspace',
            'bt709',
            '-metadata',
            'title=Still Broken?',
            '-metadata',
            'artist=Bharani Kudala',
            join(out, 'Still Broken - Demo.mp4'),
          ],
          { stdio: ['pipe', 'inherit', 'inherit'] },
        )
    if (encoder) await once(encoder, 'spawn')
    let frameNumber = 0
    let xy = [992, 600]
    let frame
    let vtt = 'WEBVTT\n\n'
    const refresh = async () => {
      await app.evaluate(() => document.fonts.ready)
      const png = await app.screenshot({ animations: 'disabled' })
      await board.evaluate(
        async (src) => {
          const img = document.querySelector('#screen')
          img.src = src
          await img.decode()
        },
        'data:image/png;base64,' + png.toString('base64'),
      )
    }
    const draw = async (n = 1, pulse = 0, force = false) => {
      if (encoder || force) {
        await board.evaluate(
          ({ xy, pulse }) => {
            const x = 390 + xy[0],
              y = 37 + xy[1]
            const cursor = document.querySelector('.cursor'),
              ring = document.querySelector('.pulse')
            cursor.style.transform =
              'translate(' + (x - 2) + 'px,' + (y - 2) + 'px) scale(' + (pulse > 0 ? 0.9 : 1) + ')'
            ring.style.transform =
              'translate(' + (x - 25) + 'px,' + (y - 25) + 'px) scale(' + (0.45 + pulse * 0.7) + ')'
            ring.style.opacity = pulse > 0 ? String(1 - pulse * 0.7) : '0'
          },
          { xy, pulse },
        )
        frame = await board.screenshot({ type: 'jpeg', quality: 96 })
        if (encoder)
          for (let i = 0; i < n; i++) {
            if (!encoder.stdin.write(frame)) await once(encoder.stdin, 'drain')
          }
      }
      frameNumber += n
    }
    const hold = async (seconds) => draw(Math.round(seconds * fps))
    const scroll = async (top, selector = null) => {
      const item = locator(selector || 'html')
      const [start, end] = await item.evaluate(
        (el, top) => [el.scrollTop, Math.min(top, el.scrollHeight - el.clientHeight)],
        top,
      )
      if (Math.abs(start - end) < 2) return
      const steps = Math.min(17, Math.max(8, Math.ceil(Math.abs(end - start) / 35)))
      for (let i = 1; i <= steps; i++) {
        if (encoder || i === steps)
          await item.evaluate(
            (el, y) => {
              el.scrollTop = y
            },
            start + (end - start) * ease(i / steps),
          )
        if (encoder || i === steps) await refresh()
        await draw()
      }
    }
    const move = async (x, y) => {
      const start = xy
      const count = Math.max(6, Math.min(13, Math.round(Math.hypot(x - start[0], y - start[1]) / 53)))
      for (let i = 1; i <= count; i++) {
        xy = [start[0] + (x - start[0]) * ease(i / count), start[1] + (y - start[1]) * ease(i / count)]
        await draw()
      }
      await app.mouse.move(...xy)
    }
    const point = async (target) => {
      const el = typeof target === 'object' && !(target instanceof RegExp) ? target : button(target)
      await el.waitFor({ state: 'visible' })
      const area = await el.boundingBox()
      if (!area || area.y < 60 || area.y + area.height > 785) {
        if (await el.evaluate((n) => !!n.closest('.dialog-body'))) {
          const to = await el.evaluate((n) => {
            const parent = n.closest('.dialog-body')
            return Math.max(0, parent.scrollTop + n.getBoundingClientRect().y - 396)
          })
          await scroll(to, 'dialog .dialog-body')
        } else if (!(await el.evaluate((n) => !!n.closest('.sidebar-inner,.dialog-actions,.topbar')))) {
          const to = await el.evaluate((n) => Math.max(0, window.scrollY + n.getBoundingClientRect().y - 410))
          await scroll(to)
        }
      }
      const b = await el.boundingBox()
      await move(b.x + Math.min(b.width * 0.65, b.width - 8), b.y + b.height * 0.6)
      return el
    }
    const snap = async () => {
      await app.waitForTimeout(80)
      await refresh()
    }
    const click = async (target, waitFor = null) => {
      const el = await point(target)
      await draw(2, 0.18)
      await draw(2, 0.5)
      await el.click()
      if (waitFor) await visible(waitFor)
      await snap()
      await draw(2, 0.85)
      await draw(2)
    }
    const back = async () => {
      await app.keyboard.press('Escape')
      await snap()
      await draw(4)
    }
    const scene = async (i, action) => {
      const [seconds, category, title, caption] = story[i - 1]
      const start = frameNumber,
        stop = start + Math.round(seconds * fps)
      vtt += stamp(start) + ' --> ' + stamp(stop) + '\n' + title + '\n' + caption + '\n\n'
      await board.evaluate(
        ({ category, title, caption, i, total }) => {
          document.querySelector('.category').textContent = category
          document.querySelector('h1').textContent = title
          document.querySelector('p').textContent = caption
          document.querySelector('.steps').replaceChildren(
            ...Array.from({ length: total }, (_, j) => {
              const s = document.createElement('span')
              s.className = j + 1 < i ? 'past' : j + 1 === i ? 'now' : ''
              return s
            }),
          )
        },
        { category, title, caption, i, total: story.length },
      )
      await draw(3)
      await action()
      await refresh()
      if (frameNumber > stop)
        throw new Error('Scene ' + i + ' needs more time: ' + (frameNumber - stop) + ' frames')
      await draw(stop - frameNumber, 0, true)
      await writeFile(join(out, String(i).padStart(2, '0') + '.jpg'), frame)
      console.log(stamp(frameNumber), title)
    }
    try {
      await refresh()
      if (lab) {
        await labScenes({ app, scene, point, click, back, hold, move, scroll, locator, snap })
      } else {
        await scene(1, async () => {
          await hold(1.3)
          await point('Filter a list, 1.8.0, pass. Inspect result')
          await hold(1.3)
          await point('Update a list, 1.8.0, fail. Inspect result')
        })
        await scene(2, async () => {
          await click('Update a list, 1.8.0, fail. Inspect result', '.observation')
          await move(995, 348)
          await hold(2.7)
          await click(/Compare with 1\.9\.1/)
          await move(1010, 330)
        })
        await scene(3, async () => {
          await back()
          await click(/1\.9\.0 Yanked/, 'dialog .notice')
          await hold(2)
          await back()
          await point(/1\.9\.1 First eligible/)
        })
        await scene(4, async () => {
          await click('New investigation', 'dialog .example-choices')
          await click(
            app.getByRole('dialog').getByRole('button', { name: /Optional value rejected/ }),
            '.context-links',
          )
          await move(823, 542)
        })
        await scene(5, async () => {
          await click('Analyze report', '.proposal')
          await hold(1.9)
          await click(/Review linked context/, '.context-links')
          await click('Include')
        })
        await scene(6, async () => {
          await click('Analyze report', '.mini-preview')
          await hold(1.2)
          await click(locator('.source-list summary'))
          await scroll(290, 'dialog .dialog-body')
          await move(808, 395)
        })
        await scene(7, async () => {
          await click(locator('.source-list summary'))
          await scroll(2000, 'dialog .dialog-body')
          await click('Cross-check')
          await locator('.review-box small').waitFor({ timeout: 55000 })
          await scroll(2000, 'dialog .dialog-body')
          await move(855, 635)
          await snap()
        })
        await scene(8, async () => {
          await click(/^Run checks/, '.matrix-table')
          await app.waitForURL('**/#/run/**')
          await click('Confirm match', '.approval-note')
          await click(/^Show 2 controls/)
          await point(/Pass --number alone, 8\.3\.1, fail/)
          await hold(1.8)
          await point(/Pass --number alone, 8\.3\.2, pass/)
        })
        await scene(9, async () => {
          await scroll(2000)
          await click('Edit draft')
          await hold(1.6)
          await click('Done editing')
          await point('Copy reply')
        })
        await scene(10, async () => {
          await click('View test', 'dialog .code')
          await hold(1.4)
          await point('Download test')
          await back()
          await click('Export results', '.popover')
          await point('Replayable JSON')
        })
      }
      await writeFile(join(out, 'Still Broken - Captions.vtt'), vtt)
      if (encoder) {
        const closed = once(encoder, 'close')
        encoder.stdin.end()
        const [code] = await closed
        if (code !== 0) throw new Error('FFmpeg exited with status ' + code)
      }
    } catch (e) {
      if (encoder) encoder.kill()
      console.error((await app.locator('body').innerText()).slice(-840))
      throw e
    } finally {
      await context.close()
    }
  },
  { workbench: lab ? 'mlx' : undefined },
)
