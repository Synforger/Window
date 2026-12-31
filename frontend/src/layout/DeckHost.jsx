// Where the Deck screen stands: Layout puts this right after the extension frame, so the screen takes the same place as an extension's
// page (under the chat's title band, over the input field). It draws nothing until `ui.overlays.deck` is set, and loads the screen's
// chunk when it is first opened. The chunk is not read through React.lazy: React shows what took the place of a Suspense fallback no
// sooner than 300 ms after the fallback, and the screen asks for its rows only once it stands.

import { useEffect, useState, useSyncExternalStore } from 'react'
import { loadPart } from '../_common/latePart.js'
import { useT } from '../i18n/t.js'
import { getSnapshot, setOverlay, subscribe } from '../state/ui.js'
import LazyBoundary from './LazyBoundary.jsx'

const getDeckOpen = () => !!getSnapshot().overlays.deck
const loadScreen = () => import('../features/deck/DeckScreen.jsx')

// Holds the place of the screen until its chunk is in, a restart of the backend included: the chat is hidden while Deck is open,
// so with nothing here the input field would jump to the top. The styles are the screen's own, which come with the chunk.
const PLACE_STYLE = { flexGrow: 1, flexBasis: 0, minHeight: 0, minWidth: 0, padding: 12, background: 'var(--bg2)' }

let loadedScreen = null   // kept once the chunk is in, so that a screen opened again stands at once

// A chunk that does not come, also after `loadPart` waited out a restart, is thrown to the boundary, as React.lazy would.
function LoadedDeckScreen() {
  const t = useT()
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
  if (chunk.Screen) return <chunk.Screen />
  return <div style={PLACE_STYLE} className="dim" data-testid="deck-screen-place">{t('common.loading')}</div>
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
