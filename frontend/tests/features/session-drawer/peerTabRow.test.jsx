// @vitest-environment jsdom
//
// A peer tab (a tab of another machine) in the conversation list: the same tree, rows and menu as a tab of this machine,
// with the accounts of its own machine. What differs is the mark of its machine not answering. Its pins are places in
// this machine's list.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, renderHook, cleanup, act, fireEvent, waitFor } from '@testing-library/react'

const ACCOUNTS = [{ id: 'work', display_name: 'Work', is_default: true }, { id: 'spare', display_name: 'Spare' }]
const FAR_ACCOUNTS = [{ id: 'far', display_name: 'Far', is_default: true }, { id: 'far2', display_name: 'Far two' }]

const overview = vi.hoisted(() => ({ handler: null }))
vi.mock('../../../src/transport/select.ts', () => ({
  overviewSse: { subscribe: (handler) => { overview.handler = handler; return () => {} } },
}))
const server = vi.hoisted(() => ({ rows: [], asked: [], farAccounts: [], refusal: null, choices: [], sent: [], here: null }))
vi.mock('../../../src/_common/api.js', () => ({
  apiFetch: (path, options) => {
    server.asked.push([options?.method ?? 'GET', path])
    if (options?.body) server.sent.push([path, options.body])
    if (server.refusal && options?.method) {
      const answer = { ok: false, status: 503, json: async () => ({ detail: server.refusal }) }
      return Promise.resolve({ ...answer, clone: () => answer })
    }
    const body = path === '/sessions?peers=1' ? server.rows
      : path === '/accounts' ? ACCOUNTS
        : path.startsWith('/accounts?') ? server.farAccounts
          : path === '/peer-tabs/agents' ? server.choices
            : path === '/peer-tabs/here' ? server.here
            : path === '/sessions?peer=home' ? row('ses_new', 'Far new', { peer: 'home', account_id: 'far' }) : []
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) })
  },
}))
vi.mock('../../../src/features/permission-window/useOpenPermissionWindows.js', () => ({ useOpenPermissionWindows: () => new Set() }))

import SessionDrawer from '../../../src/features/session-drawer/SessionDrawer.jsx'
import { useSessionsOverview } from '../../../src/features/session-drawer/useSessionsOverview.js'
import { moveToAccount, refetchFromBackend, removeSession, renameSession } from '../../../src/features/session-drawer/useSessions.js'
import { tierNames } from '../../../src/features/settings/tierAccountsDraft.js'
import { getSnapshot, setActiveId, setSessions } from '../../../src/state/sessions.js'
import { setOverlay } from '../../../src/state/ui.js'
import { setLang } from '../../../src/state/locale.js'

const APP = 'tiers/App'
const row = (id, title, extra = {}) => ({ id, agent_id: 'agent_a', title, created_at: 1, tier: APP, account_id: 'work', ...extra })
// the tab of a tier with a fork, a child tab, and another tab of the tier with a fork of its own
const TREE = [
  row('ses_head', 'Desk', { created_at: 5, tier_tab: APP, account_pinned: true }),
  row('ses_fork', 'Branch', { parent_id: 'ses_head' }),
  row('ses_kid', 'Errand', { parent_id: 'ses_head', child: true }),
  row('ses_more', 'Notes'),
  row('ses_more_fork', 'Notes branch', { parent_id: 'ses_more' }),
]
const asPeer = rows => rows.map(r => ({ ...r, peer: 'home' }))
const HERE = row('ses_here', 'Here', { created_at: 6, tier_tab: APP })
// a tab the operator made in the folder of the agent: its row says its account whatever the other machine answers
const MINE = row('ses_mine', 'Mine', { tier: 'normal' })
const FAR = [
  row('ses_far', 'Far desk', { created_at: 4, tier_tab: APP, account_id: 'far', account_pinned: true, peer: 'home' }),
  row('ses_far_fork', 'Far branch', { parent_id: 'ses_far', account_id: 'far', peer: 'home' }),
  row('ses_far_kid', 'Far errand', { parent_id: 'ses_far', child: true, account_id: 'far', peer: 'home' }),
]

