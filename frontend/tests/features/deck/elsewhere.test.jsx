// @vitest-environment jsdom
//
// This machine's rows never wait for another machine: they are read first and shown, what the other machine gave before stays in its place, the screen says it is
// reading that machine until its rows come (once after opening, not on every turn of the clock), and with no other machine each read is made once.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, screen, act, fireEvent } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchYourTurn: vi.fn(), fetchChanges: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))

import DeckScreen from '../../../src/features/deck/DeckScreen.jsx'
import { getSnapshot as getBoard, resetBoard } from '../../../src/features/deck/boardState.js'
import { applyDeckFrame, getSnapshot as getDeck, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { PEER_POLL_MS } from '../../../src/features/deck/usePeerPoll.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'
import { ITEMS_WITH_PEER, MACHINE, TURN_WITH_PEER } from './samplePeers.js'
import { SAMPLE_RESPONSE } from './sampleYourTurn.js'

const ELSEWHERE = { machines: [MACHINE], books: [] }
const TURN_HERE = { ...SAMPLE_RESPONSE, elsewhere: ELSEWHERE }
const ITEMS_HERE = { ...ITEMS_RESPONSE, elsewhere: ELSEWHERE }

const never = () => new Promise(() => {})
const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })

/** The door answers its own machine's rows at once, and the whole as `whole` says. */
const answering = (here, whole) => (first, signal, options) => (options?.here ? Promise.resolve(here) : whole(first, signal))
const word = () => screen.queryByTestId('deck-refreshing')?.textContent ?? null
const machinesShown = () => screen.queryAllByTestId('deck-row').map((row) => row.dataset.machine ?? null)

beforeEach(() => {
  vi.useFakeTimers()
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  act(() => applyDeckFrame({ revisions: { personal: 1 }, your_turn: 2 }))
})

afterEach(() => {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetSeats() })
  vi.resetAllMocks()
  vi.useRealTimers()
})

describe('another machine that does not answer', () => {
  it('does not hold this machine\'s rows back, and the screen says which machine it is reading', async () => {
    api.fetchYourTurn.mockImplementation(answering(TURN_HERE, never))
    api.fetchItems.mockImplementation(answering(ITEMS_HERE, never))
    render(<DeckScreen />)
    await settle()
    expect(machinesShown().length).toBeGreaterThan(0)
    expect(machinesShown().every((machine) => machine === null)).toBe(true)
    expect(word()).toBe(`Reading ${MACHINE}`)
    expect(getBoard().loaded).toBe(true)
    expect(getBoard().books.map((book) => book.name)).toEqual(ITEMS_RESPONSE.books.map((book) => book.name))
  })

  it('has its rows of before stay where they were while it is read again, without saying so on every turn of the clock', async () => {
    let whole = () => Promise.resolve(TURN_WITH_PEER)
    api.fetchYourTurn.mockImplementation(answering(TURN_HERE, (...asked) => whole(...asked)))
    api.fetchItems.mockImplementation(answering(ITEMS_HERE, () => Promise.resolve(ITEMS_WITH_PEER)))
    render(<DeckScreen />)
    await settle()
    const rows = machinesShown()
    expect(rows).toContain(MACHINE)
    expect(word()).toBeNull()
    whole = never
    await act(async () => { await vi.advanceTimersByTimeAsync(PEER_POLL_MS) })
    expect(machinesShown()).toEqual(rows)
    expect(word()).toBeNull()
    expect(getBoard().machines.map((block) => block.machine)).toEqual([MACHINE])
    expect(getDeck().waitingFor).toEqual([])
  })
})

describe('no other machine', () => {
  it('makes each read once, from this machine alone', async () => {
    api.fetchYourTurn.mockResolvedValue({ ...SAMPLE_RESPONSE, elsewhere: { machines: [], books: [] } })
    api.fetchItems.mockResolvedValue({ ...ITEMS_RESPONSE, elsewhere: { machines: [], books: [] } })
    render(<DeckScreen />)
    await settle()
    fireEvent.click(screen.getByTestId('deck-nav-your_turn'))
    expect(api.fetchYourTurn).toHaveBeenCalledTimes(1)
    expect(api.fetchItems).toHaveBeenCalledTimes(1)
    expect(word()).toBeNull()
  })
})
