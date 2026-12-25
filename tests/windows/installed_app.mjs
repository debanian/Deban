// Installs the built Windows installer, starts the installed app and clicks
// through saving and choosing files in its own window, answering the system's
// dialogs. For a throwaway CI runner only: it installs Deban on the machine.
//
//   node tests/windows/installed_app.mjs        (after scripts/build-windows.ps1)
import { execFileSync, spawn, spawnSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'

assert.equal(process.platform, 'win32', 'Windows only')
assert.ok(process.env.CI, 'refusing to install on a machine that is not a CI runner')
const root = resolve(import.meta.dirname, '../..')
const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright')
const work = join(process.env.RUNNER_TEMP, 'deban-installed')
const data = join(work, 'data')
const out = join(work, 'out')
for (const dir of [data, out]) mkdirSync(dir, { recursive: true })
const env = { ...process.env, MC_DATA_DIR: data }
const step = (text) => console.log('ok -', text)
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function until(read, want, what, seconds = 60) {
  let got
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(500)) {
    try { got = await read(); if (want(got)) return got } catch (e) { got = String(e) }
  }
  assert.fail(`${what}: ${JSON.stringify(got)}`)
}

// One finished meeting with a recording and a document, made with the app's code.
execFileSync('uv', ['run', '--frozen', 'python', '-c', `
import wave
from app import config, consent, db
from app.context import files
config.ensure_dirs()
config.update({"desktop_onboarded": True})
consent.set_voiceprint(False)
consent.set_recording_notice(False)
doc = config.DATA_DIR / "seed.txt"
doc.write_text("budget planning notes", encoding="utf-8")
files.add_file(str(doc), "Budget notes.txt")
mid = db.insert("meetings", {"title": "Planning", "started_at": db.now() - 3600, "created_at": db.now(), "status": "done", "duration": 3})
db.insert("utterances", {"meeting_id": mid, "speaker_id": -1, "start_time": 1, "end_time": 2, "ts": db.now(), "text": "次回は金曜日です"})
audio = config.DATA_DIR / "audio" / "seed.wav"
audio.parent.mkdir(exist_ok=True)
with wave.open(str(audio), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(16000 * 2 * 3))
db.insert("audio_segments", {"meeting_id": mid, "path": str(audio), "start_off": 0, "duration": 3})
db.execute("UPDATE meetings SET audio_path=? WHERE id=?", (str(audio), mid))
`], { cwd: root, env, stdio: 'inherit' })

const bundle = join(root, 'src-tauri/target/release/bundle/nsis')
const installer = readdirSync(bundle).find((f) => f.endsWith('.exe'))
assert.equal(spawnSync(join(bundle, installer), ['/S'], { stdio: 'inherit' }).status, 0, 'installer failed')
const installed = join(process.env.LOCALAPPDATA, 'Deban')
const exe = await until(() => readdirSync(installed).find((f) => f.endsWith('.exe') && !/^uninstall/i.test(f)),
  Boolean, 'installed program not found')
step(`the installer ran silently and put ${exe} under %LOCALAPPDATA%\\Deban`)

// The app sets its own browser arguments, so the port to drive its window is opened
// with WebView2's policy for this program. An environment variable is ignored.
for (const hive of ['HKLM', 'HKCU']) {
  execFileSync('reg', ['add', `${hive}\\SOFTWARE\\Policies\\Microsoft\\Edge\\WebView2\\AdditionalBrowserArguments`,
    '/v', exe, '/t', 'REG_SZ', '/d', '--remote-debugging-port=9333', '/f'])
}
const app = spawn(join(installed, exe), [], { env, stdio: 'ignore' })
const answer = (title, keys) => new Promise((done, failed) => {
  const child = spawn('powershell', ['-NoProfile', '-File', join(import.meta.dirname, 'answer_dialog.ps1'), title, keys],
    { stdio: 'inherit' })
  child.on('exit', (code) => code === 0 ? done() : failed(new Error(`the dialog titled “${title}” was not answered`)))
})

