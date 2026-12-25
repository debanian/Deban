import { T } from '../i18n.js'
import { SignedFrame, SignedLink } from './Signed.jsx'

export default function DocViewer({ doc, onClose }) {
  if (!doc) return null
  return (
    <>
      <div className="iv-backdrop" onClick={onClose} />
      <div className="viewer">
        <div className="viewer-head">
          <span className="vt">{doc.name}</span>
          <SignedLink url={`/api/context/${doc.id}/download`} download><button className="ghost">⬇ {T('download')}</button></SignedLink>
          <button className="ghost" onClick={onClose}>✕</button>
        </div>
        <SignedFrame title="preview" url={`/api/context/${doc.id}/view`} />
      </div>
    </>
  )
}