const rowOf = (container, sid) => container.querySelector(`[data-cpc-sid="${sid}"]`)
const menuButtonOf = (container, sid) => rowOf(container, sid).querySelector('.drawer-item-menu')
const listOf = container => container.querySelector('.drawer-list')
const shown = container => [...container.querySelectorAll('[data-cpc-sid]')].map(el => el.dataset.cpcSid)

async function openList(rows) {
  server.rows = rows
  setSessions(rows)
  setOverlay('drawer', true)
  const view = render(<SessionDrawer />)
  // the accounts have arrived once the first row says which it runs on
  await waitFor(() => expect(view.container.querySelector('.drawer-item-account')).not.toBeNull())
  return view
}

// The menu of a row, as its words
async function menuOf(view, sid) {
  fireEvent.click(menuButtonOf(view.container, sid))
  await waitFor(() => expect(rowOf(view.container, sid).querySelector('.drawer-item-popup')).not.toBeNull())
  return rowOf(view.container, sid).querySelector('.drawer-item-popup')
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  server.asked = []
  server.farAccounts = ACCOUNTS
  server.refusal = null
  server.choices = []
  server.here = { machine: 'company', display_name: 'Office Mac' }
  server.sent = []
  vi.stubGlobal('alert', vi.fn())
  setLang('en')
  setActiveId('ses_head')
})
afterEach(() => { cleanup(); setSessions([]); setOverlay('drawer', false); vi.unstubAllGlobals() })

// The list and a menu of the tree, folded and then opened one mark after another
async function pictures(rows) {
  localStorage.clear()
  sessionStorage.clear()
  const view = await openList(rows)
  const seen = [listOf(view.container).innerHTML]
  for (const mark of ['session-forks-fold', 'session-children-fold', 'session-fold']) {
    fireEvent.click(view.getByTestId(mark))
    seen.push(listOf(view.container).innerHTML)
  }
  for (const sid of ['ses_head', 'ses_fork', 'ses_kid']) {
    seen.push((await menuOf(view, sid)).innerHTML)
    fireEvent.click(menuButtonOf(view.container, sid))
  }
  const ids = shown(view.container)
  cleanup()
  setSessions([])
  return { seen, ids }
}

describe('a tree of peer tabs', () => {
  it('is drawn, folded and offered its menus as the same tree of this machine', async () => {
    const here = await pictures(TREE)
    const far = await pictures(asPeer(TREE))
    expect(here.ids).toEqual(['ses_head', 'ses_fork', 'ses_kid', 'ses_more'])
    expect(far).toEqual(here)
  })

  it('differs only by the mark of a machine that does not answer', async () => {
    const reachable = await openList(asPeer(TREE))
    const before = listOf(reachable.container).innerHTML
    cleanup()
    const view = await openList(asPeer(TREE).map(r => ({ ...r, unreachable: true })))
    const marks = view.container.querySelectorAll('[data-testid="session-unreachable"]')
    expect([...marks].map(m => m.textContent)).toEqual(['Not reachable'])
    marks.forEach(m => m.remove())
    expect(listOf(view.container).innerHTML).toBe(before)
  })

  it('heads its tier though this machine has a tab placed for it, which goes to the folder named after this machine', async () => {
    const view = await openList([HERE, ...FAR])
    expect(shown(view.container)).toEqual(['ses_far'])
    const folder = view.getByTestId('session-folder')
    await waitFor(() => expect(folder.textContent).toContain('Office Mac'))
    fireEvent.click(folder)
    expect(shown(view.container)).toEqual(['ses_far', 'ses_here'])
    fireEvent.click(rowOf(view.container, 'ses_far').querySelector('[data-testid="session-children-fold"]'))
    expect(shown(view.container)).toEqual(['ses_far', 'ses_far_kid', 'ses_here'])
    // its place is its tier's, not one the operator pins
    expect((await menuOf(view, 'ses_here')).querySelector('[data-testid="session-pin-add"]')).toBeNull()
  })

  it('names the folder of this machine by the word for it when the settings give it no name to read', async () => {
    server.here = { machine: 'company', display_name: 'company' }
    setLang('ja')
    const view = await openList([HERE, ...FAR])
    await waitFor(() => expect(view.getByTestId('session-folder').textContent).toContain('会社'))
  })

  it('leaves the list without that folder, and the name unasked, when no peer tab heads a tier', async () => {
    const view = await openList([HERE])
    expect(view.queryByTestId('session-folder')).toBeNull()
    expect(server.asked).not.toContainEqual(['GET', '/peer-tabs/here'])
  })
})

