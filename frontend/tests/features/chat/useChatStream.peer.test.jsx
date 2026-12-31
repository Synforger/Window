// @vitest-environment jsdom
//
// Sends to a peer tab (a tab of another machine): they name no VS Code window, files go as to any tab, and each of the
// refusals of the peer says its sentence. A send that got no answer may have arrived, so nothing is put back to be sent
// again. "Read the conversation again" rebuilds it from what its machine holds, as for any tab.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useState } from 'react'
import { renderHook, act } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/select.ts', () => ({
  chatTransport: {
    subscribe: () => () => {},
    setSubscribedSids: vi.fn(),
    setVoiceSids: vi.fn(),
    getOffset: () => null,
    getConfirmed: () => null,
    confirmHistory: vi.fn(),
    forgetConfirmed: vi.fn(),
    advanceOffset: vi.fn(),
    resetOffset: vi.fn(),
    bumpReconnect: vi.fn(),
    flushOffsets: vi.fn(),
  },
}))
vi.mock('../../../src/transport/connectionStatus.js', () => ({ useConnectionStatus: () => true }))
vi.mock('../../../src/features/voice/index.js', () => ({
  observeVoiceEvent: vi.fn(),
  subscribeVoice: () => () => {},
  voiceOnSids: () => '',
  voiceSpeakerSids: () => '',
  voiceMicSids: () => '',
}))

import { refetchChat, useChatStream } from '../../../src/features/chat/useChatStream.js'
import { setSessions } from '../../../src/state/sessions.js'
import { setLang } from '../../../src/state/locale.js'

const SID = 'ses_far'
const ANSWERED = { ok: true, status: 200, json: async () => ({ ok: true }) }
const refused = (status, code) => {
  const answer = { ok: false, status, json: async () => ({ detail: { code } }) }
  return { ...answer, clone: () => answer }
}

function mountTab(attachments = {}) {
  const clearAttachments = vi.fn()
  const view = renderHook(() => {
    const [messages, setMessages] = useState({ [SID]: [] })
    const [input, setInput] = useState({})
    const stream = useChatStream({
      activeSession: { id: SID, peer: 'home' },
      setMessages,
      input, setInput,
      attachments, clearAttachments,
      scrollToBottom: () => {}, isAtBottomRef: { current: true },
      sendStopIntent: () => {}, onSendFailed: () => {}, onStopUnavailable: () => {},
    })
    return { messages: messages[SID], draft: input[SID], sendMessage: stream.sendMessage, sendAnswer: stream.sendAnswer }
  })
  return { view, clearAttachments }
}

const sends = () => apiFetch.mock.calls.filter(([path]) => path.startsWith(`/pty/${SID}/send`))
const answerSendsWith = (response) => apiFetch.mockImplementation(async (path) => (path.startsWith(`/pty/${SID}/send`) ? response : ANSWERED))
const bubble = (view) => view.result.current.messages.find(m => m.role === 'user')
const file = () => ({ [SID]: [{ file: new File(['x'], 'a.txt') }] })

beforeEach(() => {
  apiFetch.mockReset()
  apiFetch.mockResolvedValue(ANSWERED)
  vi.stubGlobal('alert', vi.fn())
  setSessions([{ id: SID, peer: 'home' }])
  setLang('en')
  sessionStorage.clear()
  window.history.replaceState({}, '', '/?ide_window=w-1&ide_name=proj')
})
afterEach(() => { vi.unstubAllGlobals(); setSessions([]) })

