// Every request to the local service carries this run's access token. The page
// receives it by being opened through a one-time link (see app/access.py).

export const token = () => {
  try { return localStorage.getItem('deban_token') || '' } catch { return '' }
}

const listeners = new Set()
let refused = false

export function onRefused(listener) {
  listeners.add(listener)
  if (refused) listener()
  return () => listeners.delete(listener)
}

// fetch with the token. A 401 means this page was not opened through this run's link.
export async function authFetch(url, opts = {}) {
  const headers = new Headers(opts.headers || {})
  headers.set('Authorization', `Bearer ${token()}`)
  const response = await fetch(url, { ...opts, headers })
  if (response.status === 401) {
    refused = true
    listeners.forEach((listener) => listener())
  }
  return response
}

// For what cannot send a header: downloads, the audio player, previews.
export async function signedUrl(url) {
  const response = await authFetch('/api/signed-url', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }),
  })
  return response.ok ? (await response.json()).url : null
}

// The part of EventSource this app uses, over a request that can carry the token.
export function events(url, { onOpen, onError, onMessage, retryMs = 3000 }) {
  const abort = new AbortController()
  let timer = null
  const run = async () => {
    try {
      const response = await authFetch(url, { signal: abort.signal, cache: 'no-store' })
      if (!response.ok) throw new Error(`events ${response.status}`)
      onOpen?.()
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += value
        const blocks = buffer.split('\n\n')
        buffer = blocks.pop()
        for (const block of blocks) {
          const data = block.split('\n').filter((l) => l.startsWith('data: ')).map((l) => l.slice(6)).join('\n')
          if (data) {
            try { onMessage({ data }) } catch (error) { console.error(error) }
          }
        }
      }
    } catch { /* reported below, unless closed on purpose */ }
    if (abort.signal.aborted) return
    onError?.()
    timer = setTimeout(run, retryMs)
  }
  run()
  return { close: () => { abort.abort(); clearTimeout(timer) } }
}
