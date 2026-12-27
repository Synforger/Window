// @vitest-environment jsdom
//
// Typing into the field of a sleeping tab asks the backend to wake it; text that the screen puts in the field does not.
import React, { useState } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, fireEvent, act } from '@testing-library/react'

vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: vi.fn() }))
vi.mock('../../../src/features/voice/VoiceButtons.jsx', () => ({ default: () => null }))

import ChatInput from '../../../src/features/chat/ChatInput.jsx'
import { apiFetch } from '../../../src/transport/http.ts'
import { setPrefill } from '../../../src/state/inputPrefill.js'
import { setActiveId, setSessions } from '../../../src/state/sessions.js'
import { appendSpoken, getSnapshot as spokenOf, takeSpoken } from '../../../src/state/spokenText.js'

const ATTACHMENTS = []

function Harness({ failed = null }) {
  const [input, setInput] = useState({})
  return (
    <ChatInput
      activeSid="a" activeSession={{ id: 'a' }} input={input} setInput={setInput} inputDisabled={false}
      showStopButton={false} onStop={() => {}} onSend={() => {}} currentAttachments={ATTACHMENTS}
      sendFailedText={failed} onSendFailedConsumed={() => {}} stopUnavailable={false}
      onStopRecovered={() => {}}
    />
  )
}

const wait = () => act(() => new Promise((resolve) => setTimeout(resolve, 0)))
const asked = () => apiFetch.mock.calls.filter(([path]) => path === '/sessions/a/wake')
const type = (view, value) => fireEvent.change(view.getByTestId('chat-input'), { target: { value } })

beforeEach(() => {
  localStorage.clear()
  apiFetch.mockReset()
  apiFetch.mockResolvedValue({ ok: true, status: 200 })
  for (const sid of Object.keys(spokenOf())) takeSpoken(sid)
  setSessions([{ id: 'a', asleep: true }])
  setActiveId('a')
})
afterEach(() => { cleanup(); setSessions([]) })

describe('typing into the field of a sleeping tab', () => {
  it('asks once to wake it, at the first key', async () => {
    const view = render(<Harness />)
    expect(asked()).toHaveLength(0)
    type(view, 'h')
    type(view, 'he')
    await wait()
    type(view, 'hel')
    expect(asked()).toHaveLength(1)
    expect(view.getByTestId('chat-input').value).toBe('hel')
  })

  it('asks nothing for a sentence that Deck writes in the field', async () => {
    const view = render(<Harness />)
    act(() => setPrefill('a', 'About question 1: '))
    await wait()
    expect(view.getByTestId('chat-input').value).toBe('About question 1: ')
    expect(asked()).toHaveLength(0)
  })

  it('asks nothing for words of the listening', async () => {
    const view = render(<Harness />)
    act(() => appendSpoken('a', 'said aloud'))
    await wait()
    expect(view.getByTestId('chat-input').value).toBe('said aloud')
    expect(asked()).toHaveLength(0)
  })

  it('asks nothing for a failed send put back in the field', async () => {
    const view = render(<Harness failed="not delivered" />)
    await wait()
    expect(view.getByTestId('chat-input').value).toBe('not delivered')
    expect(asked()).toHaveLength(0)
  })
})
