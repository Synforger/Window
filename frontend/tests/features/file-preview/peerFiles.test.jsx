// @vitest-environment jsdom
//
// A file of the machine of a peer tab (a tab of another machine) is opened, read, saved and written as a file of this
// machine is, on the same doors with the tab's id added: the preview, the file tree, the save button and the favorites
// (that machine's own list). Only one thing differs: no OS is asked to open it.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, fireEvent, waitFor } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args), apiUrl: (path) => path }))
const browser = vi.hoisted(() => ({ openInBrowser: vi.fn(), downloadInBrowser: vi.fn() }))
vi.mock('../../../src/_common/externalBrowser.js', () => browser)

import { openLinkedPath, openPath } from '../../../src/features/file-preview/openPath.js'
import FilePreviewModal from '../../../src/features/file-preview/FilePreviewModal.jsx'
import FileTreePanel from '../../../src/features/file-tree/FileTreePanel.jsx'
import FavoritesQuickPicker from '../../../src/features/file-tree/FavoritesQuickPicker.jsx'
import { _resetFavsForTest } from '../../../src/features/file-tree/favorites.js'
import MessageRenderer from '../../../src/features/chat/MessageRenderer.jsx'
import { fetchEditBaseLine } from '../../../src/features/chat/MessageItem.jsx'
import { ReplyTabContext } from '../../../src/features/chat/writtenPath.js'
import { getSnapshot, openFileOverlay, setOverlay } from '../../../src/state/ui.js'
import { setActiveId, setSessions } from '../../../src/state/sessions.js'
import { setLang } from '../../../src/state/locale.js'

const answer = (body, status = 200) => {
  const response = { ok: status < 400, status, json: async () => body }
  return { ...response, clone: () => response }
}
const reading = (content) => answer({ content })
const UNREACHABLE = [503, { detail: { code: 'peer_tab_unreachable' } }]
const SAID = 'Cannot reach the home machine. Nothing was delivered'
const FOLDER = {
  path: '/home/me',
  entries: [{ name: 'plans', path: '/home/me/plans', is_dir: true }, { name: 'main.py', path: '/home/me/main.py', is_dir: false }],
}
// what was asked of the file doors, and what of the favorites
const asked = () => apiFetch.mock.calls.map(([path]) => path).filter(path => path.startsWith('/file'))
const preview = () => [getSnapshot().overlays.previewPath, getSnapshot().overlays.previewTab]
const tree = () => [getSnapshot().overlays.treeOpen, getSnapshot().overlays.treeTab]
const HERE = { path: '/home/me/plans', name: 'plans', is_dir: true }
const THERE = { path: '/home/me/far.md', name: 'far.md', is_dir: false }
// A door answers by its path: each machine has its own favorites, the folders and the texts are of either
const doors = async (path) => {
  if (path.startsWith('/favorites')) return answer({ favorites: [path.includes('session_id') ? THERE : HERE] })
  if (path.startsWith('/files/tree')) return answer(FOLDER)
  if (path.startsWith('/file/download/check')) return answer({ savable: true })
  return reading('text of the file')
}

beforeEach(() => {
  _resetFavsForTest()
  apiFetch.mockReset()
  apiFetch.mockImplementation(doors)
  browser.openInBrowser.mockReset()
  browser.downloadInBrowser.mockReset()
  setSessions([{ id: 'ses_far', peer: 'home' }, { id: 'ses_here' }])
  setLang('en')
})
afterEach(() => {
  cleanup()
  setOverlay('previewPath', null)
  setOverlay('treeOpen', null)
  setSessions([])
})

describe('a path in the reply of a peer tab', () => {
  it.each(['/home/me/notes.md', '/home/me/main.py', '/home/me/shot.png', '/home/me/spec.pdf', '/home/me/deck.pptx'])(
    'opens %s in the preview of that machine and asks no OS to open it', async (path) => {
      await openLinkedPath(path, { tabId: 'ses_far' })
      expect(preview()).toEqual([path, 'ses_far'])
      expect(asked()).not.toContain('/file/os-open')
    })

  it('opens a folder in the tree of that machine', async () => {
    await openLinkedPath('/home/me/plans/', { tabId: 'ses_far' })
    expect(tree()).toEqual(['/home/me/plans/', 'ses_far'])
  })

  it('opens an HTML page in the browser, read from that machine', async () => {
    await openLinkedPath('/home/me/page.html', { tabId: 'ses_far' })
    expect(browser.openInBrowser).toHaveBeenCalledWith('/file/open?path=%2Fhome%2Fme%2Fpage.html&session_id=ses_far')
    expect(preview()[0]).toBeNull()
  })

  it('opens an HTML page of a handover folder in the preview, which can save it', async () => {
    await openLinkedPath('/home/me/渡す物/page.html', { tabId: 'ses_far' })
    expect(browser.openInBrowser).not.toHaveBeenCalled()
    expect(preview()).toEqual(['/home/me/渡す物/page.html', 'ses_far'])
  })

  it('asks the OS as before for a tab of this machine', async () => {
    apiFetch.mockResolvedValue(answer({ opened: true }))
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_here' })
    expect(asked()).toEqual(['/file/os-open'])
  })

  it('is forgotten as a peer\'s once a path of this machine is opened', async () => {
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_far' })
    await openLinkedPath('/home/me/plans/', { tabId: 'ses_far' })
    openPath('/home/me/main.py')
    openPath('/home/me/plans/')
    expect(preview()).toEqual(['/home/me/main.py', null])
    expect(tree()).toEqual(['/home/me/plans/', null])
  })
})

