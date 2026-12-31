// The accounts of the other machines whose tabs the list holds (`GET /accounts?session_id=<a tab of that machine>`):
// what a peer tab runs on, can be moved to and is pinned to are its machine's accounts, not this one's. A machine is
// asked when its tabs arrive, and again when it starts or stops answering, so that one that did not answer is asked once
// it does. Called by the drawer.
import { useEffect, useMemo, useState } from 'react'
import { apiFetch } from '../../_common/api.js'
import { peerOf, withPeerTab } from '../../_common/peerTab.js'

/** @param {Array<{id: string, peer?: string, unreachable?: boolean}>} sessions the rows of the list
 *  @returns {Record<string, object[]>} the accounts by machine; a machine that has not answered is not in it */
export function usePeerAccounts(sessions) {
  const [found, setFound] = useState({})
  // one tab of each machine to ask it through, and whether it answers
  const asks = useMemo(() => {
    const byPeer = new Map()
    for (const session of sessions) {
      const peer = peerOf(session)
      if (peer !== null && !byPeer.has(peer)) byPeer.set(peer, [session.id, session.unreachable === true])
    }
    return JSON.stringify([...byPeer])
  }, [sessions])

  useEffect(() => {
    const controller = new AbortController()
    for (const [peer, [tabId]] of JSON.parse(asks)) {
      apiFetch(withPeerTab('/accounts', tabId), { signal: controller.signal })
        .then((response) => (response.ok ? response.json() : null))
        .then((accounts) => { if (Array.isArray(accounts)) setFound((before) => ({ ...before, [peer]: accounts })) })
        .catch(() => {})
    }
    return () => controller.abort()
  }, [asks])

  return found
}
