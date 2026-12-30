// @vitest-environment jsdom
//
// A tab being woken in the conversation list: its row follows the overview's `wake` and says so where the sleep mark is.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, renderHook, cleanup, act, waitFor } from '@testing-library/react'

const ROWS = [
  { id: 'ses_asleep', agent_id: 'agent_a', title: 'Asleep', created_at: 4, asleep: true },
  { id: 'ses_waking', agent_id: 'agent_a', title: 'Waking one', created_at: 3, asleep: true },
  { id: 'ses_launch', agent_id: 'agent_a', title: 'Launching', created_at: 2, asleep: false },
  { id: 'ses_failed', agent_id: 'agent_a', title: 'Failed', created_at: 1, asleep: true },
]
const OVERVIEW = {
  ses_asleep: { asleep: true, wake: null },
  ses_waking: { asleep: true, wake: 'waking' },
  ses_launch: { asleep: false, wake: 'waking' },
  ses_failed: { asleep: true, wake: 'failed' },
}

const overview = vi.hoisted(() => ({ handler: null }))
vi.mock('../../../src/transport/select.ts', () => ({
  overviewSse: { subscribe: (handler) => { overview.handler = handler; return () => {} } },
}))
const server = vi.hoisted(() => ({ rows: [] }))
vi.mock('../../../src/_common/api.js', () => ({
  apiFetch: (path) => Promise.resolve({ ok: true, json: () => Promise.resolve(path === '/sessions?peers=1' ? server.rows : []) }),
}))
vi.mock('../../../src/features/permission-window/useOpenPermissionWindows.js', () => ({ useOpenPermissionWindows: () => new Set() }))

import SessionDrawer from '../../../src/features/session-drawer/SessionDrawer.jsx'
import { useSessionsOverview } from '../../../src/features/session-drawer/useSessionsOverview.js'
import { refetchFromBackend } from '../../../src/features/session-drawer/useSessions.js'
import { getSnapshot, setActiveId, setSessions } from '../../../src/state/sessions.js'
import { setOverlay } from '../../../src/state/ui.js'

const wakeOf = (sid) => getSnapshot().sessions.find((s) => s.id === sid)?.wake ?? null
const rowOf = (container, sid) => container.querySelector(`[data-cpc-sid="${sid}"]`)
const followOverview = () => renderHook(() => useSessionsOverview({ setLoading: () => {}, optimisticRef: { current: {} } }))

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  server.rows = ROWS
  setSessions(ROWS)
  setActiveId('ses_asleep')
})
afterEach(() => { cleanup(); setSessions([]); setOverlay('drawer', false) })

describe('the wake of a tab in the list', () => {
  it('follows the overview, and stays on the row when the list is fetched again (GET /sessions does not say it)', async () => {
    followOverview()
    act(() => overview.handler(OVERVIEW))
    expect(wakeOf('ses_waking')).toBe('waking')
    expect(wakeOf('ses_failed')).toBe('failed')
    await act(() => refetchFromBackend())
    expect(wakeOf('ses_waking')).toBe('waking')
    act(() => overview.handler({ ...OVERVIEW, ses_waking: { asleep: false, wake: null } }))
    expect(wakeOf('ses_waking')).toBeNull()
    await act(() => refetchFromBackend())
    expect(wakeOf('ses_waking')).toBeNull()
  })

  it('is on a row that arrives after the snapshot that said it (a device with no saved list)', async () => {
    setSessions([])
    followOverview()
    await act(async () => overview.handler(OVERVIEW))
    await waitFor(() => expect(wakeOf('ses_waking')).toBe('waking'))
  })

  it('says "Waking" in place of the sleep mark while the tab is being woken, and keeps the mark for a wake that failed', async () => {
    setSessions(ROWS.map((row) => ({ ...row, wake: OVERVIEW[row.id].wake })))
    setOverlay('drawer', true)
    const { container } = render(<SessionDrawer />)
    await waitFor(() => expect(rowOf(container, 'ses_failed')).not.toBeNull())
    const marks = (sid) => [
      rowOf(container, sid).querySelector('[data-testid="session-asleep"]')?.textContent ?? null,
      rowOf(container, sid).querySelector('[data-testid="session-waking"]')?.textContent ?? null,
    ]
    expect(marks('ses_asleep')).toEqual(['💤', null])
    expect(marks('ses_waking')).toEqual([null, 'Waking'])
    expect(marks('ses_launch')).toEqual([null, 'Waking'])
    expect(marks('ses_failed')).toEqual(['💤', null])
  })
})
