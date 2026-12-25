import { useEffect, useState } from 'react'
import { T } from '../i18n.js'
import { api } from '../api.js'
import StartPanel from '../components/StartPanel.jsx'
import { IcLive } from '../components/Icons.jsx'

export default function Home({ mode, ctl, goHistory, llmOn, llmError, aiPending }) {
  const [list, setList] = useState([])
  const [loaded, setLoaded] = useState(null)  // "no meetings" only once that is known; false: unreadable
  useEffect(() => { api('/history').then((r) => { if (r) setList(r); setLoaded((was) => Boolean(r) || was === true) }) }, [mode])

  return (
    <div className="home">
      <div className="home-grid">
        <div className="card start-card">
          <h3><IcLive size={15} />{mode === 'idle' ? T('startMeeting') : T('listening')}</h3>
          {mode === 'idle' ? <StartPanel onStart={ctl.start} starting={ctl.starting} llmOn={llmOn} llmError={llmError} aiPending={aiPending} /> : <div className="empty">{T('listening')}…</div>}
        </div>
        <div className="card recent-card">
          <h3>{T('recentMeetings')}</h3>
          {list.length === 0 && <div className="empty">{T(loaded ? 'noMeetings' : loaded === false ? 'historyFailed' : 'historyLoading')}</div>}
          {list.slice(0, 7).map((m) => (
            <div className="mtg-row" key={m.id} onClick={() => goHistory(m.id)}>
              <div className="ic"><IcLive size={16} /></div>
              <div style={{ minWidth: 0 }}>
                <div className="t" title={[...(m.me ? [m.me.name || T('me')] : []), ...(m.participants || [])].join('、')}>{m.title || `#${m.id}`}</div>
                <div className="s">
                  {new Date(m.started_at * 1000).toLocaleString()} · {m.utterances}{T('utt')}
                </div>
              </div>
              {m.responds ? <span className="pill red" style={{ marginLeft: 'auto' }}>{m.responds}</span> : null}
            </div>
          ))}
        </div>
      </div>
      <div className="tagline">{T('tagline')}</div>
    </div>
  )
}
