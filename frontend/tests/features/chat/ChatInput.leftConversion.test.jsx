// @vitest-environment jsdom
//
// A conversion that the field left behind (no `compositionend`, as WebKit sends none) is forgotten once the field gets
// the focus anew, so a later send does not take the focus off the field for it. The focus that a send gives back is not
// a new one.
import React, { useState } from 'react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, cleanup, fireEvent, act } from '@testing-library/react'
import ChatInput from '../../../src/features/chat/ChatInput.jsx'
import { sendSwLog } from '../../../src/features/app-effects/swLog.js'

vi.mock('../../../src/features/voice/VoiceButtons.jsx', () => ({ default: () => null }))
vi.mock('../../../src/features/app-effects/swLog.js', () => ({ sendSwLog: vi.fn() }))

const ATTACHMENTS = []

function Harness() {
  const [input, setInput] = useState({})
  return (
    <ChatInput
      activeSid="a" activeSession={{ id: 'a' }} input={input} setInput={setInput} inputDisabled={false}
      showStopButton={false} onStop={() => {}} onSend={() => {}} currentAttachments={ATTACHMENTS}
      sendFailedText={null} onSendFailedConsumed={() => {}} stopUnavailable={false} onStopRecovered={() => {}}
    />
  )
}

afterEach(cleanup)

describe('ChatInput and a conversion left behind', () => {
  it('takes the focus off on a send only for a conversion that can still be open', () => {
    const view = render(<Harness />)
    const field = view.getByTestId('chat-input')
    const blurred = vi.fn()
    field.addEventListener('blur', blurred)
    const type = () => fireEvent.change(field, { target: { value: 'きょう' } })
    const send = () => {
      blurred.mockClear()
      sendSwLog.mockClear()
      fireEvent.click(view.getByTestId('chat-send-button'))
      return { blurs: blurred.mock.calls.length, lines: sendSwLog.mock.calls.length }
    }
    const leaveAndComeBack = () => {
      act(() => field.blur())
      act(() => field.focus())
    }
    act(() => field.focus())

    // Left behind, then a new focus with nothing of it: there is nothing to end.
    fireEvent.compositionStart(field)
    type()
    leaveAndComeBack()
    expect(send()).toEqual({ blurs: 0, lines: 0 })

    // It goes on after the new focus: the send ends it.
    fireEvent.compositionStart(field)
    type()
    leaveAndComeBack()
    fireEvent.compositionUpdate(field, { data: 'きょうは' })
    expect(send()).toEqual({ blurs: 1, lines: 1 })

    // The focus that send gave back left the field as it is; the next send has nothing to end.
    expect(document.activeElement).toBe(field)
    type()
    expect(send()).toEqual({ blurs: 0, lines: 0 })
  })
})
