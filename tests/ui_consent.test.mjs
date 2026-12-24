// Run with `node --test tests/ui_consent.test.mjs` (also run by test_ui_consent.py).
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { confirmBeforeStart, aiNotice, voiceprintChoice } from '../ui/src/consentFlow.js'
import { CONSENT_STRINGS } from '../ui/src/consentStrings.js'

const AI = { name: 'OpenAI', provider: 'openai', base_url: 'https://api.openai.com/v1' }

function io(state, answers) {
  const log = []
  return {
    log,
    api: async () => state,
    post: async (path, body) => { log.push(['post', path, body]); return {} },
    ask: async (kind) => { log.push(['ask', kind]); return answers[kind] ?? null },
  }
}

const fresh = { recording_notice: true, voiceprint: 'undecided', ai: AI }
const yes = { ok: true }
const no = { ok: false }

test('all three are shown, the recording confirmation last', async () => {
  const it = io(fresh, { ai: yes, voiceprint: yes, recording: yes })
  assert.equal(await confirmBeforeStart(it), true)
  assert.deepEqual(it.log.filter((e) => e[0] === 'ask').map((e) => e[1]), ['ai', 'voiceprint', 'recording'])
})

test('cancelling or dismissing the recording confirmation starts nothing and remembers nothing', async () => {
  for (const answer of [{ ok: false, checked: true }, null]) {
    const it = io({ recording_notice: true, voiceprint: 'granted', ai: null }, { recording: answer })
    assert.equal(await confirmBeforeStart(it), false)
    assert.deepEqual(it.log, [['ask', 'recording']])
  }
})

test('dismissing an earlier dialog also starts nothing', async () => {
  for (const answers of [{}, { ai: yes }]) {
    const it = io(fresh, answers)
    assert.equal(await confirmBeforeStart(it), false)
    assert.ok(!it.log.some((e) => e[1] === 'recording'))
  }
})

test('saying no to voiceprints or to sending still allows the meeting', async () => {
  const it = io(fresh, { ai: no, voiceprint: no, recording: yes })
  assert.equal(await confirmBeforeStart(it), true)
  assert.deepEqual(it.log.filter((e) => e[0] === 'post'), [['post', '/consent', { voiceprint: false }]])
})

test('do not remind me again is saved only with a confirmation', async () => {
  const it = io({ recording_notice: true, voiceprint: 'declined', ai: null }, { recording: { ok: true, checked: true } })
  assert.equal(await confirmBeforeStart(it), true)
  assert.deepEqual(it.log.at(-1), ['post', '/consent', { recording_notice: false }])
})

test('once answered nothing is asked, and no state means no start', async () => {
  const done = io({ recording_notice: false, voiceprint: 'declined', ai: null }, {})
  assert.equal(await confirmBeforeStart(done), true)
  assert.deepEqual(done.log, [])
  assert.equal(await confirmBeforeStart(io(null, {})), false)
})

test('a choice that cannot be saved does not count', async () => {
  const failing = { ask: async () => yes, post: async () => null }
  assert.equal(await aiNotice(failing, AI), null)
  assert.equal(await voiceprintChoice(failing), null)
})

test('backup texts name the number of copies that are kept', () => {
  for (const [lang, strings] of Object.entries(CONSENT_STRINGS)) {
    for (const key of ['backupsKeepNewest', 'backupsKeepNewestConfirm', 'backupsKeeping']) assert.match(strings[key](2), /2/, `${lang}.${key}`)
    assert.match(strings.backupsUpgrade(3, '1.5 MB'), /3.*1\.5 MB/, lang)
  }
})

