// Starts the installed Windows app and checks access from inside its window and
// from outside. Needs a Windows machine with the app installed:
//
//   node tests/ui_e2e/windows_shell.mjs <path to Deban.exe>
//
// The window is inspected through WebView2's debugging port. The app passes its
// own browser arguments, so the port is turned on with WebView2's registry
// override, for this run only. Model downloads are sent to a dead proxy.
import { spawn, execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'

const root = resolve(import.meta.dirname, '../..')
const { chromium } = createRequire(join(root, 'ui/package.json'))('playwright')
const exe = resolve(process.argv[2])
assert.ok(existsSync(exe), `no app at ${exe}`)
const data = join(mkdtempSync(join(tmpdir(), 'deban-shell-')), 'data')
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
// An installation that has finished the first-run setup, so the window shows the app.
mkdirSync(data, { recursive: true })
writeFileSync(join(data, 'config.json'), JSON.stringify({ desktop_onboarded: true }))

const POLICY = 'HKCU\\Software\\Policies\\Microsoft\\Edge\\WebView2\\AdditionalBrowserArguments'
const NAME = exe.split(/[\\/]/).pop()
execFileSync('reg', ['add', POLICY, '/v', NAME, '/t', 'REG_SZ', '/d', '--remote-debugging-port=9222', '/f'])

const app = spawn(exe, [], {
  env: {
    ...process.env, MC_DATA_DIR: data, HF_HUB_OFFLINE: '1',
    HTTPS_PROXY: 'http://127.0.0.1:9', HTTP_PROXY: 'http://127.0.0.1:9', NO_PROXY: '127.0.0.1,localhost',
  },
  stdio: 'ignore',
})

const hide = (text) => text.replace(/code=[0-9a-f]{8,}/g, 'code=…')
const seen = { connected: 0, pages: new Set(), error: '' }

// What to look at when the window does not get there.
const diagnose = () => {
  const run = (command) => {
    try { return execFileSync('powershell', ['-NoProfile', '-Command', command], { encoding: 'utf8' }) } catch (e) { return String(e) }
  }
  console.log('app exit code:', app.exitCode)
  console.log('debugging port connections:', seen.connected, 'pages:', [...seen.pages].map(hide), 'last error:', seen.error.split('\n')[0])
  console.log(run("Get-CimInstance Win32_Process | Where-Object Name -match 'deban|python|webview2' | Select-Object ProcessId,ParentProcessId,Name | Format-Table | Out-String"))
  console.log(run("Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -ErrorAction SilentlyContinue | Select-Object LocalPort,OwningProcess | Format-Table | Out-String"))
  console.log(run("Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | Select-Object -First 1 -ExpandProperty CommandLine"))
  const log = join(process.env.LOCALAPPDATA, 'Deban', 'logs', 'backend.log')
  console.log('backend.log:', existsSync(log) ? hide(readFileSync(log, 'utf8')).split('\n').slice(-40).join('\n') : 'missing')
}

const findPage = async () => {
  for (let i = 0; i < 240; i++) {
    if (app.exitCode !== null) break
    try {
      const browser = await chromium.connectOverCDP('http://127.0.0.1:9222', { timeout: 5000 })
      seen.connected += 1
      const pages = browser.contexts().flatMap((c) => c.pages())
      pages.forEach((p) => seen.pages.add(p.url()))
      const page = pages.find((p) => /^http:\/\/127\.0\.0\.1:\d+\/$/.test(p.url()))
      if (page) return page
      await browser.close()
    } catch (e) { seen.error = String(e) }
    await sleep(1000)
  }
  diagnose()
  throw new Error('the window never loaded the local service')
}

try {
  const page = await findPage()
  const base = new URL(page.url()).origin
  await page.locator('.sidenav').first().waitFor({ timeout: 60_000 })
  await sleep(3000)
  assert.equal(new URL(page.url()).search, '', 'the launch code is still in the address')

  const token = await page.evaluate(() => localStorage.getItem('deban_token'))
  assert.ok(token && token.length >= 43, 'the window has no token')
  assert.equal(await page.locator('[data-notice="locked"]').count(), 0, 'the window is locked out')
  const inside = await page.evaluate(async () => (await fetch('/api/history', {
    headers: { Authorization: `Bearer ${localStorage.getItem('deban_token')}` } })).status)
  assert.equal(inside, 200)
  console.log('window: loaded through the launch code and can use the service')

  const call = (path, opts = {}) => fetch(base + path, opts)
  const requests = [['GET', '/api/history'], ['GET', '/api/status'], ['GET', '/events'], ['GET', '/api/export'],
                    ['GET', '/api/audio/1'], ['GET', '/api/ai/connection'], ['GET', '/docs'],
                    ['POST', '/api/meeting/start'], ['POST', '/api/meeting/1/rename'], ['DELETE', '/api/meeting/1'],
                    ['POST', '/api/signed-url']]
  for (const headers of [{}, { Authorization: `Bearer ${'x'.repeat(43)}` }]) {
    for (const [method, path] of requests) {
      const r = await call(path, { method, headers: { 'Content-Type': 'application/json', ...headers },
                                   body: method === 'POST' ? JSON.stringify({ consent: true, title: 'x', url: '/api/audio/1' }) : undefined })
      assert.equal(r.status, 401, `${method} ${path} was answered`)
    }
  }
  console.log(`outside: ${requests.length} requests refused without a token and with a wrong one`)

  const ours = { Authorization: `Bearer ${token}` }
  const status = await (await call('/api/status', { headers: ours })).json()
  assert.equal(status.state, 'idle', 'a refused request started a meeting')
  const health = await call('/health')
  assert.equal(health.status, 204)
  assert.equal(await health.text(), '')
  assert.equal(await (await call('/open?code=' + 'x'.repeat(64))).text().then((t) => t.includes(token)), false)
  console.log('outside: with the token the service answers; no meeting was started')

  const commands = execFileSync('powershell', ['-NoProfile', '-Command',
    'Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }'], { encoding: 'utf8', maxBuffer: 1 << 24 })
  assert.ok(commands.includes('main.py'), 'the service process was not found')
  assert.ok(!commands.includes(token), 'the token is on a command line')
  assert.ok(!/open\?code=/.test(commands), 'a launch code is on a command line')

  const files = (dir) => existsSync(dir) ? readdirSync(dir).flatMap((n) => {
    const p = join(dir, n)
    return statSync(p).isDirectory() ? files(p) : [p]
  }) : []
  const written = [...files(data), ...files(join(process.env.LOCALAPPDATA, 'Deban', 'logs'))]
  assert.ok(written.length > 0)
  for (const file of written) {
    let content
    try { content = readFileSync(file) } catch { continue }  // held open by the service
    assert.ok(!content.includes(token), `the token is in ${file}`)
    assert.ok(!content.includes('open?code='), `a launch code is in ${file}`)
  }
  console.log(`no token or code on a command line or in ${written.length} data and log files`)
  console.log('passed')
} finally {
  try { execFileSync('taskkill', ['/PID', String(app.pid), '/T', '/F'], { stdio: 'ignore' }) } catch {}
  try { execFileSync('reg', ['delete', POLICY, '/v', NAME, '/f'], { stdio: 'ignore' }) } catch {}
}
process.exit(0)
