// The time limit of the reads of Deck: a read cut off by its own limit is a failure the screen says, a read the screen itself cancels is none, and the read
// that asks another machine waits longer than the backend waits for that machine, so that "it does not answer" comes back.
import { readFileSync } from 'node:fs'
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { fetchItems, fetchOutlook, fetchYourTurn } from '../../../src/features/deck/deckApi.js'
import { applyDeckFrame, getSnapshot, resetDeck } from '../../../src/features/deck/deckState.js'
import { readYourTurn } from '../../../src/features/deck/yourTurnReader.js'
import { SAMPLE_RESPONSE } from './sampleYourTurn.js'

const PEER_CALL = readFileSync(new URL('../../../../backend/peers/peer_call.py', import.meta.url), 'utf8')
const BACKEND_WAITS_MS = Number(PEER_CALL.match(/^PEER_LIST_TIMEOUT_SEC = ([\d.]+)$/m)[1]) * 1000

const answerOf = (body) => ({ ok: true, status: 200, json: async () => body })

/** A fetch that answers after `ms`, or fails as a browser does when it is cut off before. */
const slow = (ms, body) => (url, { signal }) => new Promise((resolve, reject) => {
  const timer = setTimeout(() => resolve(answerOf(body)), ms)
  signal.addEventListener('abort', () => { clearTimeout(timer); reject(new DOMException('aborted', 'AbortError')) })
})

beforeEach(() => { vi.useFakeTimers(); resetDeck() })
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('the time limit of a read', () => {
  it.each([['your turn', fetchYourTurn], ['the rows', fetchItems], ['the outlook', (books, signal) => fetchOutlook(signal)]])(
    'waits for %s longer than the backend waits for a machine that does not answer', async (name, read) => {
      vi.stubGlobal('fetch', vi.fn(slow(BACKEND_WAITS_MS + 3000, { ok: true })))
      const answer = read(null, undefined)
      await vi.advanceTimersByTimeAsync(BACKEND_WAITS_MS + 3000)
      expect(await answer).toEqual({ ok: true })
      expect(fetch).toHaveBeenCalledTimes(1)
    })

  it('is a failure the screen says, and the other machine is no longer said to be read', async () => {
    const here = { ...SAMPLE_RESPONSE, elsewhere: { machines: ['other'], books: [] } }
    vi.stubGlobal('fetch', vi.fn((url, options) => (url.includes('here=true') ? Promise.resolve(answerOf(here)) : slow(600_000, {})(url, options))))
    applyDeckFrame({ revisions: { personal: 1 }, your_turn: 2 })
    const read = readYourTurn()
    await vi.advanceTimersByTimeAsync(1000)
    expect(getSnapshot().waitingFor).toEqual(['other'])
    await vi.advanceTimersByTimeAsync(120_000)
    expect(await read).toBe(false)
    expect(getSnapshot()).toMatchObject({ waitingFor: [], readFailure: 'network', loaded: true })
  })

  it('is no failure when the screen cancelled the read', async () => {
    vi.stubGlobal('fetch', vi.fn(slow(600_000, {})))
    const controller = new AbortController()
    const read = readYourTurn({ signal: controller.signal })
    await vi.advanceTimersByTimeAsync(100)
    controller.abort()
    expect(await read).toBe(false)
    expect(getSnapshot().readFailure).toBeNull()
  })
})