test('every text exists in the four interface languages', () => {
  const keys = Object.keys(CONSENT_STRINGS.en).sort()
  for (const lang of ['ja', 'zh', 'zh-Hant']) {
    assert.deepEqual(Object.keys(CONSENT_STRINGS[lang]).sort(), keys, lang)
    for (const key of keys) assert.equal(typeof CONSENT_STRINGS[lang][key], typeof CONSENT_STRINGS.en[key], `${lang}.${key}`)
  }
  for (const lang of Object.keys(CONSENT_STRINGS)) {
    assert.match(CONSENT_STRINGS[lang].consentAiBody('ACME'), /ACME/, `${lang} names the provider`)
  }
  // Only documents selected for the meeting are sent, and the notice says exactly that.
  const selected = { en: /documents you selected for this meeting, with their file names or titles/, ja: /この会議用に選択した資料とそのファイル名またはタイトル/, zh: /您为本次会议选择的资料、这些资料的文件名或标题/, 'zh-Hant': /您為本次會議選擇的資料、這些資料的檔案名稱或標題/ }
  for (const [lang, phrase] of Object.entries(selected)) assert.match(CONSENT_STRINGS[lang].consentAiBody('x'), phrase, lang)
  // Taiwan wording, not converted Simplified Chinese.
  const hant = Object.values(CONSENT_STRINGS['zh-Hant']).map((v) => typeof v === 'function' ? v('x', 'y', 'z') : v).join('')
  assert.doesNotMatch(hant, /数据|數據|默认|默認|软件|网络/)
})

test('alert kinds are fixed words in every language, not model output', () => {
  const text = readFileSync(new URL('../ui/src/i18n.js', import.meta.url), 'utf8')
  for (const key of ['yourTurn', 'consider', 'kindCONTRIBUTE', 'kindASK']) {
    assert.equal(text.match(new RegExp(`\\b${key}: '`, 'g')).length, 3, key) // zh (and zh-Hant from it), ja, en
  }
})

test('the interface never says it is watching or listening to the people in a meeting', () => {
  const text = readFileSync(new URL('../ui/src/i18n.js', import.meta.url), 'utf8')
  assert.doesNotMatch(text, /监视|监控|监听|監視|監控|監聽|[Mm]onitoring|[Ss]urveil|'Listening/)
})

test('the AI notice names decisions, to-dos and the questions you ask', () => {
  const words = { en: ['decisions', 'to-dos', 'questions you ask'], ja: ['決定事項', 'TODO', 'ご質問'], zh: ['决定事项', '待办', '提出的问题'], 'zh-Hant': ['決議事項', '待辦事項', '提出的問題'] }
  for (const [lang, expected] of Object.entries(words)) {
    for (const word of expected) assert.ok(CONSENT_STRINGS[lang].consentAiAlso.includes(word), `${lang}: ${word}`)
  }
})

test('earlier meetings are described in full, and copies that stay are named', () => {
  const also = { en: ['titles and dates', 'decisions', 'things you said'], ja: ['タイトルと日付', '決定事項', 'ご自身の発言'], zh: ['标题和日期', '决定事项', '说过的原话'], 'zh-Hant': ['標題和日期', '決議事項', '說過的原話'] }
  for (const [lang, words] of Object.entries(also)) for (const word of words) assert.ok(CONSENT_STRINGS[lang].consentAiAlso.includes(word), `${lang}: ${word}`)
  for (const [lang, strings] of Object.entries(CONSENT_STRINGS)) {
    assert.ok(strings.purgeKeeps.length > 30, lang)
    // No text may say every backup copy goes away by being replaced.
    for (const text of [strings.consentVpDelete('a', 'b', 'c'), strings.voiceprintDeleteNote('a', 'b', 'c')]) {
      assert.match(text, /until you delete|削除するまで|直到您删除|直到您刪除/, lang)
    }
  }
})

test('erasing says what cannot be removed, and the one-off tidying is announced', () => {
  const must = { en: [/another meeting also uses/, /already sent to your AI provider/], ja: [/ほかの会議でも使っている/, /すでに AI 事業者に送信した/], zh: [/别的会议也在用/, /已经发给 AI 服务商/], 'zh-Hant': [/其他會議也在使用/, /已經傳送給 AI 服務供應商/] }
  for (const [lang, patterns] of Object.entries(must)) {
    for (const pattern of patterns) assert.match(CONSENT_STRINGS[lang].purgeKeeps, pattern, lang)
    assert.ok(CONSENT_STRINGS[lang].tidying.length > 10, lang)
  }
})
