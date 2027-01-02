// @vitest-environment jsdom
//
// Words sent while the machine is away (2027-01-03: 20 minutes, for an update of its system): none is handed back, all
// reach the tab once it is back, in their order and once each, also when the page was closed meanwhile.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useState } from 'react'
import { renderHook, act } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/select.ts', () => ({
  chatTransport: new Proxy({}, { get: (_, name) => (name === 'subscribe' ? () => () => {} : name === 'getOffset' || name === 'getConfirmed' ? () => null : () => {}) }),
}))
vi.mock('../../../src/transport/connectionStatus.js', () => ({ useConnectionStatus: () => true }))
vi.mock('../../../src/features/voice/index.js', () => ({
  observeVoiceEvent: () => {}, subscribeVoice: () => () => {}, voiceOnSids: () => '', voiceSpeakerSids: () => '', voiceMicSids: () => '',
}))

import { useChatStream } from '../../../src/features/chat/useChatStream.js'
import { KEEP_TRYING_MS, readUnsentTexts } from '../../../src/features/chat/unsentTexts.js'
import { hasPendingSends } from '../../../src/state/pendingSends.js'

const SID = 'ses_a'
const MINUTE = 60_000
const WORDS = ['一つ目', '二つ目', '三つ目', '四つ目', '五つ目', '六つ目', '七つ目']

/** A machine that answers nothing until `machine.isBack`; back, it types a key once. */
function machineAway() {
  const machine = { isBack: false, typed: [] }
  const keys = new Set()
  apiFetch.mockImplementation(async (path, options) => {
    if (!path.startsWith(`/pty/${SID}/send`)) return { ok: true, json: async () => ({}) }
    if (!machine.isBack) throw new TypeError('Failed to fetch')
    const key = options.headers['Idempotency-Key']
    if (!keys.has(key)) machine.typed.push(options.body instanceof FormData ? options.body.get('text') : JSON.parse(options.body).text)
    keys.add(key)
    return new Response(JSON.stringify({ ok: true }), { status: 200 })
  })
  return machine
}

function openPage(saved = [], attachments = {}) {
  return renderHook(() => {
    const [messages, setMessages] = useState({ [SID]: saved })
    const [input, setInput] = useState({})
    const { sendMessage } = useChatStream({
      activeSession: { id: SID }, setMessages, input, setInput, attachments, clearAttachments: () => {},
      scrollToBottom: () => {}, isAtBottomRef: { current: true }, sendStopIntent: () => {}, onSendFailed: () => {}, onStopUnavailable: () => {},
    })
    return { bubbles: messages[SID].filter(m => m.role === 'user'), all: messages[SID], sendMessage, draft: input[SID] }
  })
}

const pass = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const say = (view, text, options) => act(async () => { view.result.current.sendMessage(text, SID, options); await vi.advanceTimersByTimeAsync(0) })

beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); apiFetch.mockReset(); vi.stubGlobal('alert', vi.fn()) })
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('words sent while the machine is away', () => {
  it('all seven reach the tab after 20 minutes, in their order and once each, and none is handed back', async () => {
    const machine = machineAway()
    const view = openPage()
    for (const words of WORDS) { await say(view, words); await pass(2 * MINUTE) }
    await pass(6 * MINUTE)
    const { bubbles, all, draft } = view.result.current
    expect(bubbles.map(m => [m.text, m.waitsForServer, m.sendFailed])).toEqual(WORDS.map(words => [words, true, undefined]))
    expect(all).toHaveLength(WORDS.length)              // no "thinking" bubble for an answer that is not coming yet
    expect(draft).toBeFalsy()
    expect(hasPendingSends()).toBe(true)                // a reload waits for them
    machine.isBack = true
    await pass(10_000)
    expect(machine.typed).toEqual(WORDS)
    expect(view.result.current.bubbles.some(m => m.waitsForServer || m.sendFailed)).toBe(false)
    expect(readUnsentTexts()).toEqual([])
    expect(hasPendingSends()).toBe(false)
    view.unmount()
  })

  it('reach the tab from the next start of the page when it was closed meanwhile, before what is sent then', async () => {
    localStorage.setItem('cpc_unsent_texts', JSON.stringify(WORDS.slice(0, 3).map((text, i) => (
      { send_id: `k${i}`, to: SID, text, at: Date.now() - MINUTE, body: JSON.stringify({ text, enter: true }) }))))
    const machine = machineAway()
    const view = openPage(WORDS.slice(0, 3).map((text, i) => ({ id: `b${i}`, send_id: `k${i}`, role: 'user', text })))
    await say(view, WORDS[3])
    await pass(MINUTE)
    expect(view.result.current.bubbles.every(m => m.waitsForServer)).toBe(true)
    machine.isBack = true
    await pass(10_000)
    expect(machine.typed).toEqual(WORDS.slice(0, 4))
    expect(readUnsentTexts()).toEqual([])
    view.unmount()
  })

  it('a message with attachments waits too', async () => {
    const machine = machineAway()
    const view = openPage([], { [SID]: [{ file: new File(['x'], 'a.txt') }] })
    await say(view, '見て')
    await pass(20 * MINUTE)
    expect(view.result.current.bubbles[0].waitsForServer).toBe(true)
    machine.isBack = true
    await pass(10_000)
    expect(machine.typed).toEqual(['見て'])
    expect(globalThis.alert).not.toHaveBeenCalled()
    view.unmount()
  })

  it('go back into the input after a day, and one that went back is not sent later', async () => {
    const machine = machineAway()
    localStorage.setItem('cpc_unsent_texts', JSON.stringify([
      { send_id: 'old', to: SID, text: '昨日の言葉', at: Date.now() - KEEP_TRYING_MS, body: '{"text":"昨日の言葉","enter":true}' }]))
    const view = openPage([{ id: 'b', send_id: 'old', role: 'user', text: '昨日の言葉' }])
    await pass(MINUTE)
    expect(view.result.current.draft).toBe('昨日の言葉')
    expect(view.result.current.bubbles[0].sendFailed).toBe(true)
    machine.isBack = true
    await pass(MINUTE)
    expect(machine.typed).toEqual([])
    view.unmount()
  })

  it.each([['an answer to a question', { answersChoice: true }], ['a spoken turn', { voice: 'conversation' }]])(
    '%s is handed back at once, as it is meant for that moment', async (_, options) => {
      machineAway()
      const view = openPage()
      await say(view, 'はい', options)
      await pass(MINUTE)
      expect(view.result.current.draft).toBe('はい')
      expect(view.result.current.bubbles[0].sendFailed).toBe(true)
      expect(readUnsentTexts()).toEqual([])
      view.unmount()
    })
})
