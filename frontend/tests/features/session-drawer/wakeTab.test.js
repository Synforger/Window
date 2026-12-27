// @vitest-environment jsdom
//
// Asking the backend to wake a sleeping tab: once for each sleep of the tab, and again only when something changed.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: vi.fn() }))

const { apiFetch } = await import('../../../src/transport/http.ts')
const { wakeTab } = await import('../../../src/features/session-drawer/wakeTab.js')
const { patchSession, setActiveId, setSessions } = await import('../../../src/state/sessions.js')

const settle = () => new Promise((resolve) => setTimeout(resolve, 0))
const asked = () => apiFetch.mock.calls.filter(([path, opts]) => path.endsWith('/wake') && opts?.method === 'POST').map(([path]) => path)
const ONCE = ['/sessions/ses_a/wake']
const TWICE = ['/sessions/ses_a/wake', '/sessions/ses_a/wake']

beforeEach(() => {
  apiFetch.mockReset()
  apiFetch.mockResolvedValue({ ok: true, status: 200 })
  setSessions([{ id: 'ses_a', asleep: true }, { id: 'ses_b', asleep: false }])
  setActiveId('ses_a')
})
afterEach(() => { setSessions([]); vi.restoreAllMocks() })

describe('wakeTab', () => {
  it('asks to wake a sleeping tab once, however often it is called in that sleep', async () => {
    wakeTab('ses_a')
    wakeTab('ses_a')
    await settle()
    wakeTab('ses_a')
    expect(asked()).toEqual(ONCE)
  })

  it('asks nothing for a tab that is awake, one already being woken, one the list does not have, or no tab', () => {
    wakeTab('ses_b')
    wakeTab('ses_z')
    wakeTab(null)
    patchSession('ses_a', { wake: 'waking' })
    wakeTab('ses_a')
    expect(asked()).toEqual([])
  })

  it('asks again once the tab has woken and fallen asleep again', async () => {
    wakeTab('ses_a')
    await settle()
    patchSession('ses_a', { asleep: false })
    patchSession('ses_a', { asleep: true })
    wakeTab('ses_a')
    expect(asked()).toEqual(TWICE)
  })

  it('asks again after the wake failed, once for each failure', async () => {
    wakeTab('ses_a')
    await settle()
    patchSession('ses_a', { wake: 'waking' })
    patchSession('ses_a', { wake: 'failed' })
    wakeTab('ses_a')
    await settle()
    wakeTab('ses_a')
    expect(asked()).toEqual(TWICE)
    patchSession('ses_a', { wake: 'waking' })
    patchSession('ses_a', { wake: 'failed' })
    wakeTab('ses_a')
    expect(asked()).toHaveLength(3)
  })

  it('asks again after a request that did not get through, or that the backend refused', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    apiFetch.mockRejectedValueOnce(new TypeError('network'))
    apiFetch.mockResolvedValueOnce({ ok: false, status: 404 })
    wakeTab('ses_a')
    await settle()
    wakeTab('ses_a')
    await settle()
    wakeTab('ses_a')
    expect(asked()).toHaveLength(3)
  })

  it('asks again after the operator has been to another tab', async () => {
    wakeTab('ses_a')
    await settle()
    setActiveId('ses_b')
    setActiveId('ses_a')
    wakeTab('ses_a')
    expect(asked()).toEqual(TWICE)
  })
})