const buttons = (container) => [...container.querySelectorAll('.modal-actions button')].map(b => b.textContent)

async function previewOf(path, tabId) {
  act(() => openFileOverlay('previewPath', path, tabId))
  const view = render(<FilePreviewModal />)
  await waitFor(() => expect(view.container.querySelector('.modal-body').textContent).toContain('text of the file'))
  return view
}

describe('the preview of a file of a peer tab', () => {
  it('has the buttons of a file of this machine', async () => {
    const here = await previewOf('/home/me/渡す物/main.py', null)
    await waitFor(() => expect(buttons(here.container)).toEqual(['☆', 'Save', 'Edit', '✕']))
    cleanup()
    const far = await previewOf('/home/me/渡す物/main.py', 'ses_far')
    await waitFor(() => expect(buttons(far.container)).toEqual(['☆', 'Save', 'Edit', '✕']))
  })

  it('stars it in that machine\'s list', async () => {
    const view = await previewOf('/home/me/far.md', 'ses_far')
    await waitFor(() => expect(view.getByLabelText('favorite').textContent).toBe('★'))
    fireEvent.click(view.getByLabelText('favorite'))
    await waitFor(() => expect(apiFetch.mock.calls.map(([path]) => path))
      .toContain('/favorites?path=%2Fhome%2Fme%2Ffar.md&session_id=ses_far'))
  })

  it('reads, saves and writes it with the tab\'s id', async () => {
    const view = await previewOf('/home/me/渡す物/main.py', 'ses_far')
    fireEvent.click(await view.findByTestId('file-preview-download'))
    fireEvent.click(view.getByText('Edit'))
    fireEvent.change(view.container.querySelector('.file-editor'), { target: { value: 'new text' } })
    fireEvent.click(view.container.querySelector('.modal-save-btn'))
    fireEvent.click(view.container.querySelector('.confirm-btn.yes'))
    await waitFor(() => expect(view.container.querySelector('.file-editor')).toBeNull())
    const name = 'path=%2Fhome%2Fme%2F%E6%B8%A1%E3%81%99%E7%89%A9%2Fmain.py'
    expect(asked()).toEqual(expect.arrayContaining([
      `/file?${name}&session_id=ses_far`, `/file/download/check?${name}&session_id=ses_far`, '/file?session_id=ses_far',
    ]))
    expect(browser.downloadInBrowser).toHaveBeenCalledWith(`/file/download?${name}&session_id=ses_far`)
    const written = apiFetch.mock.calls.find(([path]) => path === '/file?session_id=ses_far')[1]
    expect(written.method).toBe('PUT')
    expect(JSON.parse(written.body)).toEqual({ path: '/home/me/渡す物/main.py', content: 'new text' })
  })

  it('shows a page or a document in the frame, read from that machine', () => {
    act(() => openFileOverlay('previewPath', '/home/me/spec.pdf', 'ses_far'))
    const { getByTestId } = render(<FilePreviewModal />)
    expect(getByTestId('file-preview-page').getAttribute('src')).toBe('/file/open?path=%2Fhome%2Fme%2Fspec.pdf&session_id=ses_far')
  })

  it('shows a folder written without its last slash in the tree', async () => {
    apiFetch.mockImplementation(async (path) => (path.startsWith('/file?') ? answer({}, 400) : doors(path)))
    await openLinkedPath('/home/me/plans', { tabId: 'ses_far' })
    render(<FilePreviewModal />)
    await waitFor(() => expect(tree()).toEqual(['/home/me/plans', 'ses_far']))
    expect(preview()).toEqual([null, null])
  })

  it('says so when that machine does not answer', async () => {
    apiFetch.mockImplementation(async (path) => (path.startsWith('/file?') ? answer(UNREACHABLE[1], UNREACHABLE[0]) : doors(path)))
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_far' })
    const { container } = render(<FilePreviewModal />)
    await waitFor(() => expect(container.querySelector('.modal-body .error')?.textContent).toBe(SAID))
  })
})

