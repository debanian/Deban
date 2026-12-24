// The order of everything that has to be shown before a meeting may capture audio.
// Dialogs and requests are passed in, so this runs under `node --test` as well.
//
// `ask(kind, data)` resolves to { ok, checked } for an answered dialog and to
// null when it is dismissed. Dismissing never counts as an answer.

// true: acknowledged, false: declined for now, null: dismissed or not saved.
export async function aiNotice({ post, ask }, service) {
  const answer = await ask('ai', service)
  if (!answer) return null
  if (answer.ok && !await post('/consent/ai', { provider: service.provider, base_url: service.base_url })) return null
  return answer.ok
}

// true: enabled, false: not enabled, null: dismissed or not saved.
export async function voiceprintChoice({ post, ask }) {
  const answer = await ask('voiceprint')
  if (!answer) return null
  return await post('/consent', { voiceprint: answer.ok }) ? answer.ok : null
}

// Resolves true only when the meeting may start.
export async function confirmBeforeStart(io) {
  const state = await io.api('/consent')
  if (!state) return false
  if (state.ai && await aiNotice(io, state.ai) === null) return false
  if (state.voiceprint === 'undecided' && await voiceprintChoice(io) === null) return false
  if (state.recording_notice) {
    // Last on purpose: its button is the click that browser capture needs.
    const answer = await io.ask('recording')
    if (!answer?.ok) return false
    if (answer.checked) await io.post('/consent', { recording_notice: false })
  }
  return true
}
