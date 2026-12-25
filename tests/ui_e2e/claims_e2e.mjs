// Walks through History and the start panel in a headless browser, against
// tests/ui_e2e/claims_server.py. Not part of CI (it needs a browser). From the root:
//
//   npm --prefix ui ci && npm --prefix ui run build
//   node tests/ui_e2e/claims_e2e.mjs            # BROWSER=webkit, BROWSER_PATH=… to choose
//
// Browser capture APIs are replaced, so no permission prompt appears.
import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'
import { authorised, launchCodes, openWindow } from './access.mjs'

const root = resolve(import.meta.dirname, '../..')
const playwright = createRequire(join(root, 'ui/package.json'))('playwright')
const engine = process.env.BROWSER || 'chromium'
const python = process.env.PYTHON || join(root, '.venv/bin/python')
const PORT = Number(process.env.E2E_PORT || 28766)
const BASE = `http://127.0.0.1:${PORT}`

const dir = mkdtempSync(join(tmpdir(), 'deban-claims-e2e-'))
const codes = launchCodes()
const server = spawn(python, [join(root, 'tests/ui_e2e/claims_server.py')], {
  env: { ...process.env, MC_DATA_DIR: join(dir, 'data'), HOME: dir, XDG_DATA_HOME: join(dir, 'xdg'),
         MC_PORT: String(PORT), HF_HUB_OFFLINE: '1', ...codes },
  stdio: ['ignore', 'ignore', 'inherit'],
})
let call
const get = async (path) => (await call(`/api${path}`)).json()
const until = async (read, want, what) => {
  let got
  for (let i = 0; i < 100; i++) {
    got = await read()
    if (want(got)) return got
    await new Promise((r) => setTimeout(r, 100))
  }
  assert.fail(`${what}: ${JSON.stringify(got)}`)
}
const step = (text) => console.log('ok -', text)

