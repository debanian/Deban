// Run with `node --test tests/ui_capture.test.mjs` (also run by test_ui_consent.py).
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { CAPTURE_STRINGS } from '../ui/src/captureStrings.js'
import { macBridge, openScreenRecordingSettings } from '../ui/src/macShell.js'

test('every interface language has every string', () => {
  assert.deepEqual(Object.keys(CAPTURE_STRINGS).sort(), ['en', 'ja', 'zh', 'zh-Hant'])
  const keys = Object.keys(CAPTURE_STRINGS.en).sort()
  for (const [lang, strings] of Object.entries(CAPTURE_STRINGS)) {
    assert.deepEqual(Object.keys(strings).sort(), keys, lang)
    for (const key of keys) assert.ok(strings[key].trim(), `${lang}.${key}`)
  }
})

test('a browser and the Windows shell have no Mac bridge', () => {
  assert.equal(macBridge(), undefined)
})

test('Deban is put in the list before its settings page opens', async () => {
  const sent = []
  await openScreenRecordingSettings({ postMessage: async (action) => { sent.push(action) } })
  assert.deepEqual(sent, ['screen', 'screenSettings'])
})

test('the settings page still opens when asking fails, and a failure to open is reported', async () => {
  const sent = []
  const bridge = { postMessage: async (action) => { sent.push(action); throw new Error('Unable to open System Settings') } }
  await assert.rejects(openScreenRecordingSettings(bridge))
  assert.deepEqual(sent, ['screen', 'screenSettings'])
})

// capture.js with the browser around it replaced. The import of the worklet is Vite's.
const source = readFileSync(new URL('../ui/src/capture.js', import.meta.url), 'utf8')
  .replace(/^import workletUrl .*$/m, "const workletUrl = 'worklet'")
  // A data: module cannot resolve a relative import.
  .replace("'./auth.js'", JSON.stringify(new URL('../ui/src/auth.js', import.meta.url).href))
const { prepareCapture } = await import(`data:text/javascript,${encodeURIComponent(source)}`)

async function meeting(send) {
  const port = { postMessage() {} }
  const track = Object.assign(new EventTarget(), { readyState: 'live', stop() {} })
  globalThis.window = { AudioContext: class {}, AudioWorkletNode: class {} }
  globalThis.AudioContext = class {
    audioWorklet = { addModule: async () => {} }
    resume = async () => {}
    close = async () => {}
    createMediaStreamSource = () => ({ connect() {} })
  }
  globalThis.AudioWorkletNode = class { port = port; connect() {}; disconnect() {} }
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { mediaDevices: {
    getDisplayMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }),
  } } })
  const sent = []
  const lost = []
  globalThis.fetch = async () => { sent.push(1); return send() }
  const capture = await prepareCapture()
  return { sent, lost, track,
    // Pieces queued before the meeting started arrive all at once, as these do.
    async deliver(pieces) {
      capture.start(1, (reason) => lost.push(reason))
      for (let i = 0; i < pieces; i++) port.onmessage({ data: new ArrayBuffer(4) })
      await new Promise((resolve) => setTimeout(resolve, 20))
    } }
}
const ok = () => ({ ok: true })

test('a meeting that took 30 seconds to start is kept, and all its audio is sent', async () => {
  const it = await meeting(ok)
  await it.deliver(150)
  assert.deepEqual(it.lost, [])
  assert.equal(it.sent.length, 150)
})

test('a backlog past 40 seconds ends the meeting as stalled', async () => {
  const it = await meeting(ok)
  await it.deliver(201)
  assert.deepEqual(it.lost, ['stalled'])
})

test('a send that fails or times out ends the meeting as stalled', async () => {
  const it = await meeting(() => Promise.reject(new DOMException('', 'TimeoutError')))
  await it.deliver(1)
  assert.deepEqual(it.lost, ['stalled'])
})

test('a meeting the server no longer has, or sharing that stops, is not a stall', async () => {
  const gone = await meeting(() => ({ ok: false }))
  await gone.deliver(1)
  assert.deepEqual(gone.lost, [undefined])
  const stopped = await meeting(ok)
  await stopped.deliver(0)
  stopped.track.dispatchEvent(new Event('ended'))
  assert.deepEqual(stopped.lost, [undefined])
})
