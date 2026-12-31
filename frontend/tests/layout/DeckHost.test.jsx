// @vitest-environment jsdom
//
// How soon the Deck screen stands once it is opened. The rows are asked for by the screen itself, so whatever holds the screen
// back holds them back too. This file renders outside `act`, which would flush what React holds back and hide the wait.
import { describe, it, expect, vi } from 'vitest'
import { createRoot } from 'react-dom/client'

vi.mock('../../src/_common/useIsWide.js', () => ({ useIsWide: () => false }))
vi.mock('../../src/features/deck/yourTurnReader.js', () => ({ readYourTurn: () => Promise.resolve(false) }))
vi.mock('../../src/features/deck/boardReader.js', () => ({ readBoard: () => Promise.resolve(false) }))

import '../../src/features/deck/DeckScreen.jsx'   // its chunk is in: what is left is what the host adds
import DeckHost from '../../src/layout/DeckHost.jsx'
import { setOverlay } from '../../src/state/ui.js'

// Turns of the event loop, not time: a loaded machine makes each one longer, and a wait on a timer still is not over.
const TURNS = 50

describe('opening the Deck screen', () => {
  it('stands as soon as its chunk is in, without waiting out a fallback', async () => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = false
    const container = document.body.appendChild(document.createElement('div'))
    const root = createRoot(container)
    setOverlay('deck', true)
    root.render(<DeckHost />)
    for (let turn = 0; turn < TURNS && !container.querySelector('[data-testid=deck-screen]'); turn += 1) {
      await new Promise((done) => globalThis.setImmediate(done))
    }
    expect(container.querySelector('[data-testid=deck-screen]')).not.toBeNull()
    root.unmount()
    container.remove()
    setOverlay('deck', false)
  })
})