let browser
try {
  for (let i = 0; ; i++) {
    if (server.exitCode !== null || i > 300) throw new Error('test server did not start')
    try { if ((await fetch(`${BASE}/health`)).ok) break } catch {}
    await new Promise((r) => setTimeout(r, 200))
  }
  call = await authorised(BASE, codes.E2E_CODE_SCRIPT)
  browser = await playwright[engine].launch({ executablePath: process.env.BROWSER_PATH || undefined })
  const context = await browser.newContext({ viewport: { width: 1280, height: 860 } })
  await context.addInitScript(() => {
    localStorage.setItem('mc_ui', 'en')
    const fake = () => Promise.resolve(new AudioContext().createMediaStreamDestination().stream)
    if (navigator.mediaDevices) Object.assign(navigator.mediaDevices, { getDisplayMedia: fake, getUserMedia: fake })
  })
  const page = await context.newPage()
  page.setDefaultTimeout(60_000)
  const errors = []
  // (Pausing below can cut short the player's own play() call; that one is the test's doing.)
  page.on('pageerror', (e) => { if (!/interrupted by a call to pause/.test(String(e))) errors.push(String(e)) })
  await openWindow(page, BASE, codes.E2E_CODE_BROWSER)
  const nav = (name) => page.locator('.navlink', { hasText: name }).click()

  // --- History: replay, edit, split, notes, search -------------------------
  await nav('History')
  await page.locator('.hist-item', { hasText: 'Planning' }).click()
  const line = (text) => page.locator('.cap', { hasText: text })
  const audio = () => page.locator('.audio-dock audio').evaluate((a) => ({ time: a.currentTime, paused: a.paused }))
  await until(() => page.locator('.audio-dock audio').evaluate((a) => a.readyState), (s) => s >= 1, 'recording did not load')

  await line('予算の話').locator('.jp').click()
  await page.waitForTimeout(500)
  assert.deepEqual(await audio(), { time: 0, paused: true })
  step('clicking the words of a line does not play anything')
  await line('予算の話').locator('.ts').click()
  const playing = await until(audio, (a) => !a.paused && a.time >= 11 && a.time < 14, 'did not play from the line')
  step(`clicking the time of a line plays from there (${playing.time.toFixed(2)} s for a line at 11 s)`)
  await page.locator('.audio-dock audio').evaluate((a) => a.pause())

  await line('最初の発言').hover()
  await line('最初の発言').locator('.edit-btn', { hasText: 'Edit' }).click()
  await page.locator('.modal textarea').first().fill('直した発言です')
  await page.locator('.modal button.primary').click()
  await line('直した発言です').waitFor()
  step('an edited line is saved and shown')

  await line('次回は金曜日').hover()
  await line('次回は金曜日').locator('.edit-btn', { hasText: 'Split' }).click()
  await page.locator('.m-splitbox .sc').nth(3).click()
  await page.locator('.modal button.primary').click()
  await line('金曜日です').waitFor()
  await until(() => page.locator('.cap').count(), (n) => n === 4, 'line was not split')
  step('a line can be split in two')

  await page.locator('.hd-right textarea').first().fill('宿題を確認する')
  await until(async () => (await get('/meeting/1/memo')).memo, (m) => m === '宿題を確認する', 'note not saved')
  step('a note is saved as it is typed')

  await page.locator('.searchwrap input').fill('直した')
  await page.locator('.hist-item', { hasText: 'Planning' }).first().waitFor()
  await page.locator('.searchwrap input').fill('')
  step('search finds the edited words')

  // --- Start panel: materials, priority, carrying a meeting forward ---------
  await nav('Live')
  await page.locator('.start-btn').waitFor()
  await page.getByRole('button', { name: 'Pick previous meeting' }).click()
  await page.locator('.pick-drawer .drawer-body').getByText('Planning', { exact: true }).click()
  await page.locator('.ctx-chip', { hasText: 'Budget notes.txt' }).waitFor()
  await page.locator('.ctx-chip', { hasText: 'Sato' }).waitFor()
  step('picking the previous meeting brings its participant and its document')

  const second = join(dir, 'Agenda.txt')
  writeFileSync(second, 'agenda for the next meeting')
  await page.locator('.start-panel input[type=file]').setInputFiles(second)
  const chip = page.locator('.ctx-chip', { hasText: 'Agenda.txt' })
  await chip.waitFor()
  await chip.locator('.prio-badge').click() // medium -> high
  await chip.locator('.prio-badge').click() // high -> low
  // Capturing in a browser needs Chrome or Edge, so starting a meeting is checked there.
  if (engine === 'chromium') {
    await page.locator('.start-btn').click()
    await page.locator('.live').waitFor()
    const meeting = await until(async () => (await get('/status')).meeting_id, Boolean, 'no meeting started')
    const chosen = await get(`/meeting/${meeting}/contexts`)
    assert.deepEqual(chosen.map((c) => [c.name, c.priority]).sort(), [['Agenda.txt', 0], ['Budget notes.txt', 2]])
    assert.equal((await get(`/meeting/${meeting}`)).meeting.prev_meeting_id, 1)
    step('the meeting keeps the chosen documents, their priorities and the previous meeting')

    // --- Enter while an input method is composing ----------------------------
    const cdp = await context.newCDPSession(page)
    const field = page.locator('input.title-edit')
    const enter = async (code) => {
      const key = { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: code }
      await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...key })
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', ...key })
      await page.waitForTimeout(300)
    }
    await page.locator('h2.editable').click()
    await field.fill('')
    await cdp.send('Input.imeSetComposition', { text: 'よさん', selectionStart: 3, selectionEnd: 3 })
    await enter(229)
    assert.equal(await field.count(), 1, 'Enter submitted while composing')
    await cdp.send('Input.insertText', { text: '予算' })
    await enter(229) // WebKit sends this one after compositionend
    assert.equal(await field.count(), 1, 'the Enter that confirms a candidate submitted')
    await enter(13)
    await field.waitFor({ state: 'detached' })
    await until(async () => (await get(`/meeting/${meeting}`)).meeting.title, (t) => t === '予算', 'title not saved')
    step('Enter that confirms an input method candidate does not submit; the next Enter does')

    await call('/api/meeting/end', { method: 'POST' })
  }

  assert.deepEqual(errors, [])
  console.log(`all passed (${engine})`)
} finally {
  await browser?.close()
  server.kill()
  rmSync(dir, { recursive: true, force: true })
}
