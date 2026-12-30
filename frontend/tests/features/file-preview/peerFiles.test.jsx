// @vitest-environment jsdom
//
// A file named in the reply of a peer tab (a tab of another machine) is a file of that machine: a press never opens it
// with this machine's OS, the preview reads it with the tab's id and offers no change to it, and a folder, a page or a
// document is left to that machine's screen. A file of this machine opens as before.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, act, fireEvent, waitFor } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args), apiUrl: (path) => path }))

import { openLinkedPath, openPath } from '../../../src/features/file-preview/openPath.js'
import FilePreviewModal from '../../../src/features/file-preview/FilePreviewModal.jsx'
import MessageRenderer from '../../../src/features/chat/MessageRenderer.jsx'
import { fetchEditBaseLine } from '../../../src/features/chat/MessageItem.jsx'
import { ReplyTabContext } from '../../../src/features/chat/writtenPath.js'
import { getSnapshot, setOverlay } from '../../../src/state/ui.js'
import { setSessions } from '../../../src/state/sessions.js'
import { setLang } from '../../../src/state/locale.js'

const reading = (content) => ({ ok: true, status: 200, json: async () => ({ content }) })
// what was asked of the file doors (= the preview also asks for the favorites)
const asked = () => apiFetch.mock.calls.map(([path]) => path).filter(path => path.startsWith('/file'))
const preview = () => [getSnapshot().overlays.previewPath, getSnapshot().overlays.previewTab]

beforeEach(() => {
  apiFetch.mockReset()
  apiFetch.mockResolvedValue(reading('text of the file'))
  vi.stubGlobal('alert', vi.fn())
  setSessions([{ id: 'ses_far', peer: 'home' }, { id: 'ses_here' }])
  setLang('en')
})
afterEach(() => {
  cleanup()
  setOverlay('previewPath', null)
  setSessions([])
  vi.unstubAllGlobals()
})

describe('a path in the reply of a peer tab', () => {
  it.each(['/home/me/notes.md', '/home/me/main.py', '/home/me/shot.png'])(
    'opens %s in the preview and asks no OS to open it', async (path) => {
      await openLinkedPath(path, { tabId: 'ses_far' })
      expect(preview()).toEqual([path, 'ses_far'])
      expect(asked()).not.toContain('/file/os-open')
    })

  it.each(['/home/me/folder/', '/home/me/page.html', '/home/me/spec.pdf', '/home/me/deck.pptx'])(
    'does not open %s and says to open it on that machine', async (path) => {
      await openLinkedPath(path, { tabId: 'ses_far' })
      expect(globalThis.alert).toHaveBeenCalledWith('Open this file on the screen of the home machine')
      expect(preview()[0]).toBeNull()
      expect(getSnapshot().overlays.treeOpen).toBeNull()
      expect(apiFetch).not.toHaveBeenCalled()
    })

  it('asks the OS as before for a tab of this machine', async () => {
    apiFetch.mockResolvedValue({ ok: true, json: async () => ({ opened: true }) })
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_here' })
    expect(asked()).toEqual(['/file/os-open'])
  })

  it('is forgotten as a peer\'s once a path of this machine is opened', async () => {
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_far' })
    openPath('/home/me/main.py')
    expect(preview()).toEqual(['/home/me/main.py', null])
  })
})

describe('the preview of a file of a peer tab', () => {
  it('reads it with the tab\'s id and offers no edit, no save and no favorite', async () => {
    await openLinkedPath('/home/me/main.py', { tabId: 'ses_far' })
    const { container } = render(<FilePreviewModal />)
    await waitFor(() => expect(container.querySelector('.modal-body').textContent).toContain('text of the file'))
    expect(asked()).toEqual(['/file?path=%2Fhome%2Fme%2Fmain.py&session_id=ses_far'])
    expect([...container.querySelectorAll('.modal-actions button')].map(b => b.className)).toEqual(['modal-close'])
  })

  it('asks nothing of the save door for a file in a handover folder', async () => {
    await openLinkedPath('/home/me/handover/main.py', { tabId: 'ses_far' })
    render(<FilePreviewModal />)
    await waitFor(() => expect(asked()).toHaveLength(1))
    expect(asked().filter(path => path.startsWith('/file/download'))).toEqual([])
  })

  it('offers the edit of a file of this machine as before', async () => {
    act(() => setOverlay('previewPath', '/home/me/main.py'))
    const { container } = render(<FilePreviewModal />)
    await waitFor(() => expect(container.querySelector('.modal-edit-btn')).not.toBeNull())
    expect(asked()).toEqual(['/file?path=%2Fhome%2Fme%2Fmain.py'])
  })

  it.each([
    ['a folder written without its last slash', 400, {}, 'Open this file on the screen of the home machine'],
    ['a machine that does not answer', 503, { detail: { code: 'peer_tab_unreachable' } },
      'Cannot reach the home machine. Nothing was delivered'],
  ])('says so for %s', async (_, status, body, sentence) => {
    const answer = { ok: false, status, json: async () => body }
    apiFetch.mockResolvedValue({ ...answer, clone: () => answer })
    await openLinkedPath('/home/me/plans', { tabId: 'ses_far' })
    const { container } = render(<FilePreviewModal />)
    await waitFor(() => expect(container.querySelector('.modal-body .error')?.textContent).toBe(sentence))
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
