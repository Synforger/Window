// The one door to the parts of the screen that are loaded late (the overlays, the Deck screen, the calendar's grids).
// A part first opened while the screen is disconnected, as for the seconds of a restart, is asked for once it is
// connected again, and a load that fails is made again within the same limit. A part that arrived is kept, so that one
// loaded ahead opens while the backend is away; a failure is not kept, so that the next opening asks anew.
//
// Used by `layout/OverlayHost.jsx`, `layout/DeckHost.jsx`, the week, today and month views of Deck and the loading
// ahead of the stop's confirm (`features/dialogs/index.js`). `layout/LazyBoundary.jsx` shows what still failed.
import { createElement, lazy } from 'react'
import { retryDelayMs } from './reconnectTiming.js'
import { AWAY_WAIT_LIMIT_MS } from '../transport/awayRetry.js'
import { isConnected } from '../transport/connectionStatus.js'

// How often a waiting load looks whether the screen is connected again.
const CONNECTION_LOOK_MS = 250

const arrived = new Map() // the function that loads a part → what it answered
const failedParts = new Set() // the parts whose failure a boundary is about to show

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))

/** → the module `load()` answers, waiting out a restart of the backend; throws its last failure past the limit. */
export async function loadPart(load) {
  if (arrived.has(load)) return arrived.get(load)
  const startedAt = Date.now()
  const isOver = wait => Date.now() - startedAt + wait > AWAY_WAIT_LIMIT_MS
  for (let failedCount = 0; ; failedCount++) {
    // not asked while disconnected: some browsers keep a failed import and answer it again without asking
    while (!isConnected() && !isOver(CONNECTION_LOOK_MS)) await sleep(CONNECTION_LOOK_MS)
    let failure
    try {
      const module = await load()
      // a failed load that `preloadRecovery.js` took over answers nothing instead of throwing
      if (module) {
        arrived.set(load, module)
        return module
      }
      failure = new Error('the part did not arrive')
    } catch (error) {
      failure = error
    }
    const delay = retryDelayMs(failedCount)
    if (isOver(delay)) throw failure
    await sleep(delay)
  }
}

/** A component for `<Suspense>`, as `React.lazy(load)` is, that loads through `loadPart` and forgets a failure. */
export function latePart(load) {
  let Part
  const make = () => lazy(() => loadPart(load).catch((error) => {
    failedParts.add(forget)
    throw error
  }))
  const forget = () => { Part = make() }
  forget()
  return function LatePart(props) {
    return createElement(Part, props)
  }
}

/** Called by the boundary once it took a failure: React keeps a failed part for good, so the next opening gets a new one. */
export function forgetFailedParts() {
  for (const forget of failedParts) forget()
  failedParts.clear()
}
