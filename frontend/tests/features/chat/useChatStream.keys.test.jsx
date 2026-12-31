// @vitest-environment jsdom
//
// The stop button and the answers to a question while the backend restarts: posted again until the backend is back,
// and never at a later answer than the one they were pressed at. A key that may have arrived is not posted again.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useState } from 'react'
import { renderHook, act } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: (...args) => apiFetch(...args) }))
// the handler the chat gives the stream, so a test can hand it an event
const events = { emit: () => {} }
vi.mock('../../../src/transport/select.ts', () => ({
  chatTransport: {
    subscribe: (handler) => { events.emit = handler; return () => {} },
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
const connection = { isOnline: true }
vi.mock('../../../src/transport/connectionStatus.js', () => ({ useConnectionStatus: () => connection.isOnline }))
vi.mock('../../../src/features/voice/index.js', () => ({
  observeVoiceEvent: vi.fn(),
  subscribeVoice: () => () => {},
  voiceOnSids: () => '',
  voiceSpeakerSids: () => '',
  voiceMicSids: () => '',
}))

import { useChatStream } from '../../../src/features/chat/useChatStream.js'
import { setLang } from '../../../src/state/locale.js'
import { hasPendingSends } from '../../../src/state/pendingSends.js'

const SID = 'ses_a'
const NOT_SENT = 'The key did not get through. Press it again'
const UNCONFIRMED = 'The key may not have arrived. Look at the screen, and press it again if needed'
const json = (body) => new Response(JSON.stringify(body), { status: 200 })

/** A backend behind a proxy that answers 502 alone while it is away. `typed` is what reached the backend. */
function backend() {
  const state = { isAway: false, typed: [], tries: 0 }
  apiFetch.mockImplementation(async (path, options) => {
    if (path !== `/pty/${SID}/send`) return json({ ok: true })
    state.tries += 1
    if (state.isAway) return new Response(null, { status: 502 })
    const body = JSON.parse(options.body)
    state.typed.push(body.key || body.text)
    return json({ ok: true })
  })
  return state
}

function mountTab({ sendStopIntent = () => {} } = {}) {
  return renderHook(() => {
    const [messages, setMessages] = useState({
      [SID]: [{ id: 'q', role: 'agent', askUserQuestion: { tool_use_id: 'tool-1' } }],
    })
    const [input, setInput] = useState({})
    const stream = useChatStream({
      activeSession: { id: SID },
      setMessages,
      input, setInput,
      attachments: {}, clearAttachments: () => {},
      scrollToBottom: () => {}, isAtBottomRef: { current: true },
      sendStopIntent, onSendFailed: () => {}, onStopUnavailable: () => {},
    })
    return { messages: messages[SID], ...stream }
  })
}

const pass = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const press = (view) => act(async () => { view.result.current.stopMessage() })
const question = (view) => view.result.current.messages.find(m => m.askUserQuestion).askUserQuestion

beforeEach(() => {
  vi.useFakeTimers()
  apiFetch.mockReset()
  connection.isOnline = true
  vi.stubGlobal('alert', vi.fn())
  setLang('en')
})
afterEach(async () => {
  // what a test left waiting ends here: the count of pending sends is shared by the tests of the file
  await act(async () => { await vi.runAllTimersAsync() })
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('a stop pressed while the backend restarts', () => {
  it.each([2000, 5000])('reaches a backend that is away for %i ms, once', async (awayMs) => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await pass(awayMs)
    expect(state.typed).toEqual([])
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['Escape'])
    expect(globalThis.alert).not.toHaveBeenCalled()
  })

  it('is one stop however often it is pressed meanwhile', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await pass(1000)
    await press(view)
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['Escape'])
  })

  it('is one stop when pressed again before its first try failed to be answered', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await pass(200)
    await press(view)
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['Escape'])
  })

  it('is one stop when pressed again while the first is still on its way, and a new one once that ended', async () => {
    const answers = []
    apiFetch.mockImplementation((path) => (path === `/pty/${SID}/send`
      ? new Promise(resolve => { answers.push(() => resolve(json({ ok: true }))) })
      : Promise.resolve(json({ ok: true }))))
    const view = mountTab()
    await press(view)
    await press(view)
    expect(answers).toHaveLength(1)
    await act(async () => { answers[0]() })
    await pass(0)
    await press(view)
    expect(answers).toHaveLength(2)
    await act(async () => { answers[1]() })
  })

  it('goes after a message that was made before it and is still waiting', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await act(async () => { view.result.current.sendMessage('over there') })
    await pass(1000)
    await press(view)
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['over there', 'Escape'])
  })

  it('does not stop the answer to a message sent after it', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await pass(1000)
    await act(async () => { view.result.current.sendMessage('and now this') })
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['and now this'])
    expect(globalThis.alert).not.toHaveBeenCalled()
  })

  it('is dropped without a word when the answer ended meanwhile', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await act(async () => { events.emit({ type: 'result', sid: SID, stop_reason: 'end_turn' }) })
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual([])
    expect(globalThis.alert).not.toHaveBeenCalled()
  })

  it('is not posted by a page that slept past its time, and says so', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    state.isAway = false
    vi.setSystemTime(Date.now() + 3_600_000)
    await pass(12_000)
    expect(state.typed).toEqual([])
    expect(globalThis.alert.mock.calls).toEqual([[NOT_SENT]])
  })

  it('says one line when the backend does not come back', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await press(view)
    await pass(12_000)
    expect(state.tries).toBe(7)
    expect(globalThis.alert.mock.calls).toEqual([[NOT_SENT]])
  })

  it('is not posted again when the request just failed, and says to look', async () => {
    let tries = 0
    apiFetch.mockImplementation(async (path) => {
      if (path !== `/pty/${SID}/send`) return json({ ok: true })
      tries += 1
      throw new TypeError('Load failed')
    })
    const view = mountTab()
    await press(view)
    await pass(12_000)
    expect(tries).toBe(1)
    expect(globalThis.alert.mock.calls).toEqual([[UNCONFIRMED]])
  })
})

