// What this machine is called (`GET /peer-tabs/here`): the name of the folder the list puts this machine's tabs in when a tab
// of another machine heads their tier. Asked only while that folder is there. Called by the drawer.
import { useEffect, useState } from 'react'
import { apiFetch } from '../../_common/api.js'
import { peerName } from '../../_common/peerTab.js'

/** @param {boolean} isNeeded whether the list holds the folder
 *  @returns {string|null} the name in the screen's language, null until the backend has said it */
export function useHereName(isNeeded) {
  const [here, setHere] = useState(null)

  useEffect(() => {
    if (!isNeeded) return undefined
    const controller = new AbortController()
    apiFetch('/peer-tabs/here', { signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((answer) => { if (answer?.machine) setHere(answer) })
      .catch(() => {})
    return () => controller.abort()
  }, [isNeeded])

  if (here === null) return null
  // a machine the operator gave no name of its own is called as the other machines' screens call it
  return here.display_name === here.machine ? peerName(here.machine) : here.display_name
}
