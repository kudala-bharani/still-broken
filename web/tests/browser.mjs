import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium, firefox, webkit } from 'playwright-core'

const root = fileURLToPath(new URL('../../', import.meta.url))
const chromeCandidates = [
  process.env.CHROME_PATH,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  '/usr/bin/google-chrome',
  '/usr/bin/google-chrome-stable',
  '/usr/bin/chromium',
  '/usr/bin/chromium-browser',
  chromium.executablePath(),
]

export async function fixture(project, workbench) {
  const executable = process.env.PYTHON || 'python3'
  const child = spawn(
    executable,
    workbench === 'replay'
      ? ['-IBS', 'scripts/replay_issue.py', '--serve']
      : [
          workbench ? '-EsBS' : '-B',
          '-m',
          workbench ? 'workbench' : 'stillbroken',
          'serve',
          '--port',
          '0',
          ...(project ? ['--project', project] : []),
          ...(workbench === 'literal' ? ['--literal-only'] : []),
        ],
    {
      cwd: root,
      stdio: ['ignore', 'pipe', 'inherit'],
    },
  )
  try {
    const url = await new Promise((resolve, reject) => {
      let output = ''
      const timer = setTimeout(
        () => reject(new Error('The workbench did not start. Build web/dist and install the wheels first.')),
        12000,
      )
      child.once('error', (e) => {
        clearTimeout(timer)
        reject(e)
      })
      child.once('exit', (code) => {
        clearTimeout(timer)
        reject(new Error('Local server exited with code ' + code))
      })
      child.stdout.on('data', (chunk) => {
        output += chunk.toString()
        const match = output.match(/http:\/\/127\.0\.0\.1:\d+\//)
        if (match) {
          clearTimeout(timer)
          resolve(match[0])
        }
      })
    })
    return {
      url,
      async close() {
        if (child.exitCode === null && child.signalCode === null) {
          const ended = once(child, 'exit')
          child.kill('SIGINT')
          await ended
        }
      },
    }
  } catch (e) {
    child.kill()
    throw e
  }
}

export async function withBrowser(task, { standalone = false, project, workbench } = {}) {
  const engine = process.env.TEST_ENGINE || 'chromium'
  const engines = { chromium, firefox, webkit }
  assert.ok(Object.hasOwn(engines, engine), 'Choose chromium, firefox or webkit in TEST_ENGINE.')
  const executablePath = engine === 'chromium' ? chromeCandidates.find((p) => p && existsSync(p)) : undefined
  if (engine === 'chromium') assert.ok(executablePath, 'Set CHROME_PATH to a Chromium or Chrome executable.')
  const server = standalone ? { url: '', close: async () => {} } : await fixture(project, workbench)
  let browser, home
  try {
    // The macOS Firefox build also needs a writable application support
    // directory. Keep this disposable state separate from personal profiles.
    if (engine === 'firefox' && process.platform === 'darwin') {
      home = mkdtempSync(join(tmpdir(), 'stillbroken-firefox-'))
      // Create these before macOS can attach its protected home-folder
      // permissions. Only the disposable test profile ever uses these paths.
      for (const folder of ['Downloads', 'Documents']) mkdirSync(join(home, folder))
      for (const folder of ['Application Support', 'Caches']) {
        mkdirSync(join(home, 'Library', folder, 'Firefox'), { recursive: true })
      }
    }
    browser = await engines[engine].launch({
      executablePath,
      env: home ? { ...process.env, HOME: home, CFFIXED_USER_HOME: home, MOZ_HEADLESS: '1' } : undefined,
      headless: true,
      args:
        engine === 'chromium' ? ['--disable-background-networking', '--no-first-run', '--disable-sync'] : [],
    })
    await task({ browser, url: server.url, root })
  } finally {
    try {
      await browser?.close()
    } finally {
      try {
        await server.close()
      } finally {
        if (home) rmSync(home, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 })
      }
    }
  }
}
