// @vitest-environment jsdom
//
// A part loaded late that did not arrive: the screen is left as it is while the server is away, reloaded once when it
// answers (at once when it already does, as after a deploy), never over something unsent, and not again soon after.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const apiFetch = vi.fn()
vi.mock('../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))

import { installPreloadRecovery, RELOAD_GAP_MS } from '../../src/_common/preloadRecovery.js'

const answers = () => apiFetch.mockResolvedValue({ ok: true, status: 200 })
const proxyAlone = () => apiFetch.mockResolvedValue({ ok: false, status: 502 })

function fakeWindow() {
  const target = new EventTarget()
  const stored = new Map()
  return {
    stored,
    sessionStorage: {
      getItem: (key) => (stored.has(key) ? stored.get(key) : null),
      setItem: (key, value) => { stored.set(key, String(value)) },
    },
    addEventListener: target.addEventListener.bind(target),
    /** A part that did not arrive. → whether the screen took it over. */
    fail: () => !target.dispatchEvent(new Event('vite:preloadError', { cancelable: true })),
  }
}

function fakeUnsent(held = false) {
  let listener = null
  const unsent = {
    held,
    hasAny: () => unsent.held,
    subscribe: (fn) => { listener = fn; return () => { listener = null } },
    release: () => { unsent.held = false; listener?.() },
  }
  return unsent
}

const install = ({ unsent = fakeUnsent() } = {}) => {
  const win = fakeWindow()
  const reload = vi.fn()
  installPreloadRecovery({ unsent, win, reload })
  return { win, reload, unsent }
}
const pass = (ms) => vi.advanceTimersByTimeAsync(ms)

beforeEach(() => { vi.useFakeTimers(); apiFetch.mockReset() })
afterEach(() => { vi.useRealTimers() })

describe('a part that did not arrive', () => {
  it('leaves the screen as it is while the server does not answer, and counts no reload', async () => {
    proxyAlone()
    const { win, reload } = install()
    expect(win.fail()).toBe(true)
    await pass(5 * 60_000)
    expect(reload).not.toHaveBeenCalled()
    expect(win.stored.size).toBe(0)
    expect(apiFetch.mock.calls[0][0]).toBe('/healthz')
  })

  it('reloads once when the server answers again, however many parts failed meanwhile', async () => {
    apiFetch.mockRejectedValue(new TypeError('Failed to fetch'))
    const { win, reload } = install()
    win.fail()
    await pass(3000)
    win.fail()
    answers()
    await pass(60_000)
    expect(reload).toHaveBeenCalledTimes(1)
    expect(win.stored.size).toBe(1)
  })

  it('reloads at once when the server answers (= the chunk of an old build is gone)', async () => {
    answers()
    const { win, reload } = install()
    expect(win.fail()).toBe(true)
    await pass(0)
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('is left to the error screen when the screen was reloaded just before', async () => {
    answers()
    const { win, reload } = install()
    win.sessionStorage.setItem('cpc_auto_refresh_at', String(Date.now()))
    expect(win.fail()).toBe(false)
    await pass(0)
    expect(reload).not.toHaveBeenCalled()
    await pass(RELOAD_GAP_MS)
    expect(win.fail()).toBe(true)
    await pass(0)
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('waits until nothing unsent would be lost', async () => {
    answers()
    const { win, reload, unsent } = install({ unsent: fakeUnsent(true) })
    win.fail()
    await pass(60_000)
    expect(reload).not.toHaveBeenCalled()
    unsent.release()
    await pass(0)
    expect(reload).toHaveBeenCalledTimes(1)
  })
})
