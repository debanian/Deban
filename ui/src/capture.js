import workletUrl from './pcm-processor.js?url&no-inline'
import { authFetch } from './auth.js'

// A busy computer falls behind, the more so while a meeting is starting. Wait for
// it, but give up before the server does so itself (45 s without audio).
const MAX_BACKLOG = 200  // pieces of 0.2 s
const SEND_TIMEOUT = 30000

export async function prepareCapture() {
  if (!navigator.mediaDevices?.getDisplayMedia || !window.AudioContext || !window.AudioWorkletNode) {
    throw new Error('captureUnsupported')
  }
  const context = new AudioContext({ sampleRate: 16000 })
  let display
  let microphone
  let micSource
  let node
  let closed = false

  function disableMic() {
    micSource?.disconnect()
    microphone?.getTracks().forEach((track) => track.stop())
    microphone = null
    micSource = null
  }

  function close() {
    if (closed) return
    closed = true
    disableMic()
    display?.getTracks().forEach((track) => track.stop())
    node?.disconnect()
    void context.close().catch(() => {})
  }

  try {
    const playback = context.resume().catch(() => {})
    display = await navigator.mediaDevices.getDisplayMedia({
      audio: { suppressLocalAudioPlayback: false },
      video: { displaySurface: 'browser' },
    })
    if (!display.getAudioTracks().length) throw new Error('captureNoAudio')
    await playback
    await context.audioWorklet.addModule(workletUrl)
    node = new AudioWorkletNode(context, 'meeting-pcm', {
      numberOfInputs: 2, numberOfOutputs: 1, outputChannelCount: [1],
    })
    context.createMediaStreamSource(display).connect(node, 0, 0)
  } catch (error) {
    close()
    if (error.message === 'captureNoAudio') throw error
    throw new Error('captureDenied')
  }

  async function enableMic(onEnded) {
    if (microphone) return
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (closed) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    microphone = stream
    micSource = context.createMediaStreamSource(stream)
    micSource.connect(node, 0, 1)
    const [track] = stream.getAudioTracks()
    track.addEventListener('ended', () => { disableMic(); onEnded?.() }, { once: true })
  }

  function start(mid, onLost) {
    let pending = Promise.resolve()
    let queued = 0
    let stopping = false
    let flushed
    // 'stalled' means the audio could not be delivered; otherwise sharing ended.
    const lost = (reason) => {
      if (closed || stopping) return
      close()
      onLost(reason)
    }
    display.getTracks().forEach((track) => track.addEventListener('ended', () => lost(), { once: true }))
    node.port.onmessage = ({ data }) => {
      if (data === 'flushed') { flushed?.(); return }
      if (closed) return
      if (queued >= MAX_BACKLOG && !stopping) { lost('stalled'); return }
      queued += 1
      pending = pending.then(async () => {
        if (closed) return
        const response = await authFetch(`/api/meeting/${mid}/capture`, {
          method: 'POST', headers: { 'Content-Type': 'application/octet-stream' },
          body: data, signal: AbortSignal.timeout(SEND_TIMEOUT),
        })
        if (!response.ok) lost()
      }).catch(() => lost('stalled')).finally(() => { queued -= 1 })
    }
    if (display.getTracks().some((track) => track.readyState === 'ended')) queueMicrotask(() => lost())
    else node.connect(context.destination)
    return {
      close,
      enableMic,
      disableMic,
      async stop() {
        if (closed || stopping) return
        stopping = true
        await new Promise((resolve) => {
          const timer = setTimeout(resolve, 500)
          flushed = () => { clearTimeout(timer); resolve() }
          node.port.postMessage('flush')
        })
        node.port.onmessage = null
        const deadline = AbortSignal.timeout(SEND_TIMEOUT)
        await Promise.race([pending, new Promise((resolve) => deadline.addEventListener('abort', resolve, { once: true }))])
        close()
      },
    }
  }

  return { start, close, enableMic }
}
