// The list of this machine's books is asked for as the difference from the one held (`since`), and what the caller gets is always
// the whole list: a difference that does not fit what is held is read again whole, and an older read does not take the place of a
// newer one.
import { describe, it, expect, beforeEach, vi } from 'vitest'

import { KEPT_WAIT_MS, forgetHeldItems, holdKeptItems, readHereItems } from '../../../src/features/deck/heldItems.js'

const row = (id, title = 'a') => ({ id, title })
const whole = (picture, ...items) => ({ ok: true, picture, books: [{ name: 'personal', links: [], items }] })
const difference = (since, picture, items, gone = [], more = {}) => ({ ok: true, since, picture, books: [{ name: 'personal', links: [], items, gone, ...more }] })

/** A fetch that answers when the test says so. */
function held() {
  const calls = []
  const fetcher = (books, signal, options) => new Promise((resolve) => { calls.push({ options, resolve }) })
  return { calls, fetcher }
}

beforeEach(() => forgetHeldItems())

describe('reading the rows of this machine', () => {
  it('asks for every row first, then for what changed, and gives the whole list both times', async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(whole('p1', row(1), row(2), row(3)))
      .mockResolvedValueOnce(difference('p1', 'p2', [row(2, 'b'), row(4)], [3]))
    await readHereItems(fetcher)
    const read = await readHereItems(fetcher)
    expect(fetcher.mock.calls.map((call) => call[2])).toEqual([{ here: true }, { here: true, since: 'p1' }])
    expect(read).toEqual(whole('p2', row(1), row(2, 'b'), row(4)))
  })

  it('puts the rows in the order the answer gives', async () => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(whole('p1', row(1), row(2)))
      .mockResolvedValueOnce(difference('p1', 'p2', [], [], { order: [2, 1] }))
    await readHereItems(fetcher)
    expect(await readHereItems(fetcher)).toEqual(whole('p2', row(2), row(1)))
  })

  it('takes an answer without `since` as the whole list', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(whole('p1', row(1))).mockResolvedValueOnce(whole('p9', row(5)))
    await readHereItems(fetcher)
    expect(await readHereItems(fetcher)).toEqual(whole('p9', row(5)))
  })

  it.each([
    ['is from another picture', difference('p0', 'p2', [row(2)])],
    ['names a book that is not held', { ok: true, since: 'p1', picture: 'p2', books: [{ name: 'other', items: [], gone: [] }] }],
    ['orders a row that is not there', difference('p1', 'p2', [], [], { order: [1, 7] })],
  ])('reads every row again when the difference %s', async (_why, answer) => {
    const fetcher = vi.fn()
      .mockResolvedValueOnce(whole('p1', row(1)))
      .mockResolvedValueOnce(answer)
      .mockResolvedValueOnce(whole('p3', row(1), row(2)))
    await readHereItems(fetcher)
    expect(await readHereItems(fetcher)).toEqual(whole('p3', row(1), row(2)))
    expect(fetcher.mock.calls[2][2]).toEqual({ here: true })
  })

  it('lays each difference over the picture it was asked from, and keeps the one of the latest read', async () => {
    const { calls, fetcher } = held()
    const first = readHereItems(fetcher)
    calls[0].resolve(whole('p1', row(1)))
    await first
    const older = readHereItems(fetcher)
    const newer = readHereItems(fetcher)
    calls[2].resolve(difference('p1', 'p3', [row(3)]))
    expect(await newer).toEqual(whole('p3', row(1), row(3)))
    calls[1].resolve(difference('p1', 'p2', [row(2)]))
    expect(await older).toEqual(whole('p2', row(1), row(2)))
    const next = readHereItems(fetcher)
    expect(calls[3].options).toEqual({ here: true, since: 'p3' })
    calls[3].resolve(difference('p3', 'p3', []))
    expect(await next).toEqual(whole('p3', row(1), row(3)))
  })

  it('holds nothing of an answer without a mark', async () => {
    const fetcher = vi.fn().mockResolvedValue({ ok: true, books: [] })
    await readHereItems(fetcher)
    await readHereItems(fetcher)
    expect(fetcher.mock.calls[1][2]).toEqual({ here: true })
  })
})

describe('the first read of a page that was just loaded', () => {
  const kept = (picture, ...items) => ({ picture, books: whole(picture, ...items).books })

  it('waits for what the device kept and asks for what differs from it', async () => {
    let found
    holdKeptItems(new Promise((resolve) => { found = resolve }))
    const fetcher = vi.fn().mockResolvedValue(difference('p1', 'p2', [row(2)]))
    const read = readHereItems(fetcher)
    await Promise.resolve()
    expect(fetcher).not.toHaveBeenCalled()
    found(kept('p1', row(1)))
    expect(await read).toEqual(whole('p2', row(1), row(2)))
    expect(fetcher.mock.calls[0][2]).toEqual({ here: true, since: 'p1' })
  })

  it.each([
    ['nothing', null],
    ['rows with no mark', { books: [] }],
    ['rows whose mark was given up', { picture: null, books: [] }],
  ])('asks for every row when the device kept %s', async (_what, found) => {
    holdKeptItems(Promise.resolve(found))
    const fetcher = vi.fn().mockResolvedValue(whole('p2', row(1)))
    await readHereItems(fetcher)
    expect(fetcher.mock.calls[0][2]).toEqual({ here: true })
  })

  it('asks for every row when the device takes too long to answer', async () => {
    vi.useFakeTimers()
    holdKeptItems(new Promise(() => {}))
    const fetcher = vi.fn().mockResolvedValue(whole('p2', row(1)))
    const read = readHereItems(fetcher)
    await vi.advanceTimersByTimeAsync(KEPT_WAIT_MS - 1)
    expect(fetcher).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    await read
    expect(fetcher.mock.calls[0][2]).toEqual({ here: true })
    vi.useRealTimers()
  })

  it('keeps what the page has read over what the device kept', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(whole('p5', row(5))).mockResolvedValueOnce(difference('p5', 'p5', []))
    await readHereItems(fetcher)
    holdKeptItems(Promise.resolve(kept('p1', row(1))))
    await readHereItems(fetcher)
    expect(fetcher.mock.calls[1][2]).toEqual({ here: true, since: 'p5' })
  })
})
