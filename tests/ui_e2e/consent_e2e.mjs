// Drives the built interface in a headless browser against tests/ui_e2e/server.py
// and takes the screenshots. Not part of CI (it needs a browser). From the root:
//
//   npm --prefix ui ci && npm --prefix ui run build
//   node tests/ui_e2e/consent_e2e.mjs <screenshot-directory>
//
// Browser capture APIs are replaced by counters, so no permission prompt appears.
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'
import { authorised, launchCodes, openWindow } from './access.mjs'

const root = resolve(import.meta.dirname, '../..')
const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright')
const out = resolve(process.argv[2] || join(tmpdir(), 'deban-consent-screenshots'))
mkdirSync(out, { recursive: true })
const python = process.env.PYTHON || join(root, '.venv/bin/python')
const PORT = Number(process.env.E2E_PORT || 28765)
const BASE = `http://127.0.0.1:${PORT}`

async function serve(dir) {
  const codes = launchCodes()
  const server = spawn(python, [join(root, 'tests/ui_e2e/server.py')], {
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

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] })
try {
  for (const lang of ['zh', 'ja', 'en', 'zh-Hant']) {
    const dir = mkdtempSync(join(tmpdir(), 'deban-e2e-'))
    const { server, codes, call } = await serve(dir)
    const context = await browser.newContext({ viewport: { width: 1280, height: 860 }, locale: lang === 'zh-Hant' ? 'zh-TW' : lang })
    try {
      await context.addInitScript((ui) => {
        localStorage.setItem('mc_ui', ui)
        window.__captureCalls = 0
        const fake = () => { window.__captureCalls++; return Promise.resolve(new AudioContext().createMediaStreamDestination().stream) }
        navigator.mediaDevices.getDisplayMedia = fake
        navigator.mediaDevices.getUserMedia = fake
      }, lang)
      const page = await context.newPage()
      page.setDefaultTimeout(120_000) // the machine running this may be busy
      const errors = []
      page.on('pageerror', (e) => errors.push(String(e)))
      // Nothing outside this machine may be requested by the interface.
      page.on('request', (r) => { if (!r.url().startsWith(BASE) && !/^(data|blob):/.test(r.url())) errors.push('external request ' + r.url()) })

      const dialog = (kind) => page.locator(`.consent-dialog[data-consent="${kind}"]`)
      const shot = (name) => page.screenshot({ path: join(out, `${lang}-${name}.png`), animations: 'disabled' })
      const counts = async () => (await call('/__test')).json()
      const untouched = async (step) => {
        assert.equal((await counts()).meetings_started, 0, `${lang}: ${step}: a meeting started`)
        assert.equal(await page.evaluate(() => window.__captureCalls), 0, `${lang}: ${step}: capture was requested`)
      }
      const meetingText = async () => (await counts()).ai_requests.filter((b) => !b.includes('Connection test.')).length

      await openWindow(page, BASE, codes.E2E_CODE_BROWSER)
      // An already connected user sees the notice before anything is sent.
      await dialog('ai').waitFor()
      await shot('1-ai-notice-existing-connection')
      assert.match(await dialog('ai').innerText(), /OpenAI/)
      await dialog('ai').locator('button.ghost').click()
      await page.locator('.start-btn').waitFor()
      // New installation: saving recordings is off.
      assert.equal(await page.locator('.meeting-record-row input').isChecked(), false)
      await shot('2-start-panel-recording-off')

      await page.locator('.start-btn').click()
      await dialog('ai').waitFor()
      await untouched('AI notice')
      await dialog('ai').locator('button.primary').click()
      await dialog('voiceprint').waitFor()
      await untouched('voiceprint dialog')
      await shot('3-voiceprint-consent')
      await dialog('voiceprint').locator('button.ghost').click()
      await dialog('recording').waitFor()
      await untouched('recording dialog')
      await shot('4-recording-consent')
      await dialog('recording').locator('.consent-check input').check()
      await dialog('recording').locator('button.ghost').click()
      await untouched('cancel')

      // Cancel did not save "do not remind me". Escape and Enter do not agree either.
      await page.locator('.start-btn').click()
      await dialog('recording').waitFor()
      await page.keyboard.press('Escape')
      await untouched('escape')
      await page.locator('.start-btn').focus()
      await page.keyboard.press('Enter')
      await dialog('recording').waitFor()
      await page.keyboard.press('Enter')
      await dialog('recording').waitFor({ state: 'detached' })
      await untouched('enter on the focused safe button')

      await page.locator('.start-btn').click()
      await dialog('recording').locator('button.primary').click()
      await page.locator('.live').waitFor()
      assert.equal((await counts()).meetings_started, 1)
      assert.ok(await page.evaluate(() => window.__captureCalls) >= 1)
      await call('/api/meeting/end', { method: 'POST' })
      await page.locator('.start-btn').waitFor()

      await page.locator('.nav-foot .navlink').click()
      const settings = page.locator('.settings-dialog')
      await settings.locator('[data-setting="voiceprint"]').waitFor()
      const voiceprint = settings.locator('[data-setting="voiceprint"] input')
      assert.equal(await voiceprint.isChecked(), false)
      await shot('5-settings')
      await settings.locator('[data-setting="voiceprint"] .switch').click()
      await dialog('voiceprint').waitFor()
      await shot('6-voiceprint-from-settings')
      await page.keyboard.press('Escape')
      await dialog('voiceprint').waitFor({ state: 'detached' })
      assert.equal(await voiceprint.isChecked(), false)

      // Saving another provider names it first; declining saves nothing.
      await settings.locator('.subtab').nth(1).click()
      await settings.locator('.ai-settings select').waitFor()
      await shot('7a-ai-settings')
      await settings.locator('.ai-settings select').selectOption('anthropic')
      await settings.locator('.ai-settings input[type=password]').fill('fixture-key')
      // Testing the connection sends a request too, so it shows the same notice first.
      const before = (await counts()).ai_requests.length
      await settings.locator('.ai-actions button:not(.primary)').first().click()
      await dialog('ai').locator('button.ghost').click()
      await dialog('ai').waitFor({ state: 'detached' })
      assert.equal((await counts()).ai_requests.length, before, `${lang}: a test request left before the notice`)
      await settings.locator('.ai-actions button.primary').click()
      await dialog('ai').waitFor()
      assert.match(await dialog('ai').innerText(), /Anthropic/)
      await shot('7-ai-notice-new-provider')
      await dialog('ai').locator('button.ghost').click()
      assert.equal((await (await call('/api/ai/connection')).json()).provider, 'openai')
      // A server on this computer is not a third party: no notice.
      await settings.locator('.ai-settings select').selectOption('compatible')
      await settings.locator('.ai-settings input[type=url]').fill('http://127.0.0.1:11434/v1')
      await settings.locator('.ai-settings label:not(:has(select)):not(:has(input[type=url])) input').first().fill('local-model')
      await settings.locator('.ai-actions button.primary').click()
      await settings.locator('.ai-status.success').waitFor()
      assert.equal(await dialog('ai').count(), 0)
      await settings.locator('.drawer-x').click()

      await page.locator('.sidenav nav .navlink').nth(2).click()
      await page.locator('[data-action="forget-my-voice"]').waitFor()
      await shot('8-people')

      assert.equal(await meetingText(), 0, `${lang}: unexpected AI traffic`)
      assert.deepEqual(errors, [])
      console.log(`${lang}: passed`)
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
