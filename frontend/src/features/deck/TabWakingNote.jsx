// The line under the title band of a conversation the operator was sent to from Deck ("to the conversation") while the claude of that tab is still
// being started: the screen moved at once, and a tab that slept long takes a minute or two to take input. When the start failed it says so, and that
// sending a message tries again. Nothing is drawn for a tab that is awake.
// In the same place, a peer tab (a tab of another machine) says it is not reachable while its machine does not answer.

import { useSyncExternalStore } from 'react'
import { useT } from '../../i18n/t.js'
import { peerOf } from '../../_common/peerTab.js'
import { getSnapshot, subscribe } from '../../state/sessions.js'
import { useTabWake } from './useTabWake.js'
import './TabWakingNote.css'

const getActiveId = () => getSnapshot().activeId
const getActiveUnreachable = () => {
  const { sessions, activeId } = getSnapshot()
  const row = sessions.find((session) => session.id === activeId)
  return peerOf(row) !== null && row.unreachable === true
}

export default function TabWakingNote() {
  const t = useT()
  const sid = useSyncExternalStore(subscribe, getActiveId)
  const wake = useTabWake(sid)
  const isUnreachable = useSyncExternalStore(subscribe, getActiveUnreachable)
  if (isUnreachable) {
    return (
      <p className="deck-waking-note deck-waking-note-failed" role="status" data-testid="tab-unreachable-note">
        {t('peer.unreachable')}
      </p>
    )
  }
  if (!wake) return null
  return (
    <p className={`deck-waking-note deck-waking-note-${wake}`} role="status" data-testid="tab-waking-note" data-wake={wake}>
      {t(wake === 'waking' ? 'deck.waking' : 'deck.wake_failed')}
    </p>
  )
}
