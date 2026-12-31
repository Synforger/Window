// @vitest-environment jsdom
//
// The terminal over a loss of its socket: a restart of the backend writes nothing on the screen, a loss that lasts
// does, and what was typed meanwhile stays in the field.
import { it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, act, fireEvent } from '@testing-library/react'

const written = []
const terminal = {
  rows: 24,
  write: data => written.push(typeof data === 'string' ? data : 'bytes'),
  reset: () => {},
  onResize: () => ({ dispose: () => {} }),
  onData: () => ({ dispose: () => {} }),
}
const hook = { terminal, getDimensions: () => null, scrollToBottom: () => {} }
vi.mock('../../../src/features/terminal/useTerminal.js', () => ({ useTerminal: () => hook }))

import Terminal from '../../../src/features/terminal/Terminal.jsx'

class FakeSocket extends EventTarget {
  static instances = []
  static isServed = true
  static OPEN = 1
  constructor() {
    super()
    this.readyState = 0
    this.sent = []
    FakeSocket.instances.push(this)
    setTimeout(() => (FakeSocket.isServed ? this.open() : this.close()), 5)
  }
  send(data) { this.sent.push(data) }
  open() {
    this.readyState = 1
    this.dispatchEvent(new Event('open'))
    this.dispatchEvent(new MessageEvent('message', { data: new ArrayBuffer(1) }))
  }
  close() {
    if (this.readyState === 3) return
    this.readyState = 3
    this.dispatchEvent(Object.assign(new Event('close'), { code: 1006 }))
  }
}

const pass = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const lose = () => act(async () => { FakeSocket.isServed = false; FakeSocket.instances.at(-1).close() })
const notices = () => written.filter(line => line.includes('disconnected'))

beforeEach(() => {
  written.length = 0
  FakeSocket.instances = []
  FakeSocket.isServed = true
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.useFakeTimers()
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('writes nothing over a restart of the backend, and is back within 1 s of it', async () => {
  render(<Terminal sessionId="ses_a" wsBase="ws://test" />)
  await pass(10_000)
  await lose()
  await pass(3_000)
  FakeSocket.isServed = true
  await pass(1_000)
  expect(FakeSocket.instances.at(-1).readyState).toBe(FakeSocket.OPEN)
  await pass(20_000)
  expect(notices()).toEqual([])
})

it('writes one line that it is disconnected, however many tries a loss takes', async () => {
  render(<Terminal sessionId="ses_a" wsBase="ws://test" />)
  await pass(10_000)
  await lose()
  await pass(10_000)
  expect(notices()).toHaveLength(1)
  await pass(30_000)
  expect(notices()).toHaveLength(1)
})

it('writes a line again for the next loss', async () => {
  render(<Terminal sessionId="ses_a" wsBase="ws://test" />)
  await pass(10_000)
  await lose()
  await pass(10_000)
  FakeSocket.isServed = true
  await pass(10_000)
  await lose()
  await pass(10_000)
  expect(notices()).toHaveLength(2)
})

it('keeps what was typed while there is no socket', async () => {
  const { getByTestId } = render(<Terminal sessionId="ses_a" wsBase="ws://test" />)
  await pass(100)
  await lose()
  const field = getByTestId('terminal-input')
  fireEvent.change(field, { target: { value: 'ls' } })
  fireEvent.keyDown(field, { key: 'Enter' })
  expect(field.value).toBe('ls')
  FakeSocket.isServed = true
  await pass(5_000)
  fireEvent.keyDown(field, { key: 'Enter' })
  expect(field.value).toBe('')
})