describe('the menu of a peer tab', () => {
  it('has every entry of a tab of this machine', async () => {
    const view = await openList([HERE, ...FAR])
    const popup = await menuOf(view, 'ses_far')
    for (const words of ['Rename', 'Delete', 'Close this tier']) expect(popup.textContent).toContain(words)
    for (const id of ['session-account-pin-toggle', 'session-list-other-toggle', 'session-tier-close']) {
      expect(popup.querySelector(`[data-testid="${id}"]`)).not.toBeNull()
    }
  })

  it('pins it to its folder of this list, on the door of any tab', async () => {
    const plain = row('ses_far_more', 'Far notes', { account_id: 'far', peer: 'home' })
    const view = await openList([HERE, ...FAR, plain])
    fireEvent.click(view.getByTestId('session-fold'))
    const popup = await menuOf(view, 'ses_far_more')
    fireEvent.click(popup.querySelector('[data-testid="session-pin-add"]'))
    await waitFor(() => expect(server.asked).toContainEqual(['POST', '/sessions/ses_far_more/pin']))
  })

  it('pins neither the tab of a tier nor a fork, as for a tab of this machine', async () => {
    const view = await openList([HERE, ...FAR])
    expect((await menuOf(view, 'ses_far')).querySelector('[data-testid="session-pin-add"]')).toBeNull()
    fireEvent.click(menuButtonOf(view.container, 'ses_far'))
    fireEvent.click(rowOf(view.container, 'ses_far').querySelector('[data-testid="session-forks-fold"]'))
    expect((await menuOf(view, 'ses_far_fork')).querySelector('[data-testid="session-pin-add"]')).toBeNull()
  })

  it('names, moves and pins by the accounts of its own machine', async () => {
    server.farAccounts = FAR_ACCOUNTS
    const view = await openList([HERE, ...FAR])
    await waitFor(() => expect(rowOf(view.container, 'ses_far').textContent).toContain('Far'))
    expect(rowOf(view.container, 'ses_far').querySelector('[data-testid="session-account-pinned"]')).not.toBeNull()
    const popup = await menuOf(view, 'ses_far')
    expect(popup.textContent).toContain('Far two')
    expect(popup.textContent).not.toContain('Spare')
    expect(server.asked).toContainEqual(['GET', '/accounts?session_id=ses_far'])
    expect(server.asked).toContainEqual(['GET', '/settings?session_id=ses_far'])
  })

  it('counts the last tab by machine: the only one of each cannot be deleted', async () => {
    const view = await openList([HERE, FAR[0]])
    expect((await menuOf(view, 'ses_far')).querySelector('.danger').disabled).toBe(true)
  })

  it('is not a tab the table of accounts by tier of this machine names a tier from', () => {
    expect(tierNames({ tab_marks: { ses_far: 'abc' } }, [FAR[0]])).toEqual({})
  })
})

describe('a change a peer tab\'s machine did not take', () => {
  const unreachable = { code: 'peer_tab_unreachable', message: 'x', params: { peer: 'home' } }
  const SAID = 'Cannot reach the home machine. Nothing was delivered'

  beforeEach(() => { setSessions([HERE, ...FAR]); server.refusal = unreachable })

  it('keeps the row of a tab it could not close, and says why', async () => {
    await removeSession('ses_far')
    expect(globalThis.alert).toHaveBeenCalledWith(SAID)
    expect(getSnapshot().sessions.map(s => s.id)).toContain('ses_far')
  })

  it('takes a new name back, and says why', async () => {
    await renameSession('ses_far', 'Renamed')
    expect(globalThis.alert).toHaveBeenCalledWith(SAID)
    expect(getSnapshot().sessions.find(s => s.id === 'ses_far').title).toBe('Far desk')
  })

  it('names the machine of a refused move in the screen\'s words', async () => {
    await moveToAccount('ses_far', 'far2')
    expect(globalThis.alert.mock.calls[0][0]).toContain(SAID)
  })
})

