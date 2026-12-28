// @vitest-environment jsdom
//
// What the chat keeps in the talk of a row: a message that still begins with the sentence "Talk ›" wrote about the row, once it is delivered, by either door (text only,
// or with attachments), for the tab it was sent to. A held or a failed send keeps nothing, and the pair of sentence and row stays for the send that goes through.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useState } from 'react'
import { renderHook, act } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/features/chat/postSend.js', async (importOriginal) => {
  const real = await importOriginal()
  return { ...real, postSend: (path, options, opts = {}) => real.postSend(path, options, { ...opts, waits: [] }) }
})
const talk = vi.hoisted(() => ({ fetchRowTalks: vi.fn(), postChatTalk: vi.fn() }))
vi.mock('../../../src/features/deck/talkApi.js', () => talk)
vi.mock('../../../src/transport/select.ts', () => ({
  chatTransport: {
    subscribe: () => () => {}, setSubscribedSids: vi.fn(), setVoiceSids: vi.fn(), getOffset: () => null, getConfirmed: () => null, confirmHistory: vi.fn(),
    forgetConfirmed: vi.fn(), advanceOffset: vi.fn(), resetOffset: vi.fn(), bumpReconnect: vi.fn(), flushOffsets: vi.fn(),
  },
}))
vi.mock('../../../src/transport/connectionStatus.js', () => ({ useConnectionStatus: () => true }))
vi.mock('../../../src/features/voice/index.js', () => ({
  observeVoiceEvent: vi.fn(), subscribeVoice: () => () => {}, voiceOnSids: () => '', voiceSpeakerSids: () => '', voiceMicSids: () => '',
}))

import { useChatStream } from '../../../src/features/chat/useChatStream.js'
import { setPrefill, takePrefill } from '../../../src/state/inputPrefill.js'

const ROW = { book: 'personal', id: 3 }
const HEAD = "About the row 'Doors': "
const FILE = { file: new File(['x'], 'a.txt') }

const answer = (body) => apiFetch.mockImplementation(async (path) => ({ ok: true, json: async () => (path.includes('/send') ? body : {}) }))

/** The sentence written for the tab `sid` and taken by its field. */
const headed = (sid) => {
  setPrefill(sid, HEAD, ROW)
  takePrefill(sid)
}

function mount(active, attachments = {}) {
  return renderHook(() => {
    const [, setMessages] = useState({})
    const [input, setInput] = useState({})
    return useChatStream({
      activeSession: { id: active }, setMessages, input, setInput, attachments, clearAttachments: () => {},
      scrollToBottom: () => {}, isAtBottomRef: { current: true }, sendStopIntent: () => {}, onSendFailed: () => {}, onStopUnavailable: () => {},
    })
  })
}

const send = (view, text, to) => act(() => view.result.current.sendMessage(text, to))

beforeEach(() => {
  apiFetch.mockReset()
  talk.postChatTalk.mockReset().mockResolvedValue({ talk: 1 })
  vi.spyOn(window, 'alert').mockImplementation(() => {})
})

describe.each([
  ['the text door', 'send', {}],
  ['the door with attachments', 'send-with-files', { files: [FILE] }],
])('a message about a row sent by %s', (_name, door, extra) => {
  const tabs = (sid) => (extra.files ? { [sid]: extra.files } : {})

  it('is kept in the talk of the row once, for the tab it went to, not the one on screen', async () => {
    const to = `${door}-to`
    headed(to)
    answer({ ok: true })
    const view = mount('on-screen', tabs(to))
    await send(view, `${HEAD}what is this`, to)
    expect(apiFetch.mock.calls.some(([path]) => path === `/pty/${to}/${door}`)).toBe(true)
    expect(talk.postChatTalk.mock.calls).toEqual([[{ ...ROW, text: `${HEAD}what is this`, tab: to }]])
  })

  it('is not kept while the backend only holds it', async () => {
    const to = `${door}-held`
    headed(to)
    answer({ ok: true, held: true })
    await send(mount(to, tabs(to)), `${HEAD}later`)
    expect(talk.postChatTalk).not.toHaveBeenCalled()
  })

  it('is not kept when it fails, and is kept by the send that goes through after', async () => {
    const to = `${door}-again`
    headed(to)
    answer({ ok: false, reason: 'no_window' })
    const view = mount(to, tabs(to))
    await send(view, `${HEAD}try`)
    expect(talk.postChatTalk).not.toHaveBeenCalled()
    answer({ ok: true })
    await send(view, `${HEAD}try`)
    expect(talk.postChatTalk).toHaveBeenCalledTimes(1)
  })
})

describe('keeping it', () => {
  it('is not done for a message whose sentence was taken out', async () => {
    headed('plain')
    answer({ ok: true })
    await send(mount('plain'), 'another matter')
    expect(talk.postChatTalk).not.toHaveBeenCalled()
  })

  it('is not waited for, and its failure leaves the send as delivered', async () => {
    headed('slow')
    answer({ ok: true })
    let fail
    talk.postChatTalk.mockReturnValueOnce(new Promise((_resolve, reject) => { fail = reject }))
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const view = mount('slow')
    await send(view, `${HEAD}one`)
    await send(view, 'two')
    expect(apiFetch.mock.calls.filter(([path]) => path === '/pty/slow/send')).toHaveLength(2)
    await act(async () => fail(new Error('down')))
    expect(warn.mock.calls.filter(([first]) => String(first).startsWith('deck:'))).toHaveLength(1)
    warn.mockRestore()
  })
})
