// @vitest-environment jsdom
//
// The switch at the top of the settings screen: one row for each named agent and one for all of them, a button for each
// account that switches at one press, and on the pressed row what it did. The backend is a stub of fetch.
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, cleanup, fireEvent, waitFor, screen, within } from '@testing-library/react'
import SettingsScreen from '../../../src/features/settings/SettingsScreen.jsx'
import { setOverlay } from '../../../src/state/ui.js'
import { setLang } from '../../../src/state/locale.js'
import { VIEW } from './fixtures.js'

const ALPHA = { id: 'alpha', display_name: 'ALPHA', account: 'personal', tabs: { personal: 3 } }
const BETA = { id: 'beta', display_name: 'BETA', account: 'work', tabs: { personal: 1, work: 2 } }
const APPLIED = { moving: 3, staying: 1, pinned: 2, by_row: 0, busy: 0 }

const json = (body, status = 200) => new Response(JSON.stringify(body), { status })

let posts
function backend(agents, answer = () => json({ applied: APPLIED, unchecked: [] })) {
  posts = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    const path = new URL(String(url), 'http://localhost').pathname
    const method = options.method || 'GET'
    if (path === '/settings' && method === 'GET') return json({ ...VIEW, account_switch: { agents } })
    if (path === '/settings/tier-accounts/agents' && method === 'POST') {
      posts.push(JSON.parse(options.body))
      return answer()
    }
    if (path === '/sessions' || path === '/agents') return json([])
    return json({}, 404)
  })
}

async function open() {
  setOverlay('settings', true)
  render(<SettingsScreen />)
  await screen.findByTestId('settings-screen')
  await waitFor(() => expect(screen.getByTestId('settings-accounts')).toBeTruthy())
}

const row = key => screen.getByTestId(`settings-switch-${key}`)
const button = (key, account) => screen.getByTestId(`settings-switch-${key}-${account}`)

describe('the switch of whole agents', () => {
  beforeEach(() => setLang('ja'))
  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    setOverlay('settings', false)
  })

  it('shows nothing when the settings name no agent', async () => {
    backend([])
    await open()
    expect(screen.queryByTestId('settings-switch')).toBeNull()
  })

  it('shows a row for each agent and one for both, with the tabs by account and the current account unpressable', async () => {
    backend([ALPHA, BETA])
    await open()
    expect(within(row('alpha')).getByTestId('settings-switch-counts').textContent).toBe('Work 0 本 ・ 個人 3 本')
    expect(within(row('*')).getByText('両方')).toBeTruthy()
    expect(within(row('*')).getByTestId('settings-switch-counts').textContent).toBe('Work 2 本 ・ 個人 4 本')
    expect(button('alpha', 'personal').disabled).toBe(true)
    expect(button('alpha', 'work').disabled).toBe(false)
    expect(button('*', 'personal').disabled).toBe(false)          // the two are not on one account
    expect(button('*', 'work').disabled).toBe(false)
  })

  it('switches at one press, every agent of the row at once, and shows what it did on that row', async () => {
    backend([ALPHA, BETA])
    await open()
    fireEvent.click(button('*', 'work'))
    await waitFor(() => expect(within(row('*')).getByTestId('settings-switch-result')).toBeTruthy())
    expect(posts).toEqual([{ agents: ['alpha', 'beta'], account: 'work' }])
    expect(row('*').textContent).toContain('移る 3・そのまま 1・固定で残した 2・段の行で残した 0・手が離せない 0')
    expect(within(row('alpha')).queryByTestId('settings-switch-result')).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('says what could not be checked', async () => {
    backend([ALPHA], () => json({ applied: APPLIED, unchecked: ['login'] }))
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(row('alpha').textContent).toContain('移す先のログインは確かめられませんでした'))
  })

  it('says why a switch was refused, in the language of the screen', async () => {
    backend([ALPHA], () => json({ detail: { code: 'account_switch_untrusted', message: 'x' } }, 409))
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(within(row('alpha')).getByRole('alert').textContent)
      .toBe('移す先の口座で folder が信頼されていないので、切り替えませんでした'))
  })
})