try {
  const browser = await until(() => chromium.connectOverCDP('http://127.0.0.1:9333'), (b) => b?.contexts, 'no window to drive', 120)
  const page = await until(() => browser.contexts()[0].pages().find((p) => p.url().startsWith('http://127.0.0.1:')),
    Boolean, 'the window never showed the local service', 180)
  page.setDefaultTimeout(60_000)
  // Read from inside the window, with the token it was given when it opened.
  const read = (path) => page.evaluate(async (path) => (await fetch(path, {
    headers: { Authorization: `Bearer ${localStorage.getItem('deban_token')}` } })).json(), path)
  // Attaching takes over downloads; give them back to the app, whose save window is the thing under test.
  await (await browser.newBrowserCDPSession()).send('Browser.setDownloadBehavior', { behavior: 'default' })
  await page.locator('.start-btn').waitFor()
  const home = page.url()
  const status = await read('/api/status')
  step(`the installed app started its own backend and shows the interface (version ${status.version})`)

  const nav = (name) => page.locator('.navlink', { hasText: name }).click()
  const stillDeban = async () => {
    assert.equal(page.url(), home)
    await page.locator('.sidenav').waitFor()
  }
  // Clicks something that opens a system dialog, and answers it.
  const through = async (title, keys, locator) => {
    const answered = answer(title, keys)
    await Promise.all([answered, locator.click()])
  }
  const saved = (path) => until(() => statSync(path).size, (n) => n > 0, `${path} was not written`)

  await nav('History')
  await page.locator('.hist-item', { hasText: 'Planning' }).click()
  // The menu's links get their signed address just after it opens, and a click before
  // that does nothing. A person is slower than that; this script is not.
  const downloadLink = async (item) => {
    await page.getByRole('button', { name: 'Download' }).click()
    const opened = Date.now()
    const link = page.locator('.dl-menu a[href]', { hasText: item })
    await link.waitFor({ timeout: 5000 })
    step(`the ${item} link had its address after ${Date.now() - opened} ms`)
    return link
  }
  const download = async (item, path) => {
    await through('Save Deban file', `${path}{ENTER}`, await downloadLink(item))
    await saved(path)
    await stillDeban()
  }
  await download('Markdown', join(out, 'meeting.md'))
  assert.match(readFileSync(join(out, 'meeting.md'), 'utf8'), /次回は金曜日です/)
  step('History → Markdown opens a save window and the file has the transcript')
  await download('SRT', join(out, 'meeting.srt'))
  assert.match(readFileSync(join(out, 'meeting.srt'), 'utf8'), /-->[\s\S]*次回は金曜日です/)
  step('History → SRT is saved where chosen')
  await download('Audio', join(out, 'meeting.wav'))
  assert.equal(readFileSync(join(out, 'meeting.wav')).subarray(0, 4).toString(), 'RIFF')
  step('History → Audio is saved where chosen')

  await through('Save Deban file', '{ESC}', await downloadLink('Markdown'))
  await stillDeban()
  step('cancelling the save window leaves the app as it was')

  await nav('Library')
  const upload = join(out, 'agenda.txt')
  writeFileSync(upload, 'agenda for the next meeting')
  await through('Open', `${upload}{ENTER}`, page.getByRole('button', { name: 'Upload' }))
  await page.getByText('agenda.txt').first().waitFor()
  step('Library → Upload opens a file window and adds the chosen file')

  await page.locator('.nav-foot .navlink').click()
  const settings = page.locator('.settings-dialog')
  await settings.getByText('Data & backup').click()
  const archive = join(out, 'all.deban')
  await through('Save Deban archive', `${archive}{ENTER}`, settings.getByRole('button', { name: 'Download .deban archive' }))
  await saved(archive)
  assert.equal(readFileSync(archive).subarray(0, 2).toString(), 'PK')
  step('Settings → Download .deban archive is saved where chosen')
  await through('Open', `${archive}{ENTER}`, settings.locator('input[type=file][accept=".deban,.zip"]'))
  await settings.getByText(/Imported 0 meetings \(1 already present skipped\)/).waitFor()
  step('Settings → Import an archive reads the chosen file')

  const models = await until(() => read('/api/models/status'),
    (m) => Object.values(m.ready || {}).length > 0 && Object.values(m.ready).every(Boolean), 'speech model not ready', 900)
  step(`the speech model downloaded and loaded on this machine (${JSON.stringify(models.ready)})`)

  const name = exe.replace(/\.exe$/i, '')
  execFileSync('powershell', ['-NoProfile', '-Command', `(Get-Process -Id ${app.pid}).CloseMainWindow() | Out-Null`])
  await sleep(3000)
  assert.equal(app.exitCode, null, 'closing the window ended the program')
  assert.equal((await read('/api/status')).version, status.version)
  step(`closing the window keeps ${name} and its backend running`)
  console.log('all passed')
} catch (error) {
  spawnSync('powershell', ['-NoProfile', '-File', join(import.meta.dirname, 'screenshot.ps1'), join(work, 'failure.png')])
  const log = join(process.env.LOCALAPPDATA, 'Deban')
  if (existsSync(log)) console.log(readdirSync(log))
  throw new Error(String(error?.stack || error).replace(/([?&](?:amp;)?t=)[0-9a-f.]+/g, '$1…'))
} finally {
  spawnSync('taskkill', ['/PID', String(app.pid), '/T', '/F'], { stdio: 'ignore' })
}
process.exit(0)
