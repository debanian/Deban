import { useEffect, useState } from 'react'
import { tokenizer } from '../dictionary.js'
import { verifyFurigana, wellFormed } from '../furigana.js'

// Shows the plain sentence at once; readings appear only after the dictionary
// agrees. Model output is rendered as text nodes, never as HTML.
export default function Furigana({ text, ruby }) {
  const [checked, setChecked] = useState(null)
  const key = JSON.stringify(ruby || null)
  useEffect(() => {
    setChecked(null)
    if (!wellFormed(text, ruby)) return
    let current = true
    tokenizer()
      .then((dictionary) => {
        const pieces = verifyFurigana(text, ruby, dictionary.tokenize(text))
        if (current && pieces) setChecked({ text, pieces })
      })
      .catch(() => {})
    return () => { current = false }
  }, [text, key])
  if (checked?.text !== text) return <span lang="ja">{text}</span>
  return (
    <span lang="ja">
      {checked.pieces.map(([piece, reading], i) => reading
        ? <ruby key={i}>{piece}<rp>(</rp><rt>{reading}</rt><rp>)</rp></ruby>
        : <span key={i}>{piece}</span>)}
    </span>
  )
}
