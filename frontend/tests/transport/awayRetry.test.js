// A conversation or a Deck screen opened while the backend restarts shows its content once the backend is back.
// A write is never made again, and a backend that stays away still ends in the failure.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { apiFetch } from '../../src/_common/api.js'
import { apiFetch as httpFetch } from '../../src/transport/http.ts'
import { registerConnection } from '../../src/transport/connectionStatus.js'
import { fetchHistory } from '../../src/features/chat/historyCatchUp.js'
import { fetchCalendarEvent } from '../../src/features/deck/calendarApi.js'
import { fetchCalendar, fetchYourTurn } from '../../src/features/deck/deckApi.js'

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
const refused = () => { throw new TypeError('Load failed') }
const proxyAlone = () => new Response('Bad Gateway', { status: 502 })
const stopping = () => json({ detail: { code: 'backend_stopping' } }, 503)

let away
let calls
let unregister
beforeEach(() => {
  vi.useFakeTimers()
  away = null
  calls = 0
  unregister = registerConnection(() => away === null)
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    calls += 1
    if (away) return away()
    if (String(url).includes('/jsonl/history/')) return json({ events: [{ type: 'user_message', uuid: 'u1' }], pos: 10 })
    return json({ rows: ['a row'] })
  }))
})
afterEach(() => {
  unregister()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

// Makes `read` while the backend is away as `how`, for 3 s. → what it answers once the backend is back.
async function readOverARestart(how, read) {
  away = how
  const answer = read()
  answer.catch(() => {})
  await vi.advanceTimersByTimeAsync(3_000)
  away = null
  await vi.advanceTimersByTimeAsync(3_000)
  return answer
}

describe.each([['no answer', refused], ['the proxy alone', proxyAlone], ['a stopping backend', stopping]])('opened while there is %s', (_, how) => {
  it('the conversation shows once the backend is back', async () => {
    const history = await readOverARestart(how, () => fetchHistory('ses_a'))
    expect(history?.events).toHaveLength(1)
  })

  it('the Deck screen shows once the backend is back', async () => {
    const deck = await readOverARestart(how, () => fetchYourTurn(null))
    expect(deck.rows).toEqual(['a row'])
  })

  it('the calendar and an event of it show once the backend is back', async () => {
    const range = { start: new Date('2027-01-01T00:00:00Z'), end: new Date('2027-01-08T00:00:00Z') }
    const calendar = await readOverARestart(how, () => fetchCalendar(range))
    expect(calendar.rows).toEqual(['a row'])
    const event = await readOverARestart(how, () => fetchCalendarEvent({ book: 'personal', id: 'e1' }))
    expect(event.rows).toEqual(['a row'])
  })

  it('the other door of the requests waits the same', async () => {
    const response = await readOverARestart(how, () => httpFetch('/sessions'))
    expect(response.status).toBe(200)
  })
})

describe('what is not waited for', () => {
  it('a write is made once', async () => {
    away = proxyAlone
    expect((await apiFetch('/x', { method: 'POST' })).status).toBe(502)
    expect((await httpFetch('/x', { method: 'POST' })).status).toBe(502)
    expect(calls).toBe(2)
  })

  it('a read asked for once is not made again, while the backend is away either', async () => {
    away = proxyAlone
    expect((await apiFetch('/x', { retry: 0 })).status).toBe(502)
    expect(calls).toBe(1)
  })

  it('a refusal of the backend is handed back at once', async () => {
    away = () => json({ detail: { code: 'deck_peer_down' } }, 503)
    expect((await apiFetch('/x')).status).toBe(503)
    expect(calls).toBe(1)
  })

  it('a backend that stays away ends in the same failure', async () => {
    away = proxyAlone
    const answer = apiFetch('/x')
    await vi.advanceTimersByTimeAsync(11_000)
    expect((await answer).status).toBe(502)

    away = refused
    const failure = expect(apiFetch('/x')).rejects.toThrow('Load failed')
    await vi.advanceTimersByTimeAsync(11_000)
    await failure
  })

  it('a cancelled read stops waiting', async () => {
    away = proxyAlone
    const cancel = new AbortController()
    const failure = expect(apiFetch('/x', { signal: cancel.signal })).rejects.toMatchObject({ name: 'AbortError' })
    await vi.advanceTimersByTimeAsync(1_000)
    cancel.abort()
    await failure
  })
})
