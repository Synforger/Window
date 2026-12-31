// Reads and writes the picture of Deck kept on this device, one key for each part, packed as the conversations are (lz-string, in a worker).
// A part that does not fit is not kept: nothing else on the device is cut to make room. Used by useKeptPicture.js.

import LZString from 'lz-string'
import { LS_DECK_KEPT } from '../../_common/constants.js'

// Moves when the shape of a kept part changes: a copy of another shape is not read.
const KEPT_VERSION = 1
const { compressToUTF16, decompressFromUTF16 } = LZString

const waiting = new Map()   // by request number: the function that takes the worker's answer
const newest = new Map()    // by part: the number of the save asked for last
let worker = null
let asked = 0

const keyOf = (part) => `${LS_DECK_KEPT}_${part}`

/** Where there is no worker (an old browser, a test) the same work is done here. */
function workHere({ value, packed }) {
  if (typeof packed !== 'string') return { packed: compressToUTF16(JSON.stringify(value)) }
  try { return { value: JSON.parse(decompressFromUTF16(packed)) } } catch { return { value: null } }
}

function work(message) {
  asked += 1
  const id = asked
  if (typeof Worker === 'undefined') return Promise.resolve(workHere(message))
  if (!worker) {
    worker = new Worker(new URL('./kept.worker.js', import.meta.url), { type: 'module' })
    worker.onmessage = ({ data }) => { waiting.get(data.id)?.(data); waiting.delete(data.id) }
    worker.onerror = () => {
      for (const answer of waiting.values()) answer({})
      waiting.clear()
      worker = null
    }
  }
  return new Promise((resolve) => {
    waiting.set(id, resolve)
    worker.postMessage({ id, ...message })
  })
}

/** The part kept on this device, or null when there is none that can be read. */
export async function loadKept(part) {
  let packed = null
  try { packed = localStorage.getItem(keyOf(part)) } catch { /* no storage: nothing is kept */ }
  if (!packed) return null
  const { value } = await work({ packed })
  return value?.version === KEPT_VERSION ? value.picture : null
}

/** Keep `picture` as the part. Of saves that overlap, the one asked for last is kept. */
export async function saveKept(part, picture) {
  const mine = (newest.get(part) ?? 0) + 1
  newest.set(part, mine)
  const { packed } = await work({ value: { version: KEPT_VERSION, picture } })
  if (typeof packed !== 'string' || newest.get(part) !== mine) return
  try {
    localStorage.setItem(keyOf(part), packed)
  } catch {
    // no room: an older copy would be shown as the last one read, so it goes too
    try { localStorage.removeItem(keyOf(part)) } catch { /* no storage */ }
  }
}
