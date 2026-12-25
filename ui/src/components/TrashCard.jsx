import { useEffect, useState } from 'react'
import { T } from '../i18n.js'
import { api, post, del } from '../api.js'
import { modal } from './Modal.jsx'
import { IcTrash, IcUsers, IcDoc, IcHistory } from './Icons.jsx'

const KINDS = [
  ['meeting', 'history', IcHistory],
  ['speaker', 'people', IcUsers],
  ['context', 'library', IcDoc],
]

const fileLine = (f) => (f.reason === 'missing' ? `${f.path} (${T('undeletedMissing')})` : f.path)

export default function TrashCard() {
  const [items, setItems] = useState([])
  const [tab, setTab] = useState('meeting')
  const [left, setLeft] = useState([])   // files of erased items that are still there
  const reload = () => api('/trash').then((l) => setItems(l || []))
  const reloadLeft = () => api('/trash/undeleted').then((r) => setLeft(r?.files || []))
  useEffect(() => { reload(); reloadLeft() }, [])

  const erased = async (result) => {
    reload()
    reloadLeft()
    if (!result?.undeleted?.length) return
    await modal.confirm({ message: `${T('undeletedTitle')}\n\n${result.undeleted.map(fileLine).join('\n')}`, okText: T('ok') })
  }
  const retryLeft = async () => {
    const r = await post('/trash/undeleted/retry')
    if (r?.files) setLeft(r.files)
  }
  const dismissLeft = async () => {
    const r = await del('/trash/undeleted')
    if (r?.files) setLeft(r.files)
  }

  const restore = async (it) => {
    const r = await post(`/trash/${it.id}/restore`)
    if (r && r.ok) reload()
  }
  // Erasing leaves the copy made before upgrading as it is, so say when it has this.
  const confirmErase = async (query, kind, { message, ...options }) => {
    const held = (await api(`/trash/in-earlier-copy?${query}`))?.held
    const answer = await modal.confirm({
      ...options, danger: true,
      message: held ? `${message} ${T(kind === 'meeting' ? 'earlierCopyHasMeeting' : 'earlierCopyHasItem')}` : message,
      extraText: held ? T('earlierCopyGo') : undefined,
    })
    if (answer !== 'extra') return answer
    document.querySelector('[data-setting="backups"]')?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    return false
  }
  const purgeAll = async () => {
    const n = items.filter((it) => it.kind === tab).length
    if (!n) return
    if (!await confirmErase(`kind=${tab}`, tab, { title: T('trashPurgeAll'), message: `${T('trashPurgeAllConfirm', n)} ${T('purgeKeeps')}`, okText: T('trashPurgeAll') })) return
    await erased(await del(`/trash?kind=${tab}`))
  }
  const purge = async (it) => {
    if (!await confirmErase(`tid=${it.id}`, it.kind, { title: T('trashPurge'), message: `${T('trashPurgeConfirm', it.label)} ${T('purgeKeeps')}` })) return
    await erased(await del(`/trash/${it.id}`))
  }

  const group = items.filter((it) => it.kind === tab)
  return (
    <div className="card set-card">
      <h3><IcTrash size={15} /> {T('trash')}</h3>
      <div className="hint">{T('trashHint')}</div>
      {left.length > 0 && (
        <div className="undeleted" role="status" data-notice="undeleted-files">
          <div>{T('undeletedTitle')}</div>
          <ul>{left.map((f) => <li key={f.path}>{fileLine(f)}</li>)}</ul>
          <button className="ghost" data-action="retry-undeleted" onClick={retryLeft}>{T('undeletedRetry')}</button>
          <button className="ghost" data-action="dismiss-undeleted" onClick={dismissLeft}>{T('undeletedDismiss')}</button>
        </div>
      )}
      <div className="subtabs trash-tabs">
        {KINDS.map(([kind, navKey, Ic]) => {
          const n = items.filter((it) => it.kind === kind).length
          return (
            <button key={kind} className={'subtab' + (tab === kind ? ' on' : '')} onClick={() => setTab(kind)}>
              <Ic size={13} /> {T(navKey)}{n > 0 && <span className="tg-n">{n}</span>}
            </button>
          )
        })}
      </div>
      {group.length > 0 && (
        <div className="trash-bulk">
          <span className="hint" style={{ margin: 0 }}>{T('trashCount', group.length)}</span>
          <button className="ghost tr-del" onClick={purgeAll}>{T('trashPurgeAll')}</button>
        </div>
      )}
      {group.length === 0 && <div className="empty" style={{ padding: '14px 0' }}>{T('trashEmpty')}</div>}
      {group.map((it) => (
        <div key={it.id} className="trash-row">
          <span className="tr-label">{it.label}</span>
          <span className="tr-meta">
            {new Date(it.deleted_at * 1000).toLocaleString()} · {T('trashDaysLeft', Math.ceil(it.days_left))}
          </span>
          <button className="ghost" onClick={() => restore(it)}>{T('trashRestore')}</button>
          <button className="ghost tr-del" onClick={() => purge(it)}>{T('trashPurge')}</button>
        </div>
      ))}
    </div>
  )
}
