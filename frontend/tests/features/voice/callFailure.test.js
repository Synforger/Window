// @vitest-environment jsdom
//
// What the screen says when the call of the iPhone app cannot start or is cut off: one line in the screen's language,
// gone after a moment. The app hands over its error as Swift writes it out, in English.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'

vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: vi.fn() }))
vi.mock('../../../src/features/voice/audio.js', () => ({ unlockAudio: vi.fn(), playSound: vi.fn() }))

const { apiFetch } = await import('../../../src/transport/http.ts')
const { toggleVoice, _resetForTest: resetVoice } = await import('../../../src/features/voice/voice.js')
const { NOTICE_MS } = await import('../../../src/features/voice/noticeTime.js')
const { getSnapshot, setVoiceAvailable, setVoiceListen, _resetForTest } = await import('../../../src/state/voice.js')
const { tRaw } = await import('../../../src/i18n/t.js')

const startError = (answer) => 'StartBotError(message: "Failed to start the bot using the specified endpoint.", underlyingError: '
  + 'Optional(PipecatClientIOS.HttpError(message: "Failed while trying to receive answer.", underlyingError: '
  + `Optional(PipecatClientIOS.HttpError(message: "Failed while authenticating: ${answer}", underlyingError: nil)))))`
const PARTS_MISSING = startError('{\\"detail\\":{\\"code\\":\\"voice_call_unavailable\\",\\"message\\":\\"no parts\\"}}')

let plugin
let tell   // the app says a state of the call
beforeEach(() => {
  _resetForTest()
  resetVoice()
  apiFetch.mockReset()
  apiFetch.mockResolvedValue({ ok: true, status: 200, json: async () => ({}) })
  plugin = {
    status: vi.fn(async () => ({})),
    start: vi.fn(async () => {}),
    stop: vi.fn(async () => {}),
    addListener: vi.fn((name, run) => { if (name === 'state') tell = run }),
  }
  window.Capacitor = { isNativePlatform: () => true, Plugins: { BackgroundVoice: plugin } }
  setVoiceAvailable('ses_a', true)
  setVoiceListen('ses_a', true)
  vi.useFakeTimers()
})
afterEach(() => {
  resetVoice()
  vi.useRealTimers()
  delete window.Capacitor
})

async function call() {
  plugin.start.mockClear()
  toggleVoice('ses_a')
  for (let i = 0; i < 20; i += 1) await Promise.resolve()   // the app is asked for its call before one is started
  expect(plugin.start).toHaveBeenCalled()
}
const line = () => getSnapshot().error.ses_a

describe('a call that cannot go on', () => {
  it.each([
    ['the backend has no parts for a call', PARTS_MISSING, 'voice.call_parts_missing'],
    ['the backend could not be reached', startError('Unknown error'), 'voice.call_not_started'],
    ['the microphone is denied', 'microphone denied', 'voice.mic_denied_app'],
    ['the app says nothing', undefined, 'voice.call_not_started'],
  ])('says why in the words of the screen: %s', async (_, message, key) => {
    await call()
    tell({ state: 'error', message })
    expect(line()).toBe(tRaw(key))
    expect(getSnapshot().on).toEqual({})
  })

  it('says it was cut off once it had connected', async () => {
    await call()
    tell({ state: 'connected' })
    tell({ state: 'error', message: 'the peer went away', fatal: true })
    expect(line()).toBe(tRaw('voice.call_lost'))
  })

  it('says it too when the app refuses the start itself', async () => {
    plugin.start.mockRejectedValue(new Error('could not start the audio'))
    await call()
    expect(line()).toBe(tRaw('voice.call_not_started'))
  })

  it('takes the line away after a moment', async () => {
    await call()
    tell({ state: 'error', message: PARTS_MISSING })
    await vi.advanceTimersByTimeAsync(NOTICE_MS - 1)
    expect(line()).toBeDefined()
    await vi.advanceTimersByTimeAsync(1)
    expect(line()).toBeUndefined()
  })

  it('counts the moment again for a failure that comes later', async () => {
    await call()
    tell({ state: 'error', message: PARTS_MISSING })
    await vi.advanceTimersByTimeAsync(NOTICE_MS - 1000)
    await call()
    expect(line()).toBeUndefined()
    tell({ state: 'error', message: PARTS_MISSING })
    await vi.advanceTimersByTimeAsync(NOTICE_MS - 1000)
    expect(line()).toBe(tRaw('voice.call_parts_missing'))
  })
})
