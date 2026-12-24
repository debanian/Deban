// Binds the consent flow to this app's dialogs and local API.
import { T } from './i18n.js'
import { api, post } from './api.js'
import { modal } from './components/Modal.jsx'
import * as flow from './consentFlow.js'

function ask(kind, service) {
  if (kind === 'recording') {
    return modal.consent({
      kind, title: T('consentRecTitle'), body: [T('consentRecBody')],
      okText: T('consentRecOk'), noText: T('cancel'), checkText: T('consentRecDontAsk'),
    })
  }
  if (kind === 'voiceprint') {
    return modal.consent({
      kind, title: T('consentVpTitle'),
      body: [T('consentVpBody'), T('consentVpChoice'), T('consentVpDelete', T('settings'), T('setTabData'), T('trash'))],
      okText: T('consentVpOk'), noText: T('consentVpNo'),
    })
  }
  return modal.consent({
    kind, title: T('consentAiTitle'),
    body: [T('consentAiBody', service.name), T('consentAiAlso')],
    okText: T('consentAiOk'), noText: T('consentAiNo'),
  })
}

const io = { api, post, ask }

export const confirmBeforeStart = () => flow.confirmBeforeStart(io)
export const aiNotice = (service) => flow.aiNotice(io, service)
export const voiceprintChoice = () => flow.voiceprintChoice(io)
