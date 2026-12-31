// Where the Deck screen stands: Layout puts this right after the extension frame, so the screen takes the same place as an extension's
// page (under the chat's title band, over the input field). It draws nothing until `ui.overlays.deck` is set, and loads the screen's
// chunk when it is first opened. The chunk is not read through React.lazy: React shows what took the place of a Suspense fallback no
// sooner than 300 ms after the fallback, and the screen asks for its rows only once it stands.

import { useEffect, useState, useSyncExternalStore } from 'react'
import { loadPart } from '../_common/latePart.js'
import { getSnapshot, setOverlay, subscribe } from '../state/ui.js'
import LazyBoundary from './LazyBoundary.jsx'

const getDeckOpen = () => !!getSnapshot().overlays.deck
const loadScreen = () => import('../features/deck/DeckScreen.jsx')

let loadedScreen = null   // kept once the chunk is in, so that a screen opened again stands at once

// A chunk that does not come, also after `loadPart` waited out a restart, is thrown to the boundary, as React.lazy would.
function LoadedDeckScreen() {
  const [chunk, setChunk] = useState(() => ({ Screen: loadedScreen, failure: null }))
  useEffect(() => {
    if (chunk.Screen) return undefined
    let wanted = true
    loadPart(loadScreen).then(
      (module) => {
        loadedScreen = module.default
        if (wanted) setChunk({ Screen: loadedScreen, failure: null })
      },
      (failure) => { if (wanted) setChunk({ Screen: null, failure }) },
    )
    return () => { wanted = false }
  }, [chunk.Screen])
  if (chunk.failure) throw chunk.failure
  return chunk.Screen ? <chunk.Screen /> : null
}

export default function DeckHost() {
  const open = useSyncExternalStore(subscribe, getDeckOpen)
  if (!open) return null
  return (
    <LazyBoundary onClose={() => setOverlay('deck', false)}>
      <LoadedDeckScreen />
    </LazyBoundary>
  )
}
