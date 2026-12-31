// What the "+ new conversation" picker offers of other machines: the choices (one for each machine that shows tabs here,
// `GET /peer-tabs/agents`) and, once one is picked, that machine's accounts. Called by the drawer.
import { useEffect, useRef, useState } from 'react'
import { apiFetch } from '../../_common/api.js'
import SameLoginNote from '../../_common/SameLoginNote.jsx'
import { peerName } from '../../_common/peerTab.js'
import { useT } from '../../i18n/t.js'

/** @param {boolean} isOpen the picker is open: the choices are asked then
 *  @returns {Array<{peer: string, agent_id: string, display_name: string}>} */
export function usePeerAgents(isOpen) {
  const [choices, setChoices] = useState([])
  useEffect(() => {
    if (!isOpen) return undefined
    const controller = new AbortController()
    apiFetch('/peer-tabs/agents', { signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((found) => { if (Array.isArray(found)) setChoices(found.filter((choice) => typeof choice?.peer === 'string')) })
      .catch(() => {})
    return () => controller.abort()
  }, [isOpen])
  return choices
}

/** One row of the agent list for each machine, named by its agent and the machine. */
export function PeerAgentRows({ choices, onPick }) {
  return choices.map((choice) => (
    <button key={`peer:${choice.peer}`} className="agent-picker-item" onClick={() => onPick(choice)}>
      {`${choice.display_name} (${peerName(choice.peer)})`}
    </button>
  ))
}

/**
 * The accounts of the picked machine. `onCreate(accountId)` is called once: with the account pressed, or at once with
 * null (= that machine's own default) when it offers no choice or its accounts cannot be read, so that a machine that
 * cannot be reached is told by the making of the tab.
 */
export function PeerAccountPicker({ choice, onCreate, onBack }) {
  const t = useT()
  const [accounts, setAccounts] = useState(null)
  // the latest `onCreate` for the answer that comes later, without asking again when the drawer renders
  const create = useRef(onCreate)
  useEffect(() => { create.current = onCreate })
  useEffect(() => {
    const controller = new AbortController()
    apiFetch(`/accounts?peer=${encodeURIComponent(choice.peer)}`, { signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .catch(() => null)
      .then((found) => {
        if (controller.signal.aborted) return
        if (Array.isArray(found) && found.length > 1) setAccounts(found)
        else create.current(null)
      })
    return () => controller.abort()
  }, [choice.peer])

  return (
    <div className="agent-picker">
      <div className="agent-picker-label">{t('drawer.pick_account')}</div>
      {accounts === null && <div className="agent-picker-loading">{t('drawer.account.loading')}</div>}
      {accounts?.map((account) => (
        <button key={account.id} className="agent-picker-item" onClick={() => onCreate(account.id)}>
          {account.display_name}
          <SameLoginNote ids={account.same_login_as} accounts={accounts} className="agent-picker-warn" as="span" />
        </button>
      ))}
      <button className="agent-picker-cancel" onClick={onBack}>{t('drawer.back')}</button>
    </div>
  )
}
