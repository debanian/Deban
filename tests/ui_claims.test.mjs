// Sentences in the README and the changelog about the interface.
// Run with `node --test tests/ui_claims.test.mjs` (also run by test_ui_consent.py).
import test from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { isImeKey } from '../ui/src/keyboard.js'

// “Confirming an input method candidate with Enter no longer submits the field.”
test('Enter during composition, or right after it as WebKit sends it, is the input method\'s', () => {
  assert.equal(isImeKey({ key: 'Enter', isComposing: true, keyCode: 229 }), true)
  // WebKit: compositionend has already fired, only the key code still says so.
  assert.equal(isImeKey({ key: 'Enter', isComposing: false, keyCode: 229 }), true)
  assert.equal(isImeKey({ nativeEvent: { key: 'Enter', isComposing: true, keyCode: 13 } }), true)
  assert.equal(isImeKey({ nativeEvent: { key: 'Enter', isComposing: false, keyCode: 13 } }), false)
})

test('every place where Enter submits typed text asks first', () => {
  const src = new URL('../ui/src/', import.meta.url)
  // Neither is a text field: the box that splits a line, and the onboarding buttons.
  const notTextFields = [/e\.key === 'Enter' && cutOk/, /e\.type === 'keydown'/]
  const unguarded = []
  let handlers = 0
  for (const file of readdirSync(src, { recursive: true }).filter((f) => f.endsWith('.jsx'))) {
    const lines = readFileSync(new URL(file.replaceAll('\\', '/'), src), 'utf8').split('\n')
    lines.forEach((line, i) => {
      if (!line.includes("'Enter'") || notTextFields.some((p) => p.test(line))) return
      handlers++
      if (!lines.slice(Math.max(0, i - 1), i + 1).join('\n').includes('isImeKey(')) unguarded.push(`${file}:${i + 1}`)
    })
  }
  assert.ok(handlers >= 8, `only ${handlers} handlers found`)
  assert.deepEqual(unguarded, [])
})

// “identify your own microphone channel”: capture.js connects the shared tab to
// the first input and the microphone to the second.
test('a web capture sends the shared audio first and the microphone second', () => {
  let Processor
  const sent = []
  const Base = class { constructor() { this.port = { postMessage: (data) => sent.push(data) } } }
  new Function('AudioWorkletProcessor', 'registerProcessor',
    readFileSync(new URL('../ui/src/pcm-processor.js', import.meta.url), 'utf8'))(Base, (_, cls) => { Processor = cls })
  const block = (value) => [new Float32Array(3200).fill(value)]
  const output = [[new Float32Array(3200)]]
  const node = new Processor()
  node.process([block(0.25), block(0.5)], output)
  node.process([block(0.25), []], output) // microphone switched off
  const frames = sent.map((data) => [new Int16Array(data, 0, 1)[0], new Int16Array(data, 2, 1)[0]])
  assert.deepEqual(frames, [[8192, 16384], [8192, 0]])
  const capture = readFileSync(new URL('../ui/src/capture.js', import.meta.url), 'utf8')
  assert.match(capture, /createMediaStreamSource\(display\)\.connect\(node, 0, 0\)/)
  assert.match(capture, /micSource\.connect\(node, 0, 1\)/)
})
