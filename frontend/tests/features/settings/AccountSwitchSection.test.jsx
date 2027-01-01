// @vitest-environment jsdom
//
// The switch at the top of the settings screen: one row for each named agent and one for all of them, a button for each
// account that switches at one press, and on the pressed row how far the moves are, what was left, and the tabs that
// failed or stopped at their start, each of which a press opens. The backend is a stub of fetch.
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, cleanup, fireEvent, waitFor, screen, within } from '@testing-library/react'
import SettingsScreen from '../../../src/features/settings/SettingsScreen.jsx'
import { getSnapshot as getSessions } from '../../../src/state/sessions.js'
import { getSnapshot as getUi, setOverlay } from '../../../src/state/ui.js'
import { setLang } from '../../../src/state/locale.js'
import { VIEW } from './fixtures.js'

const ALPHA = { id: 'alpha', display_name: 'ALPHA', account: 'personal', tabs: { personal: 3 } }
const BETA = { id: 'beta', display_name: 'BETA', account: 'work', tabs: { personal: 1, work: 2 } }
const APPLIED = { moving: 3, staying: 1, pinned: 2, by_row: 0, asleep: 0 }
const DONE = { total: 3, moved: 3, failed: [], stuck: [], done: true }
const UNDER_WAY = { total: 3, moved: 1, failed: [], stuck: [], done: false }
const STOPPED = { total: 3, moved: 2, failed: [], stuck: [{ id: 'ses_s', title: '止まったタブ' }], done: true }

const json = (body, status = 200) => new Response(JSON.stringify(body), { status })

let posts
const answered = (progress, unchecked = []) => () => json({ applied: APPLIED, unchecked, progress })
/** `looks` = the progress each look after the press gives, the last one again and again. */
function backend(agents, answer = answered(DONE), { looks = [DONE], progress = null } = {}) {
  posts = []
  let look = 0
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, options = {}) => {
    const path = new URL(String(url), 'http://localhost').pathname
    const method = options.method || 'GET'
    if (path === '/settings' && method === 'GET') return json({ ...VIEW, account_switch: { agents, progress } })
    if (path === '/settings/tier-accounts/agents' && method === 'GET') {
      return json({ progress: looks[Math.min(look++, looks.length - 1)] })
    }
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

  it('names the agents whose folder refused the switch, when the backend names them', async () => {
    const detail = { code: 'account_switch_untrusted', params: { agents: 'ROLE' } }
    backend([ALPHA, BETA], () => json({ detail }, 409))
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(within(row('alpha')).getByRole('alert').textContent)
      .toBe('移す先の口座で ROLE の folder が信頼されていないので、切り替えませんでした'))
  })

  it('keeps the current account pressable while tabs bound to the row are left on another one', async () => {
    backend([{ ...ALPHA, bound_left: 2 }, { ...BETA, account: 'personal' }])
    await open()
    expect(button('alpha', 'personal').disabled).toBe(false)
    expect(button('alpha', 'personal').getAttribute('aria-pressed')).toBe('true')
    expect(button('*', 'personal').disabled).toBe(false)
    expect(button('beta', 'personal').disabled).toBe(true)
    fireEvent.click(button('alpha', 'personal'))
    await waitFor(() => expect(posts).toEqual([{ agents: ['alpha'], account: 'personal' }]))
  })

  it('switches at one press, every agent of the row at once, and shows what it did on that row', async () => {
    backend([ALPHA, BETA])
    await open()
    fireEvent.click(button('*', 'work'))
    await waitFor(() => expect(within(row('*')).getByTestId('settings-switch-result')).toBeTruthy())
    expect(posts).toEqual([{ agents: ['alpha', 'beta'], account: 'work' }])
    expect(row('*').textContent).toContain('移した 3 / 3・失敗 0')
    expect(row('*').textContent).toContain('そのまま 1・固定で残した 2・段の行で残した 0')
    expect(within(row('alpha')).queryByTestId('settings-switch-result')).toBeNull()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('follows the moves until they are done', async () => {
    backend([ALPHA], answered(UNDER_WAY), { looks: [DONE] })
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(row('alpha').textContent).toContain('移した 1 / 3'))
    expect(row('alpha').textContent).toContain('移しています…')
    await waitFor(() => expect(row('alpha').textContent).toContain('移した 3 / 3'), { timeout: 4000 })
    expect(row('alpha').textContent).not.toContain('移しています…')
  })

  it('names the tabs stopped at their start and opens the one pressed', async () => {
    backend([ALPHA], answered(STOPPED))
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(row('alpha').textContent).toContain('起動で止まっているタブ'))
    fireEvent.click(within(row('alpha')).getByRole('button', { name: '止まったタブ' }))
    expect(getSessions().activeId).toBe('ses_s')
    expect(getUi().overlays.settings).toBeFalsy()
  })

  it('lets the current account be pressed again while the last switch has tabs left, to move them', async () => {
    backend([ALPHA, BETA], answered(DONE), { progress: { ...DONE, moved: 2, failed: [{ id: 'ses_f', title: 'f' }] } })
    await open()
    expect(button('alpha', 'personal').disabled).toBe(false)
    fireEvent.click(button('alpha', 'personal'))
    await waitFor(() => expect(posts).toEqual([{ agents: ['alpha'], account: 'personal' }]))
    await waitFor(() => expect(button('alpha', 'personal').disabled).toBe(true))
  })

  it('says how many sleeping tabs move when they wake, and nothing when there are none', async () => {
    const asleep = () => json({ applied: { ...APPLIED, asleep: 4 }, unchecked: [], progress: DONE })
    backend([ALPHA], asleep)
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(row('alpha').textContent).toContain('眠っている 4 本は起きる時に移ります'))
    cleanup()
    backend([ALPHA])
    await open()
    fireEvent.click(button('alpha', 'work'))
    await waitFor(() => expect(within(row('alpha')).getByTestId('settings-switch-result')).toBeTruthy())
    expect(row('alpha').textContent).not.toContain('眠っている')
  })

  it('shows the moves still stopped when the screen is opened again', async () => {
    backend([ALPHA], answered(DONE), { progress: STOPPED })
    await open()
    expect(screen.getByTestId('settings-switch-stuck').textContent).toContain('止まったタブ')
  })

  it('says what could not be checked', async () => {
    backend([ALPHA], answered(DONE, ['login']))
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
