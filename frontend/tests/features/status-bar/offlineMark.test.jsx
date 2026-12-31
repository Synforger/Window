// @vitest-environment jsdom
//
// The offline mark of the status bar: nothing for the seconds of a restart, and there while the backend stays away.
// Over the real stream and the real status hook, as the app puts them together.
import { it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, act } from '@testing-library/react'
import StatusBar from '../../../src/features/status-bar/StatusBar.jsx'

class FakeEventSource {
  static instances = []
  static isServed = true
  constructor() {
    this.readyState = 0
    FakeEventSource.instances.push(this)
    setTimeout(() => (FakeEventSource.isServed ? this.open() : this.fail()), 5)
  }
  close() { this.readyState = 2 }
  open() {
    if (this.readyState !== 0) return
    this.readyState = 1
    this.onopen?.()
    this.onmessage?.({ data: JSON.stringify({ ch: 'status', data: { ses_a: { model: 'claude-opus-4-8', ctx_pct: 3 } } }) })
  }
  fail() { if (this.readyState === 2) return; this.readyState = 2; this.onerror?.() }
}
FakeEventSource.OPEN = 1
FakeEventSource.CLOSED = 2

const pass = ms => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const lose = () => act(async () => { FakeEventSource.isServed = false; FakeEventSource.instances.at(-1).fail() })

beforeEach(() => {
  FakeEventSource.instances = []
  FakeEventSource.isServed = true
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.useFakeTimers()
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('says nothing while the backend restarts', async () => {
  const { container } = render(<StatusBar activeSession={{ id: 'ses_a' }} />)
  await pass(10_000)
  await lose()
  for (let passed = 0; passed < 3_500; passed += 100) {
    await pass(100)
    expect(container.querySelector('.offline-chip')).toBeNull()
  }
  FakeEventSource.isServed = true
  await pass(10_000)
  expect(container.querySelector('.offline-chip')).toBeNull()
})

it('says offline while the backend stays away, and takes it back once it answers', async () => {
  const { container } = render(<StatusBar activeSession={{ id: 'ses_a' }} />)
  await pass(10_000)
  await lose()
  await pass(30_000)
  expect(container.querySelector('.offline-chip')).not.toBeNull()
  FakeEventSource.isServed = true
  await pass(10_000)
  expect(container.querySelector('.offline-chip')).toBeNull()
})
