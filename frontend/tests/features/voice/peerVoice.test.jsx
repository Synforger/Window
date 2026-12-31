// @vitest-environment jsdom
//
// A tab of another machine whose replies this machine can voice: the speaker button reads them aloud, and no
// conversation and no call is opened for it (the microphone fills the draft only).
import React from 'react'
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, act } from '@testing-library/react'

vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: vi.fn() }))
vi.mock('../../../src/features/voice/audio.js', () => ({ unlockAudio: vi.fn(), playSound: vi.fn() }))
vi.mock('../../../src/features/voice/conversation.js', () => ({ openConversation: vi.fn() }))

const { apiFetch } = await import('../../../src/transport/http.ts')
const { openConversation } = await import('../../../src/features/voice/conversation.js')
const { default: VoiceButtons } = await import('../../../src/features/voice/VoiceButtons.jsx')
const voiceTalk = await import('../../../src/features/voice/voice.js')
const voiceInput = await import('../../../src/features/voice/voiceInput.js')
const voiceStore = await import('../../../src/state/voice.js')
const inputStore = await import('../../../src/state/voiceInput.js')
const { setSessions, setActiveId } = await import('../../../src/state/sessions.js')
const { setMicMode } = await import('../../../src/state/micMode.js')
const { tRaw } = await import('../../../src/i18n/t.js')

const CONVERSATION = { pause_ms: 700, wait_ms: 3000, unfinished_endings: ['、'], interrupt: true }
const SPEAKS = { enabled: true, speaks: true, marks: [], listen: true, turn: false, conversation: CONVERSATION }
const ok = (body = {}) => ({ ok: true, status: 200, json: async () => body })
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)))

let plugin
beforeEach(() => {
  localStorage.clear()
  setMicMode('conversation')
  voiceStore._resetForTest()
  voiceTalk._resetForTest()
  voiceInput._resetForTest()
  setSessions([{ id: 'far', title: 'far', peer: 'home', agent_id: 'agent_a' }])
  setActiveId('far')
  apiFetch.mockReset()
  apiFetch.mockImplementation(async (path, opts) => (path.endsWith('/voice') && !opts?.method ? ok(SPEAKS) : ok()))
  openConversation.mockReset()
  openConversation.mockResolvedValue({ close: vi.fn(async () => {}), finish: vi.fn(async () => {}) })
  globalThis.AudioContext = class { close() { return Promise.resolve() } }
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => {} }] }) } })
  plugin = undefined
})
afterEach(() => { cleanup(); delete window.Capacitor; vi.unstubAllGlobals() })

const inTheApp = () => {
  plugin = { start: vi.fn(async () => {}), stop: vi.fn(async () => {}), addListener: vi.fn() }
  window.Capacitor = { isNativePlatform: () => true, Plugins: { BackgroundVoice: plugin } }
}

async function screen() {
  const view = render(<VoiceButtons sid="far" />)
  await settle()
  return {
    mic: () => view.queryByTestId('chat-mic-button'),
    speaker: () => view.queryByTestId('chat-voice-button'),
    line: () => view.queryByTestId('voice-error')?.textContent || '',
    async press(testId) { fireEvent.click(view.getByTestId(testId)); await settle() },
  }
}

const asked = (part) => apiFetch.mock.calls.filter(([path]) => path.includes(part))
const on = () => !!voiceStore.getSnapshot().on.far

describe.each([['in a browser', false], ['in the iPhone app', true]])('a tab of another machine, %s', (_name, app) => {
  beforeEach(() => { if (app) inTheApp() })

  it('is read aloud by the speaker button, with no conversation and no call', async () => {
    const s = await screen()
    await s.press('chat-voice-button')
    expect(on()).toBe(true)
    expect(voiceTalk.voiceSpeakerSids()).toBe('far')   // what the backend marks `[aloud]` by
    await s.press('chat-voice-button')
    expect(on()).toBe(false)
    expect(openConversation).not.toHaveBeenCalled()
    expect([...asked('/voice/conversation'), ...asked('/voice/call')]).toEqual([])
    if (app) expect(plugin.start).not.toHaveBeenCalled()
  })

  it('opens nothing by a call of Siri or by the doors of a conversation', async () => {
    await act(() => voiceTalk.startCall('far'))
    act(() => voiceTalk.toggleMic('far'))
    await settle()
    expect(on()).toBe(false)
    expect([...asked('/voice/conversation'), ...asked('/voice/call')]).toEqual([])
    if (app) expect(plugin.start).not.toHaveBeenCalled()
  })
})

describe('a tab of another machine that this machine cannot read aloud', () => {
  it.each([
    ['an agent that only listens', { ...SPEAKS, speaks: false }],
    ['an agent with no voice', { enabled: false, speaks: false, marks: [], listen: false }],
  ])('shows the speaker button for %s, which says why on a press', async (_name, info) => {
    apiFetch.mockImplementation(async (path, opts) => (path.endsWith('/voice') && !opts?.method ? ok(info) : ok()))
    const s = await screen()
    expect(s.line()).toBe('')
    await s.press('chat-voice-button')
    expect(on()).toBe(false)
    expect(s.line()).toBe(tRaw('voice.peer_no_speech', { agent: 'agent_a' }))
  })
})

describe('the microphone of a tab of another machine that is read aloud', () => {
  it('fills the draft only, whichever way was picked', async () => {
    const s = await screen()
    await s.press('chat-mic-button')
    expect(inputStore.getSnapshot().sid).toBe('far')
    expect(on()).toBe(false)
    expect(asked('/voice/conversation')).toEqual([])
  })
})
