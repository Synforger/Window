// @vitest-environment jsdom
//
// What a press of running waits for and what it leaves on the screen: the rows the door answered with, with the read of the list behind it.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { act, cleanup, renderHook } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), postRun: vi.fn(), postRunStop: vi.fn(), postSeenChanges: vi.fn() }))
vi.mock('../../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))

import { applyBoardRead, getSnapshot, resetBoard } from '../../../../src/features/deck/boardState.js'
import { readBoard } from '../../../../src/features/deck/boardReader.js'
import { applyDeckFrame, resetDeck } from '../../../../src/features/deck/deckState.js'
import { seeResults, startRun, stopRows } from '../../../../src/features/deck/run/runActions.js'
import { useBoard } from '../../../../src/features/deck/useBoard.js'

const RUN = { at: '2026-12-31T10:00:00+00:00', done_event_id: null, seen: false, stuck: false, blocker: null, stop: null }
const task = (id, extra = {}) => ({ book: 'personal', id, level: 'task', title: `Task ${id}`, state: 'todo', run: null, in_hand: false, ...extra })
const listed = (...items) => ({ ok: true, today: '2026-12-31', books: [{ name: 'personal', items, links: [], health_advice: {} }] })
const picked = (item) => ({ key: `${item.book}:${item.id}`, item })
const shown = (id) => getSnapshot().books[0].items.find((item) => item.id === id)
const show = (...items) => act(() => applyBoardRead({ items: listed(...items), outlook: { accounts: [] } }))
/** A read of the list that does not come back until it is told to. */
function heldRead() {
  let answer
  api.fetchItems.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
  return (items) => answer(listed(...items))
}

beforeEach(() => {
  vi.useFakeTimers()
  heldRead()
  api.fetchOutlook.mockResolvedValue({ accounts: [] })
  api.postSeenChanges.mockResolvedValue({ ok: true })
})
afterEach(() => {
  vi.runOnlyPendingTimers()
  cleanup()
  act(() => { resetBoard(); resetDeck() })
  vi.useRealTimers()
  vi.resetAllMocks()
})

describe('a press of running', () => {
  it('comes back with the answer and shows the started row while the list is still unread', async () => {
    show(task(1), task(2))
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 1 }], refused: [], items: [task(1, { run: RUN, in_hand: true })] })

    const answer = await startRun([picked(task(1))])

    expect(answer.started).toBe(1)
    expect(shown(1).run).toEqual(RUN)
    expect(shown(2)).toEqual(task(2))
  })

  it('comes back with the answer of a stop and shows the row out of the run', async () => {
    const going = task(1, { run: RUN, in_hand: true })
    show(going)
    api.postRunStop.mockResolvedValue({ ok: true, stopped: [{ book: 'personal', item: 1 }], items: [task(1)] })

    await stopRows([picked(going)])

    expect(shown(1).run).toBeNull()
  })

  it('takes a result looked at out of the run at once', async () => {
    const done = task(1, { state: 'done', run: { ...RUN, done_event_id: 7 } })
    show(done)

    await seeResults([picked(done)])

    expect(shown(1).run.seen).toBe(true)
  })

  it('is not undone by a read asked for before it that comes back after it', async () => {
    show(task(1))
    const answerOld = heldRead()
    const old = readBoard()
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 1 }], refused: [], items: [task(1, { run: RUN })] })
    await startRun([picked(task(1))])

    answerOld([task(1)])
    await old

    expect(shown(1).run).toEqual(RUN)
  })

  it('reads the list once: when the frame of its write asks, with no second read of its own', async () => {
    show(task(1))
    renderHook(() => useBoard())
    api.fetchItems.mockClear()
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 1 }], refused: [], items: [task(1, { run: RUN })] })

    await startRun([picked(task(1))])
    act(() => applyDeckFrame({ your_turn: 0, revisions: { personal: 1 } }))
    await act(() => vi.advanceTimersByTimeAsync(60_000))

    expect(api.fetchItems).toHaveBeenCalledTimes(1)
  })

  it('reads the list once also when no frame comes, as with the channel down', async () => {
    show(task(1))
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 1 }], refused: [], items: [task(1, { run: RUN })] })

    await startRun([picked(task(1))])
    await act(() => vi.advanceTimersByTimeAsync(60_000))

    expect(api.fetchItems).toHaveBeenCalledTimes(1)
  })

  it('reads at once, without holding the press, when nothing was taken', async () => {
    show(task(1))
    api.postRun.mockResolvedValue({ ok: true, started: [], refused: [{ book: 'personal', item: 1, code: 'already_running' }], items: [] })

    const answer = await startRun([picked(task(1))])

    expect(answer.refused.map((line) => line.title)).toEqual(['Task 1'])
    expect(api.fetchItems).toHaveBeenCalledTimes(1)
  })

  it('waits for the read, as before, when the backend answers with no rows of its own', async () => {
    show(task(1))
    const answerRead = heldRead()
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 1 }], refused: [] })
    let back = false

    const press = startRun([picked(task(1))]).then(() => { back = true })
    await vi.advanceTimersByTimeAsync(0)
    expect(back).toBe(false)
    answerRead([task(1, { run: RUN })])
    await press

    expect(shown(1).run).toEqual(RUN)
  })

  it('waits for the read for a row of another machine, which the answer does not hold', async () => {
    show(task(1))
    const answerRead = heldRead()
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'far', item: 9 }], refused: [], items: [] })
    let back = false

    const press = startRun([picked(task(9, { book: 'far' }))]).then(() => { back = true })
    await vi.advanceTimersByTimeAsync(0)
    expect(back).toBe(false)
    answerRead([task(1)])
    await press

    expect(back).toBe(true)
  })
})