describe('a peer tab whose machine does not answer', () => {
  it('asks the list with the peer rows, and says so on the row while the overview says so', async () => {
    const view = await openList([HERE, ...FAR])
    const { container } = view
    renderHook(() => useSessionsOverview({ setLoading: () => {}, optimisticRef: { current: {} } }))
    const snapshot = unreachable => ({
      ses_here: {}, ses_far: { peer: 'home', unreachable }, ses_far_fork: {}, ses_far_kid: {},
    })
    await act(async () => overview.handler(snapshot(true)))
    const said = () => rowOf(container, 'ses_far').querySelector('[data-testid="session-unreachable"]')
    await waitFor(() => expect(said()).not.toBeNull())
    expect(said().textContent).toBe('Not reachable')
    // GET /sessions does not say it: the row keeps it when the list is fetched again
    await act(() => refetchFromBackend())
    expect(server.asked).toContainEqual(['GET', '/sessions?peers=1'])
    expect(said()).not.toBeNull()
    await act(async () => overview.handler(snapshot(false)))
    await waitFor(() => expect(said()).toBeNull())
    expect(getSnapshot().sessions.find(s => s.id === 'ses_far').unreachable).toBe(false)
  })
})

describe('a new tab on another machine', () => {
  const CHOICE = { peer: 'home', agent_id: 'agent_home', display_name: 'Home one' }

  async function pickIt(view) {
    fireEvent.click(view.getByTestId('new-session-button'))
    fireEvent.click(await view.findByText('Home one (home)'))
  }

  it('is offered in the picker after this machine\'s agents, and made there on the accounts of that machine', async () => {
    server.choices = [CHOICE]
    server.farAccounts = FAR_ACCOUNTS
    const view = await openList([MINE, HERE, ...FAR])
    await pickIt(view)
    fireEvent.click(await view.findByRole('button', { name: 'Far two' }))
    await waitFor(() => expect(getSnapshot().activeId).toBe('ses_new'))
    expect(server.asked).toContainEqual(['GET', '/accounts?peer=home'])
    expect(server.sent).toContainEqual(['/sessions?peer=home', JSON.stringify({ agent_id: 'agent_home', account_id: 'far2' })])
    expect(server.asked.filter(([method, path]) => method === 'POST' && path === '/sessions')).toEqual([])
  })

  it('is made on that machine\'s own default when it offers one account or none can be read', async () => {
    server.choices = [CHOICE]
    server.farAccounts = { detail: 'no' }
    const view = await openList([MINE, HERE, ...FAR])
    await pickIt(view)
    await waitFor(() => expect(getSnapshot().activeId).toBe('ses_new'))
    expect(server.sent).toContainEqual(['/sessions?peer=home', JSON.stringify({ agent_id: 'agent_home' })])
  })

  it('says why when that machine cannot be reached', async () => {
    server.choices = [CHOICE]
    server.refusal = { code: 'peer_tab_unreachable', message: 'x', params: { peer: 'home' } }
    server.farAccounts = { detail: server.refusal }
    const view = await openList([MINE, HERE, ...FAR])
    await pickIt(view)
    await waitFor(() => expect(alert).toHaveBeenCalled())
    expect(alert.mock.calls[0][0]).toContain('Cannot reach the home machine. Nothing was delivered')
  })

  it('is not made when the picker is left before the accounts have come', async () => {
    server.choices = [CHOICE]
    server.farAccounts = new Promise(() => {})
    const view = await openList([MINE, HERE, ...FAR])
    await pickIt(view)
    fireEvent.click(view.getByText('Back'))
    expect(await view.findByText('Home one (home)')).not.toBeNull()
    expect(server.asked.filter(([method]) => method === 'POST')).toEqual([])
  })
})
