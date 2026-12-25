// Run with `node --test tests/ui_capture.test.mjs` (also run by test_ui_consent.py).
import test from 'node:test'
import assert from 'node:assert/strict'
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
