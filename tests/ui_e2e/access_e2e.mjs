// The interface behind the access token, in a headless browser: without the
// one-time link nothing is shown; with it, everything that loads by address
// (player, previews, downloads) still works. Not part of CI. From the root:
//
//   npm --prefix ui ci && npm --prefix ui run build
//   node tests/ui_e2e/access_e2e.mjs <screenshot-directory>
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'
import { authorised, launchCodes, openWindow } from './access.mjs'

const root = resolve(import.meta.dirname, '../..')
const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright')
const out = resolve(process.argv[2] || join(tmpdir(), 'deban-access-screenshots'))
mkdirSync(out, { recursive: true })
const python = process.env.PYTHON || join(root, '.venv/bin/python')
const PORT = Number(process.env.E2E_PORT || 28767)
const BASE = `http://127.0.0.1:${PORT}`

async function serve(dir) {
  const codes = launchCodes()
  const server = spawn(python, [join(root, 'tests/ui_e2e/access_server.py')], {
    env: { ...process.env, MC_DATA_DIR: join(dir, 'data'), HOME: dir, XDG_DATA_HOME: join(dir, 'xdg'),
           MC_PORT: String(PORT), HF_HUB_OFFLINE: '1', ...codes },
    stdio: ['ignore', 'ignore', 'inherit'],
  })
  for (let i = 0; i < 300; i++) {
    if (server.exitCode !== null) throw new Error('test server exited')
    try { if ((await fetch(`${BASE}/health`)).ok) return { server, codes, call: await authorised(BASE, codes.E2E_CODE_SCRIPT) } } catch {}
    await new Promise((r) => setTimeout(r, 200))
  }
  throw new Error('test server did not start')
}

const stop = async (server) => {
  const gone = new Promise((r) => server.once('exit', r))
  server.kill()
  await gone
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined })
try {
  for (const lang of ['zh', 'ja', 'en', 'zh-Hant']) {
    const dirs = [mkdtempSync(join(tmpdir(), 'deban-e2e-')), mkdtempSync(join(tmpdir(), 'deban-e2e-'))]
    let { server, codes } = await serve(dirs[0])
    const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, acceptDownloads: true })
    try {
      // (The sandboxed document preview has no storage.)
      await context.addInitScript((ui) => { try { localStorage.setItem('mc_ui', ui) } catch {} }, lang)
      const page = await context.newPage()
      page.setDefaultTimeout(60_000)
      const errors = []
      page.on('pageerror', (e) => errors.push(String(e)))
      const shot = (name) => page.screenshot({ path: join(out, `${lang}-${name}.png`), animations: 'disabled' })
      const locked = page.locator('[data-notice="locked"]')
      const download = async (click) => {
        const [file] = await Promise.all([page.waitForEvent('download'), click()])
        return readFileSync(await file.path())
      }

      // The bare address shows the interface and nothing from the data.
      await page.goto(BASE)
      await locked.waitFor()
      await page.locator('.sidenav nav .navlink').nth(1).click()
      await page.waitForTimeout(500)
      assert.equal(await page.getByText('Weekly sync').count(), 0, `${lang}: data shown without the link`)
      await shot('1-without-link')

      await openWindow(page, BASE, codes.E2E_CODE_BROWSER)
      await page.locator('.sidenav nav .navlink').nth(1).click()
      await page.locator('.hist-item', { hasText: 'Weekly sync' }).click()
      await page.waitForFunction(() => document.querySelector('audio')?.readyState >= 1)
      const source = await page.locator('audio').getAttribute('src')
      assert.match(source, /^\/api\/audio_seg\/1\?t=/, `${lang}: the player needs a signed address`)
      const menu = page.locator('.dl-menu-wrap > button')
      await menu.click()
      const links = page.locator('.dl-menu a')
      await page.waitForFunction(() => [...document.querySelectorAll('.dl-menu a')].every((a) => a.getAttribute('href')))
      assert.match((await download(() => links.nth(0).click())).toString(), /made-up line/)
      await menu.click()
      await page.waitForFunction(() => [...document.querySelectorAll('.dl-menu a')].every((a) => a.getAttribute('href')))
      assert.equal((await download(() => links.nth(2).click())).subarray(0, 4).toString(), 'RIFF')

      await page.locator('.sidenav nav .navlink').nth(3).click()
      const row = page.locator('.lib-row', { hasText: 'plan.txt' })
      await row.hover()
      await page.waitForFunction(() => document.querySelector('.lib-row a.lib-act')?.getAttribute('href'))
      assert.equal((await download(() => row.locator('a.lib-act').click())).toString(), 'made-up budget plan')
      await row.locator('.ic').click()
      await page.frameLocator('.viewer iframe').getByText('made-up budget plan').waitFor()
      await shot('2-document')
      await page.locator('.viewer-head > button').click()

      await page.locator('.nav-foot .navlink').click()
      await page.locator('.settings-dialog .subtab').nth(3).click()
      const archive = await download(() => page.locator('.settings-dialog .form-row button.primary', { hasText: '.deban' }).click())
      assert.equal(archive.subarray(0, 2).toString(), 'PK')

      // A second tab of the same browser needs no new link.
      const second = await context.newPage()
      await second.goto(BASE)
      await second.locator('.sidenav nav .navlink').nth(1).click()
      await second.locator('.hist-item', { hasText: 'Weekly sync' }).waitFor()
      assert.equal(await second.locator('[data-notice="locked"]').count(), 0)
      await second.close()

      // After a restart the old token is worth nothing.
      await stop(server)
      ;({ server } = await serve(dirs[1]))
      await page.reload()
      await locked.waitFor()
      await shot('3-after-restart')
      assert.deepEqual(errors, [])
      console.log(`${lang}: passed`)
    } finally {
      await context.close()
      await stop(server)
      for (const dir of dirs) rmSync(dir, { recursive: true, force: true })
    }
  }
} finally {
  await browser.close()
}
console.log('screenshots:', out)
