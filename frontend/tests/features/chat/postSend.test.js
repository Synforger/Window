// A send that meets the backend while an update restarts it: posted again until the backend is back, typed once, and
// only the answers of the proxy in front of it are posted again, never the backend's own.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))

import { postSend, RETRY_WAITS_MS } from '../../../src/features/chat/postSend.js'

const OPTIONS = { headers: { 'Idempotency-Key': 'k1' }, body: '{"text":"hi","enter":true}' }
const json = (status, body) => new Response(JSON.stringify(body), { status })
/** What `tailscale serve` answers when it gets no answer from the backend: a status and no body. */
const proxyAlone = (status = 502) => new Response(null, { status })

/**
 * A backend behind a proxy, away for `awayMs` from now. Back, it types a key once and answers a repeat with `deduped`,
 * as `backend/terminal/send_dedup.py` does.
 */
function restartingBackend(awayMs, whileAway) {
  const backAt = Date.now() + awayMs
  const typed = []
  apiFetch.mockImplementation(async (_path, options) => {
    if (Date.now() < backAt) return whileAway()
    const key = options.headers['Idempotency-Key']
    if (typed.includes(key)) return json(200, { ok: true, deduped: true })
    typed.push(key)
    return json(200, { ok: true })
  })
  return typed
}

/** The result of `posting` after every wait has passed. */
async function afterTheWaits(posting) {
  const settled = posting.then(value => ({ value }), error => ({ error }))
  await vi.runAllTimersAsync()
  return settled
}

beforeEach(() => { vi.useFakeTimers(); apiFetch.mockReset() })
afterEach(() => { vi.useRealTimers() })

describe('a send while the backend restarts', () => {
  const refused = () => { throw new TypeError('Failed to fetch') }

  it.each([
    ['2 s behind the proxy', 2000, proxyAlone],
    ['5 s behind the proxy', 5000, proxyAlone],
    ['2 s with no proxy', 2000, refused],
    ['5 s with no proxy', 5000, refused],
  ])('reaches a backend that is away for %s, and is typed once', async (_, awayMs, whileAway) => {
    const typed = restartingBackend(awayMs, whileAway)
    const { value } = await afterTheWaits(postSend('/pty/a/send', OPTIONS))
    expect(await value.json()).toEqual({ ok: true })
    expect(typed).toEqual(['k1'])
  })

  it('waits 10 s in all, then hands back the last answer of the proxy', async () => {
    apiFetch.mockImplementation(async () => proxyAlone())
    const startedAt = Date.now()
    const { value } = await afterTheWaits(postSend('/pty/a/send', OPTIONS))
    expect(value.status).toBe(502)
    expect(apiFetch).toHaveBeenCalledTimes(RETRY_WAITS_MS.length + 1)
    expect(Date.now() - startedAt).toBe(10_000)
  })

  it('ends after three tries that each ran into their time limit', async () => {
    apiFetch.mockRejectedValue(Object.assign(new Error('signal is aborted'), { name: 'AbortError' }))
    const { error } = await afterTheWaits(postSend('/pty/a/send', OPTIONS))
    expect(error.name).toBe('AbortError')
    expect(apiFetch).toHaveBeenCalledTimes(3)
  })
})

describe('which answers are posted again', () => {
  const posts = async (answer) => {
    apiFetch.mockImplementation(async () => answer())
    await afterTheWaits(postSend('/pty/a/send', OPTIONS, { waits: [0] }))
    return apiFetch.mock.calls.length
  }

  it.each([
    ['502 with no body (the proxy got no answer)', () => proxyAlone(502)],
    ['503 with a text body (the proxy is closed)', () => new Response('proxy is closed\n', { status: 503 })],
    ['504 with a page of HTML (a proxy gave up)', () => new Response('<h1>504</h1>', { status: 504 })],
    ['502 with JSON that names neither detail nor code', () => json(502, { message: 'bad gateway' })],
  ])('again: %s', async (_, answer) => {
    expect(await posts(answer)).toBe(2)
  })

  it.each([
    ['503 backend_stopping', () => json(503, { detail: { code: 'backend_stopping' } })],
    ['503 peer_tab_unreachable', () => json(503, { detail: { code: 'peer_tab_unreachable' } })],
    ['504 peer_tab_unconfirmed', () => json(504, { detail: { code: 'peer_tab_unconfirmed' } })],
    ['503 with a detail that is a sentence', () => json(503, { detail: 'pty queue full' })],
    ['502 with a code at the top', () => json(502, { code: 'device_failed' })],
    ['500', () => new Response('Internal Server Error', { status: 500 })],
    ['404', () => json(404, { detail: 'gone' })],
    ['200', () => json(200, { ok: false, reason: 'not_ready' })],
  ])('as it is: %s', async (_, answer) => {
    expect(await posts(answer)).toBe(1)
  })

  it('leaves the body of the answer it hands back to be read', async () => {
    apiFetch.mockResolvedValue(json(503, { detail: { code: 'backend_stopping' } }))
    const { value } = await afterTheWaits(postSend('/pty/a/send', OPTIONS))
    expect((await value.json()).detail.code).toBe('backend_stopping')
  })
})

describe('a post that may not be typed twice (= a key with no Enter)', () => {
  const key = (answer) => {
    apiFetch.mockImplementation(async () => answer())
    return afterTheWaits(postSend('/pty/a/send', { body: '{"key":"Escape"}' }, { waits: [0, 0], isRepeatSafe: false }))
  }

  it.each([502, 503])('is posted again while the proxy answers %i', async (status) => {
    await key(() => proxyAlone(status))
    expect(apiFetch).toHaveBeenCalledTimes(3)
  })

  it('is not posted again when the proxy gave up waiting (504)', async () => {
    const { value } = await key(() => proxyAlone(504))
    expect(value.status).toBe(504)
    expect(apiFetch).toHaveBeenCalledTimes(1)
  })

  it('is not posted again when the request just failed: it may have arrived', async () => {
    const { error } = await key(() => { throw new TypeError('Load failed') })
    expect(error.message).toBe('Load failed')
    expect(apiFetch).toHaveBeenCalledTimes(1)
  })

  it('is dropped when it is no longer meant', async () => {
    apiFetch.mockImplementation(async () => proxyAlone())
    const { value } = await afterTheWaits(
      postSend('/pty/a/send', {}, { isRepeatSafe: false, isStillMeant: () => false }))
    expect(value).toBeNull()
    expect(apiFetch).toHaveBeenCalledTimes(1)
  })
})
