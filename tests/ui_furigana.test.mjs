// The dictionary cross-check, with hand-written dictionary tokens so that it
// runs without installed packages (test_ui_consent.py runs this file).
import test from 'node:test'
import assert from 'node:assert/strict'
import { verifyFurigana, wellFormed } from '../ui/src/furigana.js'
import { EXPLAIN_STRINGS } from '../ui/src/explainStrings.js'

const token = (surface_form, reading, pos_detail_1 = '一般', pos_detail_2 = '*') => ({ surface_form, reading, pos_detail_1, pos_detail_2 })
const SENTENCE = '後で資料を確認します'
const TOKENS = [token('後', 'アト'), token('で', 'デ'), token('資料', 'シリョウ'), token('を', 'ヲ'), token('確認', 'カクニン'), token('し', 'シ'), token('ます', 'マス')]
const pieces = (first = 'あと') => [['後', first], ['で'], ['資料', 'しりょう'], ['を'], ['確認', 'かくにん'], ['します']]

test('agreeing readings are kept', () => {
  assert.deepEqual(verifyFurigana(SENTENCE, pieces(), TOKENS), pieces())
})

test('one disagreement, unknown word or broken piece drops the whole sentence', () => {
  assert.equal(verifyFurigana(SENTENCE, pieces('のち'), TOKENS), null)
  assert.equal(verifyFurigana(SENTENCE, pieces(), [token('後'), ...TOKENS.slice(1)]), null)
  assert.equal(verifyFurigana(SENTENCE, pieces().slice(0, -1), TOKENS), null)
  assert.equal(verifyFurigana(SENTENCE, pieces('<b>'), TOKENS), null)
  // Part of a dictionary word cannot be confirmed.
  assert.equal(verifyFurigana(SENTENCE, [['後で資', 'あ'], ['料を確認します']], TOKENS), null)
  assert.equal(verifyFurigana(SENTENCE, null, TOKENS), null)
  assert.equal(wellFormed('を', [['を', 'を']]), false)
})

test('a word with kana inside is checked kanji by kanji', () => {
  const tokens = [token('取り組み', 'トリクミ')]
  const written = [['取', 'と'], ['り'], ['組', 'く'], ['み']]
  assert.deepEqual(verifyFurigana('取り組み', written, tokens), written)
})

test('names of people are never given a reading', () => {
  const tokens = [token('佐藤', 'サトウ', '固有名詞', '人名'), token('さん', 'サン'), token('資料', 'シリョウ')]
  assert.deepEqual(verifyFurigana('佐藤さん資料', [['佐藤', 'さとう'], ['さん'], ['資料', 'しりょう']], tokens),
    [['佐藤'], ['さん'], ['資料', 'しりょう']])
})

test('labels exist in the four interface languages', () => {
  for (const lang of ['ja', 'zh', 'zh-Hant']) {
    assert.deepEqual(Object.keys(EXPLAIN_STRINGS[lang]), Object.keys(EXPLAIN_STRINGS.en), lang)
  }
})
