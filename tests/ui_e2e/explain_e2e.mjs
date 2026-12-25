// Explanations in the user's own language, in a headless browser against
// tests/ui_e2e/explain_server.py. Not part of CI. From the repository root:
//
//   npm --prefix ui ci && npm --prefix ui run build
//   node tests/ui_e2e/explain_e2e.mjs <screenshot-directory>
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'
import { authorised, launchCodes, openWindow } from './access.mjs'

const root = resolve(import.meta.dirname, '../..')
const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright')
const out = resolve(process.argv[2] || join(tmpdir(), 'deban-explain-screenshots'))
mkdirSync(out, { recursive: true })
const python = process.env.PYTHON || join(root, '.venv/bin/python')
const PORT = Number(process.env.E2E_PORT || 28766)
const BASE = `http://127.0.0.1:${PORT}`

async function serve(dir, env) {
  const codes = launchCodes()
  const server = spawn(python, [join(root, 'tests/ui_e2e/explain_server.py')], {
    env: { ...process.env, MC_DATA_DIR: join(dir, 'data'), HOME: dir, XDG_DATA_HOME: join(dir, 'xdg'),
           MC_PORT: String(PORT), HF_HUB_OFFLINE: '1', ...codes, ...env },
    stdio: ['ignore', 'ignore', 'inherit'],
  })
  for (let i = 0; i < 300; i++) {
    if (server.exitCode !== null) throw new Error('test server exited')
    try { if ((await fetch(`${BASE}/health`)).ok) return { server, codes, call: await authorised(BASE, codes.E2E_CODE_SCRIPT) } } catch {}
    await new Promise((r) => setTimeout(r, 200))
  }
  throw new Error('test server did not start')
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })
// [interface, meeting, explanation expected, readings expected]
const RUNS = [['zh', 'ja', true, true], ['zh-Hant', 'ja', true, true], ['en', 'ja', true, true],
              ['ja', 'ja', false, false], ['ja', 'en', true, false], ['zh', 'ja', true, true, 'markup']]
try {
  for (const [ui, src, explained, ruby, markup] of RUNS) {
    const name = `${ui}-meeting-${src}${markup ? '-markup' : ''}`
    const dir = mkdtempSync(join(tmpdir(), 'deban-e2e-'))
    const { server, codes, call } = await serve(dir, { UI_LANG: ui, SRC_LANG: src, ...(markup ? { MARKUP: '1' } : {}) })
    const context = await browser.newContext({ viewport: { width: 1280, height: 860 } })
    try {
      await context.addInitScript((lang) => {
        localStorage.setItem('mc_ui', lang)
        localStorage.setItem('iv_reply_open', '0')
        const fake = () => Promise.resolve(new AudioContext().createMediaStreamDestination().stream)
        navigator.mediaDevices.getDisplayMedia = fake
        navigator.mediaDevices.getUserMedia = fake
      }, ui)
      const page = await context.newPage()
      const errors = []
      page.on('pageerror', (e) => errors.push(String(e)))
      page.on('dialog', (d) => { errors.push('script ran: ' + d.message()); d.dismiss() })
      page.on('request', (r) => { if (!r.url().startsWith(BASE) && !/^(data|blob):/.test(r.url())) errors.push('external request ' + r.url()) })
      const shot = (step) => markup ? null : page.screenshot({ path: join(out, `${name}-${step}.png`), animations: 'disabled' })
      const counts = async () => (await call('/__test')).json()

      await openWindow(page, BASE, codes.E2E_CODE_BROWSER)
      await page.locator('.start-btn').click()
      await page.locator('.live').waitFor()
      // Alerts raised while the page is still connecting are not popped up.
      await page.waitForTimeout(2000)
      await call('/__test/say')

      const card = page.locator('.iv-card:not(.pending)')
      await card.waitFor({ timeout: 8000 })
      if (explained) {
        // The card is complete on the original fields before the explanation exists.
        assert.equal(await card.locator('.ask-native').count(), 0, `${name}: explanation was not late`)
        assert.equal((await counts()).explanation_sent_at, null)
        await shot('1-alert-before-explanation')
        await card.locator('.ask-native').waitFor({ timeout: 8000 })
      } else {
        await page.waitForTimeout(3000)
        assert.equal(await page.locator('.ask-native, .reply-meaning, ruby').count(), 0, name)
      }
      if (ruby) await card.locator('ruby rt').first().waitFor({ timeout: 30000 })
      await shot('2-alert-collapsed')
      await card.locator('.rs-head').click()
      await card.locator('.reply-ex').waitFor()
      if (explained) await card.locator('.reply-meaning').waitFor()
      if (ruby) {
        await card.locator('.reply-ex ruby rt').first().waitFor({ timeout: 30000 })
        assert.deepEqual(await card.locator('.reply-ex rt').allInnerTexts(), ['かくにん', 'れんらく'])
      } else {
        assert.equal(await page.locator('ruby').count(), 0, `${name}: unexpected readings`)
      }
      await shot('3-alert-reply')
      if (markup) {
        assert.equal(await page.locator('.ask-native b, .reply-meaning img').count(), 0)
        assert.match(await card.locator('.ask-native').innerText(), /<b onclick/)
        assert.match(await card.locator('.reply-meaning').innerText(), /<img src=x/)
      }

      // One request for the alert with its explanation, one for the other attitudes.
      await page.waitForTimeout(1500)
      assert.deepEqual((await counts()).requests.filter((r) => r[0] !== 'other'),
        [['alert', explained], ['stances', false]], name)

      await call('/api/meeting/end', { method: 'POST' })
      let meeting
      for (let i = 0; i < 100 && !meeting; i++) {
        meeting = (await (await call('/api/history')).json()).find((m) => m.status === 'done')
        await page.waitForTimeout(200)
      }
      assert.ok(meeting, `${name}: meeting was not archived`)
      await page.locator('.sidenav nav .navlink').nth(1).click()
      await page.getByText(meeting.title).first().click()
      await page.locator('.ref-point').first().waitFor()
      assert.equal(await page.locator('.ref-point .native').count(), explained ? 2 : 0, name)
      await page.locator('.ref-point').first().scrollIntoViewIfNeeded()
      await shot('4-summary')
      assert.equal((await counts()).requests.filter((r) => r[0] === 'summary').length, 1, name)
      assert.deepEqual(errors, [])
      console.log(`${name}: passed`)
    } finally {
      await context.close()
      const gone = new Promise((r) => server.once('exit', r))
      server.kill()
      await gone
      rmSync(dir, { recursive: true, force: true })
    }
  }
} finally {
  await browser.close()
}
console.log('screenshots:', out)
