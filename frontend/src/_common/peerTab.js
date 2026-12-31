// Peer tabs: tabs that run on another machine and are shown on this screen (their row in the list carries `peer`, the
// name of that machine). The screen offers for them what it offers for its own tabs and asks the same doors; what is
// particular to them lives here so every part answers it the same way: whether a tab is one, what its machine is
// called, how a door without a tab id names it, and what its refusals say. Called by every part that asks something of
// the tab's machine.

import { tRaw } from '../i18n/t.js'
import { getSnapshot } from '../state/sessions.js'

/** The codes of the refusals this backend answers for a peer tab. */
const PEER_ERROR_CODES = new Set([
  'peer_tab_not_here', 'peer_tab_screen_only', 'peer_tab_unreachable', 'peer_tab_unconfirmed',
])

/** The code of a send that went out and got no answer: it may or may not have arrived. */
export const PEER_UNCONFIRMED_CODE = 'peer_tab_unconfirmed'

/** The machine names that have words of their own; any other name is shown as it is. */
const NAMED_MACHINES = new Set(['home', 'company'])

/**
 * @param {{peer?: string}|null|undefined} session a row of the list
 * @returns {string|null} the name of the machine the tab runs on, null for a tab of this machine
 */
export function peerOf(session) {
  return session?.peer || null
}

/**
 * For the places that hold only a tab id.
 * @param {string|null|undefined} sid
 * @returns {string|null}
 */
export function peerOfTab(sid) {
  return sid ? peerOf(getSnapshot().sessions.find((session) => session.id === sid)) : null
}

/**
 * @param {string|null|undefined} sid
 * @returns {string|null} `sid` when it is a peer tab (= whose files are asked of its machine), else null
 */
export function peerTabId(sid) {
  return peerOfTab(sid) === null ? null : sid
}

/**
 * Deck names a tab of another machine as `<machine>:<tab>`, which this screen's list does not: there a peer tab keeps its
 * own id. → that tab when it is listed here, else another listed tab of the machine (a full path is the same through
 * either). Any other name, and one of a machine with no tab listed here, is given back as it is.
 * @param {string|null|undefined} named
 * @returns {string|null|undefined}
 */
export function listedTabOf(named) {
  const at = named?.indexOf(':') ?? -1
  if (at < 0) return named
  const [machine, tab] = [named.slice(0, at), named.slice(at + 1)]
  const there = getSnapshot().sessions.filter((session) => peerOf(session) === machine)
  return (there.find((session) => session.id === tab) ?? there[0])?.id ?? named
}

/**
 * A door that holds no tab id in its path or body is told the machine it asks by `session_id` in the query.
 * @param {string} url
 * @param {string|null} [tabId] a peer tab's id (`peerTabId`), null to ask this machine
 * @returns {string}
 */
export function withPeerTab(url, tabId = null) {
  if (!tabId) return url
  return `${url}${url.includes('?') ? '&' : '?'}session_id=${encodeURIComponent(tabId)}`
}

/** @param {string} peer the machine's name in the settings @returns {string} its name in the screen's language */
export function peerName(peer) {
  return NAMED_MACHINES.has(peer) ? tRaw(`peer.name.${peer}`) : peer
}

/**
 * The query of `GET /file`, `/file/raw` for `path`. With the tab of a peer, the file is read on that tab's machine.
 * @param {string} path
 * @param {string|null} [tabId] a peer tab's id (`peerTabId`), null for a file of this machine
 * @returns {string}
 */
export function fileQuery(path, tabId = null) {
  const query = `path=${encodeURIComponent(path)}`
  return tabId ? `${query}&session_id=${encodeURIComponent(tabId)}` : query
}

/** @param {unknown} detail the `detail` of an error answer @returns {string|null} its code when it is about a peer tab */
export function peerErrorCode(detail) {
  const code = detail?.code
  return PEER_ERROR_CODES.has(code) ? code : null
}

/**
 * The sentence for one of the peer refusals.
 * @param {string} code
 * @param {string} peer the machine's name in the settings
 * @returns {string}
 */
export function peerErrorText(code, peer) {
  return tRaw(`backend.${code}`, { peer: peerName(peer) })
}

/**
 * The sentence of an answer that refused something asked of a peer tab, for the doors whose failures the screen
 * otherwise keeps to itself. The body is read from a copy, so the caller can still read the answer.
 * @param {string} sid the tab asked
 * @param {Response|null|undefined} response
 * @returns {Promise<string|null>} null when the answer is not one of the peer refusals
 */
export async function peerRefusal(sid, response) {
  const peer = peerOfTab(sid)
  if (peer === null || !response || response.ok) return null
  const body = await response.clone().json().catch(() => null)
  const code = peerErrorCode(body?.detail)
  return code === null ? null : peerErrorText(code, peer)
}