describe('the stop told to the backend (its Escape types, the word of the stop does not)', () => {
  const busy = (view) => act(async () => { view.result.current.setLoading(prev => ({ ...prev, [SID]: true })) })
  function pressedWhileDisconnected() {
    const state = backend()
    state.isAway = true
    connection.isOnline = false
    const view = mountTab({ sendStopIntent: () => state.typed.push('stop told') })
    return { state, view }
  }

  it('is told once, after the Escape got through, when pressed while disconnected', async () => {
    const { state, view } = pressedWhileDisconnected()
    await busy(view)
    await press(view)
    await pass(1000)
    await press(view)
    await pass(1000)
    expect(state.typed).toEqual([])
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['Escape', 'stop told'])
  })

  it('is not told when the Escape never got through, and the stop button comes back', async () => {
    const { state, view } = pressedWhileDisconnected()
    await busy(view)
    await press(view)
    expect(view.result.current.loading[SID]).toBeFalsy()
    await pass(12_000)
    expect(state.typed).toEqual([])
    expect(view.result.current.loading[SID]).toBe(true)
    expect(view.result.current.optimisticRef.current[SID]).toBeNull()
  })

  it('leaves the mark of a message sent after it', async () => {
    const { state, view } = pressedWhileDisconnected()
    await busy(view)
    await press(view)
    await pass(1000)
    await act(async () => { view.result.current.sendMessage('and now this') })
    state.isAway = false
    await pass(2_000)
    expect(state.typed).toEqual(['and now this'])
    expect(view.result.current.optimisticRef.current[SID]?.want).toBe('busy')
  })

  it('goes with the Escape, once and without waiting for it, when pressed while connected', async () => {
    const calls = []
    apiFetch.mockImplementation((path) => {
      if (path !== `/pty/${SID}/send`) return Promise.resolve(json({ ok: true }))
      calls.push('Escape asked')
      return new Promise(resolve => setTimeout(() => resolve(json({ ok: true })), 1000))
    })
    const view = mountTab({ sendStopIntent: () => calls.push('stop told') })
    await press(view)
    expect(calls).toEqual(['Escape asked', 'stop told'])
    await pass(12_000)
    expect(calls).toEqual(['Escape asked', 'stop told'])
  })
})

describe('what a reload of the screen would lose', () => {
  it.each([
    ['a message, and the one waiting behind it', (view) => {
      view.result.current.sendMessage('one')
      view.result.current.sendMessage('two')
    }],
    ['a stop', (view) => { view.result.current.stopMessage() }],
    ['an answer of a number and words', (view) => { view.result.current.sendAnswer(SID, 'tool-1', 'words', true, 2) }],
  ])('is counted until it ended (%s)', async (_, send) => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    expect(hasPendingSends()).toBe(false)
    await act(async () => { send(view) })
    await pass(3000)
    expect(hasPendingSends()).toBe(true)
    state.isAway = false
    await pass(30_000)
    expect(hasPendingSends()).toBe(false)
  })
})

describe('an answer to a question while the backend restarts', () => {
  const answer = async (view) => act(async () => { view.result.current.sendAnswer(SID, 'tool-1', 'yes') })

  it('is typed once the backend is back, and the question is answered', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await answer(view)
    await pass(2000)
    expect(question(view).answered).toBeFalsy()
    state.isAway = false
    await pass(12_000)
    expect(state.typed).toEqual(['yes'])
    expect(question(view).answered).toBe(true)
  })

  it('leaves the question unanswered, with one line, when the backend does not come back', async () => {
    const state = backend()
    state.isAway = true
    const view = mountTab()
    await answer(view)
    await pass(12_000)
    expect(question(view).answered).toBeFalsy()
    expect(globalThis.alert.mock.calls).toEqual([[NOT_SENT]])
  })
})
