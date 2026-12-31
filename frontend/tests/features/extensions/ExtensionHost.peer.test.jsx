// @vitest-environment jsdom
//
// On a tab of another machine the 🧩 list and the frame are that machine's: no address of this machine is opened there,
// and the frames of either machine are kept while the other's tab is on the screen.
import React from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act } from '@testing-library/react'

const MINE = 'https://mine.example.test/board/'
const THEIRS = 'https://home.example.test/ext/board/'

const backend = vi.hoisted(() => ({ lists: {} }))

vi.mock('../../../src/_common/api.js', () => ({
  apiFetch: async (url, options) => {
    if (options?.method === 'HEAD') return { ok: true }
    const list = backend.lists[url]
    return list ? { ok: true, json: async () => list } : { ok: false }
  },
}))

const row = (id, fields = {}) => ({ id, title: id, ...fields })
const item = (id, fields = {}) => ({ id, title: id, icon: '🧩', path: `/ext/${id}/`, view: 'band', ...fields })
const theirs = (id, url) => item(id, { peer: 'home', url })
const of = (tab) => `/extensions?session_id=${tab}`

let ExtensionHost, ExtensionMenu, extensions, setActiveId, setOverlay
beforeEach(async () => {
  // the loaded lists live in the module, so each test starts with fresh ones
  vi.resetModules()
  backend.lists = {
    '/extensions': [item('board', { url: MINE }), item('mine-only')],
    [of('peer_a')]: [theirs('board', THEIRS)],
    [of('peer_none')]: [],
    // a list that names no machine is this machine's, whatever tab was asked for
    [of('peer_wrong')]: [item('board', { url: MINE })],
  }
  const sessions = await import('../../../src/state/sessions.js')
  sessions.setSessions([row('mine'), ...['peer_a', 'peer_none', 'peer_gone', 'peer_wrong'].map((id) => row(id, { peer: 'home' }))])
  setActiveId = sessions.setActiveId
  setOverlay = (await import('../../../src/state/ui.js')).setOverlay
  extensions = await import('../../../src/features/extensions/useExtensions.js')
  ExtensionHost = (await import('../../../src/features/extensions/ExtensionHost.jsx')).default
  ExtensionMenu = (await import('../../../src/features/extensions/ExtensionMenu.jsx')).default
  setActiveId('mine')
})
afterEach(() => { cleanup(); setOverlay('extensionOpen', null) })

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
const go = async (tab) => { act(() => setActiveId(tab)); await settle() }
const open = async (id) => { act(() => setOverlay('extensionOpen', id)); await settle() }
const frames = (view) => [...view.container.querySelectorAll('iframe')]
const shown = (view) => (view.container.querySelector('.extension-band.collapsed') ? []
  : frames(view).filter((f) => !f.classList.contains('inactive')).map((f) => f.getAttribute('src')))

describe('features/extensions — a tab of another machine', () => {
  it("frames that machine's extension, and keeps the frame of this machine's", async () => {
    const view = render(<ExtensionHost />)
    await open('board')
    const [mine] = frames(view)
    await go('peer_a')
    expect(shown(view)).toEqual([THEIRS])
    await go('mine')
    expect(shown(view)).toEqual([MINE])
    expect(frames(view)[0]).toBe(mine)
    expect(frames(view)).toHaveLength(2)
  })

  it.each(['peer_none', 'peer_gone', 'peer_wrong'])('shows nothing of this machine on %s, and keeps its frame', async (tab) => {
    const view = render(<ExtensionHost />)
    await open('mine-only')
    const [mine] = frames(view)
    await go(tab)
    expect(shown(view)).toEqual([])
    await open('board')
    expect(shown(view)).toEqual([])
    expect(frames(view).map((f) => f.getAttribute('src'))).toEqual(['/ext/mine-only/'])
    await go('mine')
    await open('mine-only')
    expect(frames(view)[0]).toBe(mine)
  })

  it('takes a page by the list of the tab on the screen', async () => {
    backend.lists[of('peer_a')] = [{ ...theirs('board', THEIRS), view: 'page' }]
    let isOpen
    function Probe() { isOpen = extensions.usePageExtensionOpen(); return null }
    render(<Probe />)
    await open('board')
    expect(isOpen).toBe(false)
    await go('peer_a')
    expect(isOpen).toBe(true)
    await go('peer_none')
    expect(isOpen).toBe(false)
  })

  it('words an extension that cannot be opened by whose it is', async () => {
    ;(await import('../../../src/state/locale.js')).setLang('ja')
    backend.lists['/extensions'] = [item('board', { https_port: 8443 })]
    backend.lists[of('peer_a')] = [theirs('board', null)]
    const view = render(<ExtensionHost />)
    const words = () => view.getByTestId('extension-unopenable').textContent
    await open('board')
    expect(words()).toBe('Mac の直では開けない拡張です')
    await go('peer_a')
    expect(words()).toBe('この画面からは開けない拡張です')
  })

  it('shows 🧩 for a list that could not be had, and nothing for a machine with no extension', async () => {
    const view = render(<ExtensionMenu />)
    await go('peer_gone')
    expect(view.queryByTestId('extension-menu-toggle')).not.toBeNull()
    await go('peer_none')
    expect(view.queryByTestId('extension-menu-toggle')).toBeNull()
  })
})

describe('features/extensions — the address of an extension of another machine', () => {
  const page = new URL('https://work.example.ts.net/')

  it('is opened as the backend wrote it', async () => {
    expect(extensions.frameUrl(theirs('board', THEIRS), 'peer_a', page)).toBe(THEIRS)
  })

  it.each([
    null, undefined, '/ext/board/', 'javascript:alert(1)', 'https://work.example.ts.net/ext/board/',
    'https://work.example.ts.net:8444/ext/board/', 'http://127.0.0.1:8090/', 'http://localhost/', 'http://[::1]/',
  ])('is nothing for %s: no address of this machine, and none of a loopback', async (url) => {
    expect(extensions.frameUrl(theirs('board', url), 'peer_a', page)).toBeNull()
  })
})
