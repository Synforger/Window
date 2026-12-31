// The smaller picture shown for an image of a reply that is a file on the host. Called by ReplyImage.jsx.
//
// The file is read through `/file/raw`, shrunk in the screen with the drawing of attached images
// (features/attachments/imageResize.js), and only the URL of the smaller copy reaches the bubble; the original is read
// when it is opened in the preview. Chrome keeps a decoded copy of every picture it is shown by a blob URL, one for each
// URL, so one version of a file has one URL, kept while the conversation is switched away from. A path can be written
// again, so each showing asks for the version, and the bytes of the same version are not taken.

import { apiFetch } from '../../../_common/api.js'
import { fileQuery } from '../../../_common/peerTab.js'
import { makeFittedImage } from '../../attachments/imageResize.js'

// A bubble shows an image at most about 360 CSS px wide on a phone and half the screen high (`.md-image` in
// MessageRenderer.css), and an iPhone has 3 device pixels to a CSS pixel: 360 × 3 and about 420 × 3.
export const SHOWN_MAX_WIDTH_PX = 1080
export const SHOWN_MAX_HEIGHT_PX = 1280
// How many pictures are held; the one unused for longest goes first.
export const KEPT_IMAGE_LIMIT = 100

const keptByPath = new Map() // file → { version, url }, the one unused for longest first
const loadByPath = new Map() // file → the Promise of a read in progress
let decodeQueue = Promise.resolve()

// What a picture is held under: the same path on a peer tab's machine is another file
const fileOf = (path, tabId) => (tabId ? `${tabId}\n${path}` : path)

/** The URL of the held picture, or null. Lets a bubble that mounts again show it on its first render.
 *  `tabId` = the peer tab whose machine holds the file, none for a file of this machine. */
export function peekShrunkImage(path, tabId = null) {
  return keptByPath.get(fileOf(path, tabId))?.url ?? null
}

/**
 * The URL of the smaller picture of `path`; null when the file is not there, cannot be opened or cannot be read as an
 * image. When the backend is out of reach it is the held picture (null without one). Calls for one path at the same time
 * read it once.
 */
export function loadShrunkImage(path, tabId = null) {
  const file = fileOf(path, tabId)
  let load = loadByPath.get(file)
  if (!load) {
    load = read(path, tabId)
      .catch(() => peekShrunkImage(path, tabId))
      .finally(() => loadByPath.delete(file))
    loadByPath.set(file, load)
  }
  return load
}

async function read(path, tabId) {
  const file = fileOf(path, tabId)
  // With a picture in hand there is nothing to wait for while the backend is away: it is asked once (`retry: 0`)
  const options = keptByPath.has(file) ? { cache: 'no-cache', retry: 0 } : { cache: 'no-cache' }
  const response = await apiFetch(`/file/raw?${fileQuery(path, tabId)}`, options)
  if (!response.ok) {
    // A 4xx says this path cannot be shown, so its picture is given up; a 5xx is a passing failure, so it stays.
    if (response.status >= 500) return peekShrunkImage(path, tabId)
    forget(file)
    return null
  }
  const version = response.headers.get('etag') || response.headers.get('last-modified')
  const kept = keptByPath.get(file)
  if (kept && version && kept.version === version) {
    response.body?.cancel().catch(() => {})
    keep(file, kept)
    return kept.url
  }
  const small = await oneAtATime(await response.blob())
  forget(file)
  if (!small) return null
  const url = URL.createObjectURL(small)
  keep(file, { version, url })
  return url
}

// One decode at a time: a large photo takes hundreds of MB while it is decoded.
function oneAtATime(blob) {
  const turn = decodeQueue.then(() => makeFittedImage(blob, SHOWN_MAX_WIDTH_PX, SHOWN_MAX_HEIGHT_PX))
  decodeQueue = turn.catch(() => {})
  return turn
}

// Puts the entry at the end (used now) and gives up the ones over the limit.
function keep(path, entry) {
  keptByPath.delete(path)
  keptByPath.set(path, entry)
  while (keptByPath.size > KEPT_IMAGE_LIMIT) forget(keptByPath.keys().next().value)
}

function forget(path) {
  const kept = keptByPath.get(path)
  if (!kept) return
  keptByPath.delete(path)
  URL.revokeObjectURL(kept.url)
}
