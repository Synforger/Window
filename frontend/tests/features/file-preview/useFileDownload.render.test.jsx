// @vitest-environment jsdom
//
// The save button of the preview: it is there when the host hands the file out, and only then.
import { it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, cleanup, fireEvent, act, waitFor } from '@testing-library/react'
import FilePreviewModal from '../../../src/features/file-preview/FilePreviewModal.jsx'
import { setOverlay } from '../../../src/state/ui.js'
import en from '../../../src/i18n/en.json'

const DECK = '/home/me/渡す物/deck.pptx'
const BUTTON = 'file-preview-download'

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

// The host's answers to the check, by path. Any other request (= the text of a file) is refused as not a text.
let checks
beforeEach(() => {
  checks = {}
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
    const asked = new URL(String(url), 'https://host.example')
    if (!asked.pathname.endsWith('/file/download/check')) return json({ detail: 'Not a text file' }, 415)
    return checks[asked.searchParams.get('path')]()
  })
  vi.spyOn(window, 'open').mockImplementation(() => null)
})

afterEach(() => {
  act(() => setOverlay('previewPath', null))
  cleanup()
  vi.restoreAllMocks()
})

function preview(path) {
  act(() => setOverlay('previewPath', path))
  return render(<FilePreviewModal />)
}

it('saves the original of a file the host hands out', async () => {
  checks[DECK] = () => json({ savable: true })
  const { findByTestId } = preview(DECK)
  fireEvent.click(await findByTestId(BUTTON))
  expect(window.open).toHaveBeenCalledTimes(1)
  const opened = new URL(window.open.mock.calls[0][0])
  expect(opened.pathname).toMatch(/\/file\/download$/)
  expect(opened.searchParams.get('path')).toBe(DECK)
})

it('offers a file the preview itself cannot show, and says so instead of why it is not shown', async () => {
  checks['/home/me/渡す物/a.zip'] = () => json({ savable: true })
  const { findByTestId, container } = preview('/home/me/渡す物/a.zip')
  expect(await findByTestId(BUTTON)).toBeTruthy()
  await waitFor(() => expect([...container.querySelectorAll('.error')].map((node) => node.textContent)).toEqual([en['file_preview.save_instead']]))
})

it.each(['/home/me/渡す物/page.html', '/home/me/渡す物/note.md'])('saves %s, which the client shows itself', async (path) => {
  checks[path] = () => json({ savable: true })
  const { findByTestId } = preview(path)
  fireEvent.click(await findByTestId(BUTTON))
  expect(new URL(window.open.mock.calls[0][0]).searchParams.get('path')).toBe(path)
})

it('has no button for a file the host does not hand out', async () => {
  checks['/home/me/渡す物/link.pdf'] = () => json({ savable: false })
  const { queryByTestId } = preview('/home/me/渡す物/link.pdf')
  await waitFor(() => expect(fetch).toHaveBeenCalled())
  await act(async () => {})
  expect(queryByTestId(BUTTON)).toBeNull()
})

it('goes on showing the file when the host gives no answer', async () => {
  checks[DECK] = () => { throw new TypeError('no network') }
  const { queryByTestId } = preview(DECK)
  await waitFor(() => expect(fetch).toHaveBeenCalled())
  await act(async () => {})
  expect(queryByTestId(BUTTON)).toBeNull()
  expect(queryByTestId('file-preview-page')).toBeTruthy()
})

it('does not ask about a file outside a handover folder', async () => {
  for (const path of ['/home/me/a.pdf', '/home/me/渡す物_old/a.pdf', '/home/me/渡す物.pdf']) {
    const { queryByTestId, unmount } = preview(path)
    await act(async () => {})
    expect(queryByTestId(BUTTON)).toBeNull()
    unmount()
  }
  const asked = fetch.mock.calls.map(([url]) => new URL(String(url), 'https://host.example').pathname)
  expect(asked.filter((pathname) => pathname.includes('/file/download'))).toEqual([])
})

it('says why a file is too large in place of the button', async () => {
  checks['/home/me/渡す物/a.zip'] = () => json({ detail: { code: 'file_too_large', message: 'x', params: { limit: '500MB' } } }, 413)
  const { findByText, queryByTestId, container } = preview('/home/me/渡す物/a.zip')
  expect(await findByText(/500MB/)).toBeTruthy()
  expect(container.querySelectorAll('.error')).toHaveLength(1)
  expect(queryByTestId(BUTTON)).toBeNull()
})

it('does not offer the next file by the answer to the one before', async () => {
  checks[DECK] = () => json({ savable: true })
  let answer
  checks['/home/me/渡す物/other.pdf'] = () => new Promise((resolve) => { answer = resolve })
  const { findByTestId, queryByTestId } = preview(DECK)
  await findByTestId(BUTTON)
  act(() => setOverlay('previewPath', '/home/me/渡す物/other.pdf'))
  expect(queryByTestId(BUTTON)).toBeNull()
  await act(async () => { answer(json({ savable: false })) })
  expect(queryByTestId(BUTTON)).toBeNull()
})