async function treeOf(tabId) {
  act(() => openFileOverlay('treeOpen', '~', tabId))
  const view = render(<FileTreePanel />)
  await waitFor(() => expect(view.queryAllByTestId('tree-entry')).toHaveLength(2))
  return view
}

describe('the file tree of a peer tab', () => {
  it('is drawn as the tree of this machine, with that machine\'s favorites', async () => {
    const here = await treeOf(null)
    await waitFor(() => expect(here.container.querySelector('.tree-favs')?.textContent).toContain('plans'))
    cleanup()
    const far = await treeOf('ses_far')
    await waitFor(() => expect(far.container.querySelector('.tree-favs')?.textContent).toContain('far.md'))
    expect(far.container.querySelector('.tree-favs').textContent).not.toContain('plans')
    expect(far.container.querySelectorAll('.tree-fav-toggle, .tree-fav-row')).toHaveLength(3)
  })

  it('stars a folder in that machine\'s list, and opens a favorite of it in its preview', async () => {
    const view = await treeOf('ses_far')
    fireEvent.click(view.getAllByLabelText('favorite-entry')[0])
    await waitFor(() => expect(apiFetch.mock.calls.filter(([, options]) => options?.method === 'POST').map(([path]) => path))
      .toEqual(['/favorites?session_id=ses_far']))
    fireEvent.click(await view.findByText('far.md'))
    expect(preview()).toEqual(['/home/me/far.md', 'ses_far'])
  })

  it('lists that machine\'s folders and opens a file in its preview', async () => {
    const view = await treeOf('ses_far')
    fireEvent.click(view.getByText('main.py'))
    expect(preview()).toEqual(['/home/me/main.py', 'ses_far'])
    fireEvent.click(view.getByText('plans'))
    await waitFor(() => expect(asked()).toContain('/files/tree?path=%2Fhome%2Fme%2Fplans&session_id=ses_far'))
    expect(asked()).toContain('/files/tree?path=~&session_id=ses_far')
  })

  it('says so when that machine does not answer', async () => {
    apiFetch.mockImplementation(async (path) => (path.startsWith('/files/tree') ? answer(UNREACHABLE[1], UNREACHABLE[0]) : doors(path)))
    act(() => openFileOverlay('treeOpen', '~', 'ses_far'))
    const { container } = render(<FileTreePanel />)
    await waitFor(() => expect(container.querySelector('.tree-body .error')?.textContent).toBe(SAID))
  })
})

describe('the favorites button', () => {
  it('lists the favorites of the machine of the open tab, and opens one on that machine', async () => {
    setActiveId('ses_far')
    const view = render(<FavoritesQuickPicker />)
    fireEvent.click(await view.findByText('far.md'))
    expect(preview()).toEqual(['/home/me/far.md', 'ses_far'])
    expect(view.queryByText('plans')).toBeNull()
  })

  it('lists this machine\'s for a tab of this machine', async () => {
    setActiveId('ses_here')
    const view = render(<FavoritesQuickPicker />)
    fireEvent.click(await view.findByText('plans'))
    expect(tree()).toEqual(['/home/me/plans', null])
  })

  it('says so when that machine does not answer', async () => {
    apiFetch.mockImplementation(async (path) => (path.startsWith('/favorites') ? answer(UNREACHABLE[1], UNREACHABLE[0]) : doors(path)))
    setActiveId('ses_far')
    const { container } = render(<FavoritesQuickPicker />)
    await waitFor(() => expect(container.querySelector('.tree-body .error')?.textContent).toBe(SAID))
  })
})

describe('what a reply of a peer tab reads by itself', () => {
  it('reads its picture with the tab\'s id, and opens it in that machine\'s preview', async () => {
    const opened = vi.fn()
    const { container } = render(
      <ReplyTabContext.Provider value="ses_far">
        <MessageRenderer text="![shot](/home/me/shot.png)" onOpenFile={opened} asWritten />
      </ReplyTabContext.Provider>,
    )
    const picture = container.querySelector('img.md-image')
    expect(picture.getAttribute('src')).toBe('/file/raw?path=%2Fhome%2Fme%2Fshot.png&session_id=ses_far')
    fireEvent.click(picture)
    expect(opened).toHaveBeenCalledWith('/home/me/shot.png')
  })

  it('reads the file of an edit on the machine of the tab, apart from the same path here', async () => {
    apiFetch.mockImplementation(async (path) => reading(path.includes('session_id') ? 'a\nb\nnew' : 'new'))
    expect(await fetchEditBaseLine('/home/me/x.js', 'new', undefined, 'ses_far')).toBe(3)
    expect(await fetchEditBaseLine('/home/me/x.js', 'new')).toBe(1)
    expect(asked()).toEqual(['/file?path=%2Fhome%2Fme%2Fx.js&session_id=ses_far', '/file?path=%2Fhome%2Fme%2Fx.js'])
  })
})
