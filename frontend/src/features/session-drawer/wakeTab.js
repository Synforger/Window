// Asks the backend to wake a sleeping tab (POST /sessions/{id}/wake) when the person begins to put something into it,
// so that the tab is up, or on its way, by the time the message is sent. Called by the input field, the attachments and
// the buttons that open the microphone; never for text the screen itself puts in the field.

import { getSnapshot, subscribe } from '../../state/sessions.js'
import { apiFetch } from '../../transport/http.ts'

// The tabs already asked and not to be asked again yet: id -> what was on the screen at the last look
const asked = new Map()

subscribe(forgetAsked)

/** Wakes the tab when its row says it sleeps and is not being woken, once for each sleep. Returns at once; a request
 *  that does not get through is only logged, and the next call asks again.
 *  @param {string | null | undefined} sid the tab */
export function wakeTab(sid) {
  const { sessions, activeId } = getSnapshot()
  const row = sessions.find((session) => session.id === sid)
  if (!row?.asleep || row.wake === 'waking' || asked.has(sid)) return
  asked.set(sid, { wake: row.wake ?? null, activeId })
  apiFetch(`/sessions/${encodeURIComponent(sid)}/wake`, { method: 'POST' })
    .then((response) => { if (!response.ok) throw new Error(`HTTP ${response.status}`) })
    .catch((error) => {
      asked.delete(sid)
      console.warn('[wake] could not wake the tab:', sid, error)
    })
}

// A tab may be asked again once its sleep changed, its wake failed, or the operator went to another tab.
function forgetAsked() {
  const { sessions, activeId } = getSnapshot()
  for (const [sid, seen] of asked) {
    const row = sessions.find((session) => session.id === sid)
    const wake = row?.wake ?? null
    const failedSince = wake === 'failed' && seen.wake !== 'failed'
    if (!row?.asleep || failedSince || activeId !== seen.activeId) asked.delete(sid)
    else seen.wake = wake
  }
}
