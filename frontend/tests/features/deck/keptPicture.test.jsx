// @vitest-environment jsdom
//
// The Deck screen shows the last picture this device read the moment it opens, says it is updating until the reads made on opening come back, reads every book
// again each time it is opened (the day, the tabs and the other machines change no revision), keeps what the operator just did, and a device with no room keeps
// nothing rather than failing.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, screen, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchYourTurn: vi.fn(), fetchChanges: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))

import DeckScreen from '../../../src/features/deck/DeckScreen.jsx'
import { resetBoard } from '../../../src/features/deck/boardState.js'
import { applyAnswered, applyDeckFrame, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { loadKept, saveKept } from '../../../src/features/deck/keptStore.js'
import { KEEP_DELAY_MS } from '../../../src/features/deck/useKeptPicture.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'
import { QUESTION, SAMPLE_RESPONSE } from './sampleYourTurn.js'

const TURN = { ...SAMPLE_RESPONSE, peer_machines: [], peer_unreachable: [], peer_down: {} }
const never = () => new Promise(() => {})

function makeStorage() {
  const held = {}
  return { getItem: (key) => (key in held ? held[key] : null), setItem: (key, value) => { held[key] = String(value) }, removeItem: (key) => { delete held[key] } }
}

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })
const passTime = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

/** The page is loaded anew: nothing is in memory, only what the device kept. */
function reloadPage() {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetSeats() })
}

async function openOnce() {
  render(<DeckScreen />)
  await settle()
  await passTime(KEEP_DELAY_MS)
}

const shownRows = () => screen.queryAllByTestId('deck-row').map((row) => row.textContent)
const updating = () => screen.queryByTestId('deck-refreshing')

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('localStorage', makeStorage())
  api.fetchItems.mockResolvedValue(ITEMS_RESPONSE)
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchYourTurn.mockResolvedValue(TURN)
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  act(() => applyDeckFrame({ revisions: { personal: 1 }, your_turn: 2 }))
})

afterEach(() => {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetSeats() })
  vi.resetAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('a screen opened with a picture kept on the device', () => {
  it('shows it at once, says it is updating, and puts the new one in its place when it comes back', async () => {
    await openOnce()
    const rows = shownRows()
    expect(rows.length).toBeGreaterThan(0)
    reloadPage()
    let answer
    api.fetchYourTurn.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    api.fetchItems.mockImplementation(never)
    render(<DeckScreen />)
    await settle()
    expect(shownRows().map((text) => text.includes(QUESTION.item.title))).toContain(true)
    expect(updating()).not.toBeNull()
    await act(async () => answer({ ...TURN, open: [], answered: [], proposals: [], news: [] }))
    expect(shownRows()).toEqual([])
    expect(updating()).toBeNull()
  })

  it('does not bring back a row the operator has answered since it was read', async () => {
    await openOnce()
    act(() => applyAnswered({ ...QUESTION.item, answer: 'yes', state: 'done' }))
    await passTime(KEEP_DELAY_MS)
    const kept = await loadKept('turn')
    expect(kept.turn.open.map((entry) => entry.item.id)).not.toContain(QUESTION.item.id)
  })
})

describe('a screen opened again in the same page', () => {
  it('reads every book again although no revision has moved, and says it is updating until that comes back', async () => {
    await openOnce()
    cleanup()
    api.fetchYourTurn.mockImplementation(never)
    render(<DeckScreen />)
    await settle()
    expect(api.fetchYourTurn).toHaveBeenCalledTimes(2)
    expect(api.fetchYourTurn.mock.calls[1][0]).toBeNull()
    expect(updating()).not.toBeNull()
    expect(shownRows().length).toBeGreaterThan(0)
  })
})

describe('the kept picture', () => {
  it('is not there on a device that has none, and a device with no room keeps nothing', async () => {
    expect(await loadKept('turn')).toBeNull()
    await saveKept('turn', { small: true })
    expect(await loadKept('turn')).toEqual({ small: true })
    vi.stubGlobal('localStorage', { ...localStorage, setItem: () => { throw new Error('QuotaExceededError') } })
    await saveKept('turn', { small: false })
    expect(await loadKept('turn')).toBeNull()
  })
})
