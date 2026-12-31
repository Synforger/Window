// @vitest-environment jsdom
//
// A part of the screen that is loaded late (the tab list, the settings, the Deck screen) and is first opened while the
// backend restarts: it shows once the backend is back, a failure is not remembered, and the close button closes it.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, fireEvent, screen } from '@testing-library/react'

// the Deck screen's chunk: `asked` counts how often it was asked for
const deck = vi.hoisted(() => ({ asked: 0 }))
vi.mock('../../src/features/deck/DeckScreen.jsx', () => {
  deck.asked += 1
  return { default: () => <div data-testid="deck-part">the Deck screen</div> }
})

import OverlayHost from '../../src/layout/OverlayHost.jsx'
import DeckHost from '../../src/layout/DeckHost.jsx'
import { register, unregister } from '../../src/core/overlayRegistry.js'
import { registerConnection, notifyConnectionChange } from '../../src/transport/connectionStatus.js'
import { setOverlay, getSnapshot } from '../../src/state/ui.js'
import { tRaw } from '../../src/i18n/t.js'

// a new name for each test: the host keeps a part it has loaded under its name
let NAME
let count = 0
let isAway
let unregisterProbe
let loads

// A part whose file does not come while the backend is away, as a browser answers its import then.
function registerPart() {
  loads = 0
  NAME = `part-${count += 1}`
  register(NAME, {
    dispatch: () => null,
    Component: async () => {
      loads += 1
      if (isAway) throw new TypeError('Failed to fetch dynamically imported module')
      return { default: () => <div data-testid="part">the part</div> }
    },
  })
}

const pass = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const leave = () => act(async () => { isAway = true; notifyConnectionChange() })
const comeBack = () => act(async () => { isAway = false; notifyConnectionChange() })
const open = () => act(async () => { setOverlay(NAME, true) })
const failure = () => screen.queryByText(tRaw('overlay.load_failed'))
const closeButton = () => screen.getByText(tRaw('common.close'))

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(console, 'error').mockImplementation(() => {})
  isAway = false
  unregisterProbe = registerConnection(() => !isAway)
  registerPart()
})
afterEach(() => {
  cleanup()
  setOverlay(NAME, false)
  setOverlay('deck', false)
  unregister(NAME)
  unregisterProbe()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('a part first opened while the backend restarts', () => {
  it('shows once the backend is back, and says nothing meanwhile', async () => {
    render(<OverlayHost />)
    await leave()
    await open()
    await pass(3_000)
    expect(failure()).toBeNull()
    await comeBack()
    await pass(1_000)
    expect(screen.queryByTestId('part')).not.toBeNull()
  })

  it('is asked for only once the backend is back (the Deck screen)', async () => {
    render(<DeckHost />)
    await leave()
    await act(async () => { setOverlay('deck', true) })
    await pass(3_000)
    expect(deck.asked).toBe(0)
    // its place is held meanwhile, so that the input field under it does not jump to the top
    expect(screen.getByTestId('deck-screen-place').style.flexGrow).toBe('1')
    await comeBack()
    await pass(1_000)
    expect(screen.queryByTestId('deck-part')).not.toBeNull()
    expect(screen.queryByTestId('deck-screen-place')).toBeNull()
  })

  it('says it failed when the backend stays away, and is asked anew at the next opening', async () => {
    render(<OverlayHost />)
    await leave()
    await open()
    await pass(15_000)
    expect(failure()).not.toBeNull()
    await act(async () => { fireEvent.click(closeButton()) })
    await comeBack()
    await act(async () => { setOverlay(NAME, false) })
    await open()
    await pass(1_000)
    expect(screen.queryByTestId('part')).not.toBeNull()
    expect(failure()).toBeNull()
  })

  it('is closed by the close button of the failure', async () => {
    render(<OverlayHost />)
    await leave()
    await open()
    await pass(15_000)
    await act(async () => { fireEvent.click(closeButton()) })
    await pass(15_000)
    expect(getSnapshot().overlays[NAME]).toBeFalsy()
    expect(failure()).toBeNull()
  })
})

describe('a part that was loaded ahead', () => {
  it('opens at once while the backend is away', async () => {
    const { loadPart } = await import('../../src/_common/latePart.js')
    const { describe: entryOf } = await import('../../src/core/overlayRegistry.js')
    await loadPart(entryOf(NAME).Component)
    render(<OverlayHost />)
    await leave()
    await open()
    await pass(100)
    expect(screen.queryByTestId('part')).not.toBeNull()
    expect(loads).toBe(1)
  })
})
