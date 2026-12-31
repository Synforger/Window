// File-tree favorites — shared by FileTreePanel, FilePreviewModal and the ⭐ quick picker.
//
// Each machine has its own list, on the machine (= GET / POST / DELETE /favorites, one path per line in the
// user's favorites.txt), so every device and every URL shows the same list, and the browser
// clearing its storage loses nothing. The agent can add to it by appending a line to that file.
//
// A view names the tab whose machine it shows (`tabId`: a peer tab's id, null for this machine), and reads and writes
// only that machine's list: a path of one machine must never end up in another's.
//
// Here we only keep the last list each machine sent. A change is shown at once and settled by the
// machine's answer; a view that opens takes the list again, so lines added from elsewhere show up.
import { apiFetch } from '../../_common/api.js'
import { peerOfTab, peerRefusal, withPeerTab } from '../../_common/peerTab.js'

// Where the list used to live (= this browser only, paths of this machine). Read once to carry it over, then removed.
const LEGACY_KEY = 'cpc.fileTree.favorites'

// What is kept of each list, by the machine's name ('' = this machine). A tab whose machine is no longer known gets a
// list of its own, never this machine's.
const lists = new Map()

function listOf(tabId) {
  const machine = tabId ? (peerOfTab(tabId) ?? `tab:${tabId}`) : ''
  let list = lists.get(machine)
  if (!list) {
    list = {
      favs: [],
      // the list the machine sent last: what a change that did not get through goes back to
      sent: [],
      refusal: null,
      listeners: new Set(),
      // Changes still on their way. While there are any, the list on screen is ahead of the machine's, so an answer
      // is applied only when it is the answer to the last of them.
      pending: 0,
      queue: Promise.resolve(),
    }
    lists.set(machine, list)
  }
  return list
}

function setFavs(list, next) {
  list.favs = next
  list.listeners.forEach(cb => cb(list.favs))
}

function settle(list, next) {
  list.sent = next
  setFavs(list, next)
}

async function request(tabId, path, options) {
  const res = await apiFetch(withPeerTab(path, tabId), options)
  if (!res.ok) throw Object.assign(new Error(`favorites: ${res.status}`), { response: res })
  const body = await res.json()
  return Array.isArray(body?.favorites) ? body.favorites : []
}

const postFav = (tabId, path) => request(tabId, '/favorites', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ path }),
})

// Carry the list this browser kept over to this machine, then drop the local copy. Adding is
// idempotent there, so several devices doing this end up with the union of their lists.
// The local copy is removed only after every entry went through.
async function carryOverLegacy() {
  let legacy = []
  try {
    const parsed = JSON.parse(localStorage.getItem(LEGACY_KEY) || '[]')
    if (Array.isArray(parsed)) legacy = parsed.filter(f => f && typeof f.path === 'string')
  } catch { /* unreadable: nothing to carry */ }
  for (const fav of legacy) await postFav(null, fav.path)
  try { localStorage.removeItem(LEGACY_KEY) } catch { /* storage unavailable */ }
}

let carried = null

function send(list, tabId, run) {
  list.pending += 1
  list.queue = list.queue.then(run).then(
    (next) => { list.pending -= 1; if (list.pending === 0) settle(list, next) },
    () => {
      list.pending -= 1
      if (list.pending > 0) return
      setFavs(list, list.sent)
      refreshFavs(tabId)
    },
  )
}

export async function refreshFavs(tabId = null) {
  const list = listOf(tabId)
  if (!tabId) {
    try {
      if (!carried) carried = carryOverLegacy()
      await carried
    } catch {
      carried = null // this machine was unreachable: try again on the next refresh
    }
  }
  try {
    const next = await request(tabId, '/favorites')
    list.refusal = null
    if (list.pending === 0) settle(list, next)
  } catch (e) {
    // keep the list we have, and say why the other machine gave none
    list.refusal = tabId ? await peerRefusal(tabId, e.response) : null
    if (list.refusal !== null) setFavs(list, [...list.favs])
  }
}

export function loadFavs(tabId = null) {
  return listOf(tabId).favs
}

/** The sentence of the refusal the last read of this list got from the other machine, null when there was none. */
export function favsRefusal(tabId = null) {
  return listOf(tabId).refusal
}

export function isFav(path, tabId = null) {
  return loadFavs(tabId).some(f => f.path === path)
}

export function addFav(path, is_dir, name, tabId = null) {
  const list = listOf(tabId)
  if (isFav(path, tabId)) return list.favs
  setFavs(list, [...list.favs, { path, is_dir: !!is_dir, name: name || path.split('/').pop() || path }])
  send(list, tabId, () => postFav(tabId, path))
  return list.favs
}

export function removeFav(path, tabId = null) {
  const list = listOf(tabId)
  if (!isFav(path, tabId)) return list.favs
  setFavs(list, list.favs.filter(f => f.path !== path))
  send(list, tabId, () => request(tabId, `/favorites?path=${encodeURIComponent(path)}`, { method: 'DELETE' }))
  return list.favs
}

export function toggleFav(path, is_dir, name, tabId = null) {
  return isFav(path, tabId) ? removeFav(path, tabId) : addFav(path, is_dir, name, tabId)
}

// A view subscribes while it is open; opening is also when the list is taken from the machine again.
export function subscribeFavs(callback, tabId = null) {
  const list = listOf(tabId)
  list.listeners.add(callback)
  refreshFavs(tabId)
  return () => { list.listeners.delete(callback) }
}

// Test seam: forget everything this module remembers.
export function _resetFavsForTest() {
  lists.clear()
  carried = null
}
