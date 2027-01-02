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
import { applyReordered, applyResultsSeen, applyWrittenRows, getSnapshot as getBoard, resetBoard } from '../../../src/features/deck/boardState.js'
import { applyAnswered, applyDeckFrame, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { loadKept, saveKept } from '../../../src/features/deck/keptStore.js'
import { KEEP_DELAY_MS } from '../../../src/features/deck/useKeptPicture.js'
import { installFakeIndexedDB } from '../attachments/fakeIndexedDB.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'
import { QUESTION, SAMPLE_RESPONSE } from './sampleYourTurn.js'

const TURN = { ...SAMPLE_RESPONSE, peer_machines: [], peer_unreachable: [], peer_down: {} }
const never = () => new Promise(() => {})

let records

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
  records = installFakeIndexedDB()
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
  delete globalThis.indexedDB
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

describe('the rows kept on the device with their mark', () => {
  const MARKED = { ...ITEMS_RESPONSE, picture: 'p1' }
  const first = ITEMS_RESPONSE.books[0]
  const asked = (call) => api.fetchItems.mock.calls[call][2]
  /** The difference that changes the title of the first row. */
  const DIFFERENCE = {
    ...MARKED,
    since: 'p1',
    picture: 'p2',
    books: ITEMS_RESPONSE.books.map((book) => ({ ...book, gone: [], items: book === first ? [{ ...first.items[0], title: 'Renamed' }] : [] })),
  }

  beforeEach(() => api.fetchItems.mockResolvedValue(MARKED))

  it('are on the screen as they were kept until the difference from them comes back, and are kept once', async () => {
    await openOnce()
    const before = getBoard().books
    const kept = await loadKept('board')
    expect(Object.keys(kept).sort()).toEqual(['books', 'kinds', 'machines', 'names', 'outlook', 'peers', 'picture', 'today'])
    reloadPage()
    let answer
    api.fetchItems.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    render(<DeckScreen />)
    await settle()
    expect(asked(1)).toEqual({ here: true, since: 'p1' })
    expect(getBoard()).toMatchObject({ books: before, stale: true, picture: 'p1' })
    await act(async () => answer(DIFFERENCE))
    await settle()
    const [renamed, ...others] = getBoard().books[0].items
    expect(renamed.title).toBe('Renamed')
    expect(others).toEqual(before[0].items.slice(1))
    expect(getBoard()).toMatchObject({ stale: false, picture: 'p2' })
  })

  it.each([
    ['a write put its row in place', () => applyWrittenRows([{ ...first.items[0], book: first.name, title: 'Written' }])],
    ['the rows were put in a new order', () => applyReordered(first.name, [{ ...first.items[0], position: 99 }])],
    ['a result was looked at', () => applyResultsSeen([{ book: first.name, eventId: 7 }])],
  ])('have no mark once %s, and the next opening reads every row', async (_why, change) => {
    const inRun = { ...first.items[0], book: first.name, run: { done_event_id: 7, seen: false } }
    api.fetchItems.mockResolvedValue({ ...MARKED, books: [{ ...first, items: [inRun, ...first.items.slice(1)] }, ...ITEMS_RESPONSE.books.slice(1)] })
    await openOnce()
    act(() => { change() })
    await passTime(KEEP_DELAY_MS)
    expect((await loadKept('board')).picture).toBeNull()
    reloadPage()
    await openOnce()
    expect(asked(1)).toEqual({ here: true })
  })

  it('are read as before when they were kept with no mark', async () => {
    api.fetchItems.mockResolvedValue(ITEMS_RESPONSE)
    await openOnce()
    reloadPage()
    await openOnce()
    expect(asked(1)).toEqual({ here: true })
    expect(getBoard().books.map((book) => book.name)).toEqual(ITEMS_RESPONSE.books.map((book) => book.name))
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
  it('is not there on a device that has none, and the last of two saves that overlap stays', async () => {
    expect(await loadKept('turn')).toBeNull()
    await Promise.all([saveKept('turn', { number: 1 }), saveKept('turn', { number: 2 })])
    expect(await loadKept('turn')).toEqual({ number: 2 })
  })

  it('is not read when it was kept in another shape', async () => {
    records.set('turn', { version: 0, picture: { number: 1 } })
    expect(await loadKept('turn')).toBeNull()
  })

  it('leaves no older copy behind a save that fails', async () => {
    await saveKept('turn', { number: 1 })
    const set = records.set.bind(records)
    records.set = () => { throw new Error('QuotaExceededError') }
    await saveKept('turn', { number: 2 })
    records.set = set
    await settle()
    expect(await loadKept('turn')).toBeNull()
  })

  it('is nothing on a device that cannot keep one, and nothing fails', async () => {
    installFakeIndexedDB({ unavailable: true })
    await saveKept('turn', { number: 1 })
    expect(await loadKept('turn')).toBeNull()
  })
})
