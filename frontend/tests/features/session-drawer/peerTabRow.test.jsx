// @vitest-environment jsdom
//
// A peer tab (a tab of another machine) in the conversation list: it has the row of a tab of this machine, in the same
// folder, and nothing that would change it from here. A tab of this machine keeps all of it.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, renderHook, cleanup, act, fireEvent, waitFor } from '@testing-library/react'

const LOCAL = { id: 'ses_local', agent_id: 'agent_a', title: 'Desk', created_at: 3, tier: 'tiers/App', tier_tab: 'tiers/App', account_id: 'work' }
const OTHER = { id: 'ses_other', agent_id: 'agent_a', title: 'Notes', created_at: 2, account_id: 'work' }
const PEER = {
  id: 'ses_peer', agent_id: 'agent_a', title: 'Far desk', created_at: 4, tier: 'tiers/App', tier_tab: 'tiers/App',
  account_id: 'work', account_pinned: true, peer: 'home',
}
const ACCOUNTS = [{ id: 'work', display_name: 'Work', is_default: true }, { id: 'spare', display_name: 'Spare' }]

const overview = vi.hoisted(() => ({ handler: null }))
vi.mock('../../../src/transport/select.ts', () => ({
  overviewSse: { subscribe: (handler) => { overview.handler = handler; return () => {} } },
}))
const server = vi.hoisted(() => ({ rows: [], asked: [] }))
vi.mock('../../../src/_common/api.js', () => ({
  apiFetch: (path) => {
    server.asked.push(path)
    const body = path === '/sessions?peers=1' ? server.rows : path === '/accounts' ? ACCOUNTS : []
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) })
  },
}))
vi.mock('../../../src/features/permission-window/useOpenPermissionWindows.js', () => ({ useOpenPermissionWindows: () => new Set() }))

import SessionDrawer from '../../../src/features/session-drawer/SessionDrawer.jsx'
import { useSessionsOverview } from '../../../src/features/session-drawer/useSessionsOverview.js'
import { refetchFromBackend } from '../../../src/features/session-drawer/useSessions.js'
import { folderTree } from '../../../src/features/session-drawer/folderTree.js'
import { tierNames } from '../../../src/features/settings/tierAccountsDraft.js'
import { getSnapshot, setActiveId, setSessions } from '../../../src/state/sessions.js'
import { setOverlay } from '../../../src/state/ui.js'
import { setLang } from '../../../src/state/locale.js'

const rowOf = (container, sid) => container.querySelector(`[data-cpc-sid="${sid}"]`)
const menuButtonOf = (container, sid) => rowOf(container, sid).querySelector('.drawer-item-menu')

async function openList(rows = [LOCAL, OTHER, PEER]) {
  server.rows = rows
  setSessions(rows)
  setOverlay('drawer', true)
  const view = render(<SessionDrawer />)
  // the accounts have arrived once the row of this machine says which it runs on
  await waitFor(() => expect(rowOf(view.container, 'ses_other').textContent).toContain('Work'))
  // the peer tab of a tier sits under the tab of this machine for that tier, folded until its ▾ is pressed
  const fold = view.queryByTestId('session-fold')
  if (fold && !rowOf(view.container, 'ses_peer')) fireEvent.click(fold)
  return view
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  server.asked = []
  setLang('en')
  setActiveId('ses_local')
})
afterEach(() => { cleanup(); setSessions([]); setOverlay('drawer', false) })

describe('the row of a peer tab', () => {
  it('is in the folder of its tier, under the tab of this machine that stands for it', () => {
    const rows = folderTree([PEER, LOCAL], { toggledFolders: new Set(['agent_a/App']) })
    expect(rows.map(row => row.session?.id ?? row.name)).toEqual(['ses_local', 'ses_peer'])
    expect(rows[0].tierHead).toBe(true)
  })

  it.each([
    ['rename', 'Rename'],
    ['closing', 'Delete'],
    ['moving to another account', 'Spare'],
    ['pinning to its account', 'Pin to'],
    ['the account of its child tabs', 'child tabs'],
    ['moving to Other', 'Other'],
    ['pinning to the top', 'Pin to top'],
    ['closing its tier', 'Close this tier'],
    ['its notifications', 'Notif'],
  ])('offers no %s', async (_, words) => {
    const { container } = await openList()
    expect(menuButtonOf(container, 'ses_peer')).toBeNull()
    expect(rowOf(container, 'ses_peer').textContent).not.toContain(words)
  })

  it('leaves the menu of a tab of this machine as it was, with every entry', async () => {
    const { container } = await openList()
    fireEvent.click(menuButtonOf(container, 'ses_local'))
    await waitFor(() => expect(rowOf(container, 'ses_local').querySelector('.drawer-item-popup')).not.toBeNull())
    const popup = rowOf(container, 'ses_local').querySelector('.drawer-item-popup')
    expect(popup.querySelector('[data-testid="session-tier-close"]')).not.toBeNull()
    expect(popup.querySelector('[data-testid="session-account-pin-toggle"]')).not.toBeNull()
    expect(popup.textContent).toContain('Rename')
    expect(popup.textContent).toContain('Spare')
  })

  it('shows no account and no pin of an account, which belong to its own machine', async () => {
    const { container } = await openList()
    expect(rowOf(container, 'ses_peer').textContent).not.toContain('Work')
    expect(rowOf(container, 'ses_peer').querySelector('[data-testid="session-account-pinned"]')).toBeNull()
  })

  it('does not count as a tab of this machine: the only one left here still cannot be deleted', async () => {
    const { container } = await openList([OTHER, PEER])
    fireEvent.click(menuButtonOf(container, 'ses_other'))
    await waitFor(() => expect(container.querySelector('.drawer-item-popup .danger')).not.toBeNull())
    expect(container.querySelector('.drawer-item-popup .danger').disabled).toBe(true)
  })

  it('is not a tab the table of accounts by tier names a tier from', () => {
    expect(tierNames({ tab_marks: { ses_peer: 'abc' } }, [PEER])).toEqual({})
  })
})

describe('a peer tab whose machine does not answer', () => {
  it('asks the list with the peer rows, and says so on the row while the overview says so', async () => {
    const { container } = await openList()
    renderHook(() => useSessionsOverview({ setLoading: () => {}, optimisticRef: { current: {} } }))
    await act(async () => overview.handler({ ses_local: {}, ses_other: {}, ses_peer: { peer: 'home', unreachable: true } }))
    const said = () => rowOf(container, 'ses_peer').querySelector('[data-testid="session-unreachable"]')
    await waitFor(() => expect(said()).not.toBeNull())
    expect(said().textContent).toBe('Not reachable')
    // GET /sessions does not say it: the row keeps it when the list is fetched again
    await act(() => refetchFromBackend())
    expect(server.asked).toContain('/sessions?peers=1')
    expect(said()).not.toBeNull()
    await act(async () => overview.handler({ ses_local: {}, ses_other: {}, ses_peer: { peer: 'home', unreachable: false } }))
    await waitFor(() => expect(said()).toBeNull())
    expect(getSnapshot().sessions.find(s => s.id === 'ses_peer').unreachable).toBe(false)
  })
})
