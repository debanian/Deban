// The same check against the real dictionary. Needs `npm --prefix ui ci` first:
//   node --test tests/ui_dictionary.test.mjs
import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { verifyFurigana } from '../ui/src/furigana.js'

const root = resolve(import.meta.dirname, '../ui')
const require = createRequire(join(root, 'package.json'))
const entry = require.resolve('@patdx/kuromoji')
const load = (file) => import(pathToFileURL(file))
const { TokenizerBuilder } = await load(entry)
const { default: NodeLoader } = await load(join(entry, '../node.mjs'))
const dictionary = await new TokenizerBuilder({ loader: new NodeLoader({ dic_path: join(entry, '../../dict') }) }).build()
const check = (sentence, pieces) => verifyFurigana(sentence, pieces, dictionary.tokenize(sentence))

test('real readings pass', () => {
  for (const [sentence, pieces] of [
    ['確認して、すぐご連絡します。', [['確認', 'かくにん'], ['して、すぐご'], ['連絡', 'れんらく'], ['します。']]],
    ['来週の会議室を予約しました', [['来週', 'らいしゅう'], ['の'], ['会議', 'かいぎ'], ['室', 'しつ'], ['を'], ['予約', 'よやく'], ['しました']]],
    ['資料を送って行きます', [['資料', 'しりょう'], ['を'], ['送', 'おく'], ['って'], ['行', 'い'], ['きます']]],
  ]) assert.deepEqual(check(sentence, pieces), pieces, sentence)
})

test('wrong readings are caught', () => {
  assert.equal(check('来週確認します', [['来週', 'らいねん'], ['確認', 'かくにん'], ['します']]), null)
  assert.equal(check('予算を共有します', [['予算', 'よさん'], ['を'], ['共有', 'きょうゆ'], ['します']]), null)
})

test('a person name loses its reading, the rest keeps it', () => {
  const result = check('佐藤さんに確認します', [['佐藤', 'さとう'], ['さんに'], ['確認', 'かくにん'], ['します']])
  assert.deepEqual(result, [['佐藤'], ['さんに'], ['確認', 'かくにん'], ['します']])
})