describe('sends to a peer tab', () => {
  it('name no VS Code window, typed alone or with a file', async () => {
    const typed = mountTab()
    await act(async () => { await typed.view.result.current.sendMessage('hello') })
    const withFile = mountTab(file())
    await act(async () => { await withFile.view.result.current.sendMessage('and this') })
    const [[, json], [path, form]] = sends()
    expect(JSON.parse(json.body)).toEqual({ text: 'hello', enter: true })
    expect(path).toBe(`/pty/${SID}/send-with-files`)
    expect([...form.body.keys()]).toEqual(['text', 'files'])
    expect(withFile.clearAttachments).toHaveBeenCalledWith(SID)
  })

  it.each([
    [503, 'peer_tab_unreachable', 'Cannot reach the home machine. Nothing was delivered'],
    [409, 'peer_tab_not_here', 'Do this on the screen of the home machine'],
    [403, 'peer_tab_screen_only', 'Tabs of another machine cannot be used through the address this screen is connected to'],
  ])('that was refused with %i %s puts the text back and marks the bubble', async (status, code) => {
    answerSendsWith(refused(status, code))
    const { view } = mountTab()
    await act(async () => { await view.result.current.sendMessage('hello') })
    expect(view.result.current.draft).toBe('hello')
    expect(bubble(view)).toMatchObject({ sendFailed: true, sendError: { code, peer: 'home' } })
    expect(sends()).toHaveLength(1)
  })

  it('that got no answer (504) is neither sent again nor put back, and the bubble says to check', async () => {
    answerSendsWith(refused(504, 'peer_tab_unconfirmed'))
    const { view } = mountTab()
    await act(async () => { await view.result.current.sendMessage('hello') })
    expect(sends()).toHaveLength(1)
    expect(view.result.current.draft ?? '').toBe('')
    expect(bubble(view).sendFailed).toBeUndefined()
    expect(bubble(view).sendError).toEqual({ code: 'peer_tab_unconfirmed', peer: 'home' })
    expect(view.result.current.messages.filter(m => m.role === 'agent')).toEqual([])
  })

  it('with a file that was refused says the sentence of the peer', async () => {
    answerSendsWith(refused(503, 'peer_tab_unreachable'))
    const { view, clearAttachments } = mountTab(file())
    await act(async () => { await view.result.current.sendMessage('look') })
    expect(globalThis.alert.mock.calls[0][0]).toContain('Cannot reach the home machine')
    expect(view.result.current.draft).toBe('look')
    expect(clearAttachments).not.toHaveBeenCalled()
  })

  it('with a file that got no answer is not left in the bar to be sent again', async () => {
    answerSendsWith(refused(504, 'peer_tab_unconfirmed'))
    const { view, clearAttachments } = mountTab(file())
    await act(async () => { await view.result.current.sendMessage('look') })
    expect(clearAttachments).toHaveBeenCalledWith(SID)
    expect(globalThis.alert).not.toHaveBeenCalled()
    expect(sends()).toHaveLength(1)
  })

  it('of an answer to a question that was refused says why, and the question stays unanswered', async () => {
    answerSendsWith(refused(503, 'peer_tab_unreachable'))
    const { view } = mountTab()
    await act(async () => { await view.result.current.sendAnswer(SID, 'tool-1', 'free words', true, 2) })
    expect(globalThis.alert).toHaveBeenCalledWith('Cannot reach the home machine. Nothing was delivered')
    // the number of "Type something" was refused, so the words are not sent after it
    expect(sends()).toHaveLength(1)
  })
})

describe('reading the conversation of a peer tab again', () => {
  const history = (...texts) => ({
    ok: true,
    status: 200,
    json: async () => ({
      events: texts.map((text, i) => ({ type: 'user_message', sid: SID, uuid: `u-${text}`, text, ts: 1000 + i })),
      positions: texts.map((_, i) => 100 * (i + 1)),
      pos: 100 * texts.length, reached: false, oldest: 100,
    }),
  })

  it('replaces what is on screen with what its machine holds, waiting longer than for a tab of this machine', async () => {
    let held = history('old words')
    apiFetch.mockImplementation(async (path) => (path.startsWith('/jsonl/history/') ? held : ANSWERED))
    const { view } = mountTab()
    const texts = () => view.result.current.messages.map(m => m.text)
    await act(async () => {})
    expect(texts()).toEqual(['old words'])
    held = history('new words', 'newer words')
    await act(async () => { await refetchChat() })
    expect(texts()).toEqual(['new words', 'newer words'])
    expect(globalThis.alert).not.toHaveBeenCalled()
    const asked = apiFetch.mock.calls.filter(([path]) => path.startsWith('/jsonl/history/'))
    expect(asked.at(-1)).toEqual([`/jsonl/history/${SID}`, { timeoutMs: 40_000 }])
  })
})
