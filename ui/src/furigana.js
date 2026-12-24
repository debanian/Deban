// Cross-checks model-written furigana against a local dictionary (IPADIC).
// Anything the dictionary cannot confirm drops the furigana of the whole sentence.

const KANJI = '\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3005\u3006\u30f6'
const IS_KANJI = new RegExp(`^[${KANJI}]+$`)
const PARTS = new RegExp(`[${KANJI}]+|[^${KANJI}]+`, 'g')
const KANA = /^[\u3041-\u3096\u30a1-\u30fa\u30fc]+$/

const hiragana = (s) => s.replace(/[\u30a1-\u30f5]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x60))
const literal = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// The same rules the server applies, so nothing is rendered on trust.
export function wellFormed(sentence, pieces) {
  return Array.isArray(pieces)
    && pieces.every((p) => Array.isArray(p) && p.every((x) => typeof x === 'string') && p[0]
      && (p.length === 1 || (p.length === 2 && IS_KANJI.test(p[0]) && KANA.test(p[1]))))
    && pieces.map((p) => p[0]).join('') === sentence
}

// The dictionary's reading of every run of kanji, with its position.
function dictionaryRuns(sentence, tokens) {
  const runs = []
  let at = 0
  for (const token of tokens) {
    const surface = token.surface_form
    if (sentence.slice(at, at + surface.length) !== surface) return null
    const parts = surface.match(PARTS) || []
    if (parts.some((p) => IS_KANJI.test(p))) {
      const reading = token.reading && token.reading !== '*' ? hiragana(token.reading) : null
      const pattern = parts.map((p) => IS_KANJI.test(p) ? '(.+?)' : literal(hiragana(p))).join('')
      const match = reading && reading.match(new RegExp(`^${pattern}$`))
      let offset = at
      let group = 1
      for (const part of parts) {
        if (IS_KANJI.test(part)) {
          runs.push({
            start: offset, end: offset + part.length, reading: match ? match[group++] : null,
            name: token.pos_detail_1 === '固有名詞' && ['人名', '組織'].includes(token.pos_detail_2),
          })
        }
        offset += part.length
      }
    }
    at += surface.length
  }
  return at === sentence.length ? runs : null
}

export function verifyFurigana(sentence, pieces, tokens) {
  if (!wellFormed(sentence, pieces)) return null
  const runs = dictionaryRuns(sentence, tokens)
  if (!runs) return null
  let at = 0
  const placed = pieces.map((piece) => {
    const start = at
    at += piece[0].length
    // Names of people and organisations are left without readings.
    const name = runs.some((r) => r.name && r.start < at && start < r.end)
    return { piece: name ? [piece[0]] : piece, start, end: at }
  })
  // Neighbouring annotated pieces are compared together with the dictionary words they cover.
  for (let i = 0; i < placed.length; i++) {
    if (placed[i].piece.length !== 2) continue
    let j = i
    while (placed[j + 1]?.piece.length === 2) j++
    const { start } = placed[i]
    const { end } = placed[j]
    const covering = runs.filter((r) => r.start < end && start < r.end)
    let next = start
    for (const run of covering) {
      if (run.start !== next || run.reading === null) return null
      next = run.end
    }
    if (next !== end) return null
    const written = hiragana(placed.slice(i, j + 1).map((p) => p.piece[1]).join(''))
    if (written !== covering.map((r) => r.reading).join('')) return null
    i = j
  }
  const result = placed.map((p) => p.piece)
  return result.some((p) => p.length === 2) ? result : null
}
