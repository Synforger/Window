// @vitest-environment jsdom
//
// How often the screen asks for the rows. Several parts of one screen use `useBoard` at the same time (the view, the split bar, the split scope), and what they
// ask for by themselves (on opening, on a new revision, on the 30-second clock) is one read for all of them. A read asked for after a write, or by the retry
// button, is its own, and a read that comes back after a later one does not replace it.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, renderHook, cleanup, screen, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchYourTurn: vi.fn(), fetchChanges: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))

import DeckScreen from '../../../src/features/deck/DeckScreen.jsx'
import { useBoard } from '../../../src/features/deck/useBoard.js'
import { readBoard } from '../../../src/features/deck/boardReader.js'
import { applyReordered, getSnapshot as getBoard, resetBoard } from '../../../src/features/deck/boardState.js'
import { applyDeckFrame, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { PEER_POLL_MS } from '../../../src/features/deck/usePeerPoll.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'
import { ITEMS_WITH_PEER, TURN_WITH_PEER } from './samplePeers.js'
import { SAMPLE_RESPONSE } from './sampleYourTurn.js'

const NO_PEER_TURN = { ...SAMPLE_RESPONSE, peer_machines: [], peer_unreachable: [], peer_down: {} }

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })

/** A fetch that answers when the test says so. */
function held() {
  const calls = []
  const fetcher = () => new Promise((resolve, reject) => { calls.push({ resolve, reject }) })
  return { calls, fetcher }
}

const revision = (number) => act(() => applyDeckFrame({ revisions: { personal: number }, your_turn: 2 }))

beforeEach(() => {
  vi.useFakeTimers()
  api.fetchItems.mockResolvedValue(ITEMS_RESPONSE)
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchYourTurn.mockResolvedValue(NO_PEER_TURN)
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  revision(1)
})

afterEach(() => {
  cleanup()
  act(() => { resetDeck(); resetBoard(); resetSeats() })
  vi.resetAllMocks()
  vi.useRealTimers()
})

describe('opening the screen', () => {
  it('asks for the rows, the outlook, "your turn" and the changes once each', async () => {
    render(<DeckScreen />)
    await settle()
    screen.getByTestId('deck-your-turn')
    expect(api.fetchItems).toHaveBeenCalledTimes(1)
    expect(api.fetchOutlook).toHaveBeenCalledTimes(1)
    expect(api.fetchYourTurn).toHaveBeenCalledTimes(1)
    expect(api.fetchChanges).toHaveBeenCalledTimes(1)
  })

  it('asks for the rows once more for a new revision of a book', async () => {
    render(<DeckScreen />)
    await settle()
    revision(2)
    await settle()
    expect(api.fetchItems).toHaveBeenCalledTimes(2)
    expect(api.fetchOutlook).toHaveBeenCalledTimes(2)
  })

  it('asks for the rows once each 30 seconds while another machine is named, and stops with the screen', async () => {
    api.fetchItems.mockResolvedValue(ITEMS_WITH_PEER)
    api.fetchYourTurn.mockResolvedValue(TURN_WITH_PEER)
    render(<DeckScreen />)
    await settle()
    expect(api.fetchItems).toHaveBeenCalledTimes(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(PEER_POLL_MS) })
    expect(api.fetchItems).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(PEER_POLL_MS) })
    expect(api.fetchItems).toHaveBeenCalledTimes(3)
    cleanup()
    await act(async () => { await vi.advanceTimersByTimeAsync(PEER_POLL_MS * 3) })
    expect(api.fetchItems).toHaveBeenCalledTimes(3)
  })
})

describe('a read shared by several parts of the screen', () => {
  it('still arrives for the others when the one that started it has left', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    const first = renderHook(() => useBoard())
    const second = renderHook(() => useBoard())
    first.unmount()
    await act(async () => { items.calls[0].resolve(ITEMS_RESPONSE) })
    expect(items.calls).toHaveLength(1)
    expect(second.result.current.loaded).toBe(true)
  })

  it('is not joined by a read asked for after a write, nor by the retry button', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    const { result } = renderHook(() => useBoard())
    act(() => { readBoard() })
    expect(items.calls).toHaveLength(2)
    act(() => result.current.reload())
    expect(items.calls).toHaveLength(3)
  })

  it('is asked for anew by a screen opened again while the read of the shut one is still on its way', () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    renderHook(() => useBoard()).unmount()
    renderHook(() => useBoard())
    expect(items.calls).toHaveLength(2)
  })

  it('is asked for again by a part that opens after it has come back', async () => {
    renderHook(() => useBoard())
    await settle()
    renderHook(() => useBoard())
    await settle()
    expect(api.fetchItems).toHaveBeenCalledTimes(2)
  })
})

describe('reads that come back out of order', () => {
  const dayOf = (today) => ({ ...ITEMS_RESPONSE, today })

  it('never put an older picture over a newer one, and never a failure of the older one', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    renderHook(() => useBoard())
    revision(2)
    revision(3)
    expect(items.calls).toHaveLength(3)
    await act(async () => { items.calls[1].resolve(dayOf('2026-12-02')) })
    expect(getBoard().today).toBe('2026-12-02')
    await act(async () => { items.calls[0].resolve(dayOf('2026-12-01')) })
    expect(getBoard().today).toBe('2026-12-02')
    await act(async () => { items.calls[2].resolve(dayOf('2026-12-03')) })
    expect(getBoard().today).toBe('2026-12-03')
  })

  it('still show an older picture that arrives after a newer read has failed', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    renderHook(() => useBoard())
    revision(2)
    await act(async () => { items.calls[1].reject(Object.assign(new Error('slow'), { code: 'network' })) })
    expect(getBoard().readFailure).toBe('network')
    await act(async () => { items.calls[0].resolve(dayOf('2026-12-01')) })
    expect(getBoard().today).toBe('2026-12-01')
    expect(getBoard().readFailure).toBeNull()
  })

  it('keep the places the operator just gave when a read asked for before comes back', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    renderHook(() => useBoard())
    await act(async () => { items.calls[0].resolve(dayOf('2026-12-01')) })
    revision(2)
    act(() => applyReordered('personal', []))
    await act(async () => { items.calls[1].resolve(dayOf('2026-12-02')) })
    expect(getBoard().today).toBe('2026-12-01')
  })

  it('keep the newer picture without a failure line when an older read fails late', async () => {
    const items = held()
    api.fetchItems.mockImplementation(items.fetcher)
    renderHook(() => useBoard())
    revision(2)
    await act(async () => { items.calls[1].resolve(dayOf('2026-12-02')) })
    await act(async () => { items.calls[0].reject(Object.assign(new Error('late'), { code: 'network' })) })
    expect(getBoard().readFailure).toBeNull()
    expect(getBoard().today).toBe('2026-12-02')
  })
})
