// @vitest-environment jsdom
//
// The stream's way back to a backend that went away: at once, then with growing waits, never longer than 3 s apart.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'

class FakeEventSource {
  static instances = []
  constructor() {
    this.readyState = 0
    this.madeAt = Date.now()
    FakeEventSource.instances.push(this)
  }
  close() { this.readyState = 2 }
  open() { this.readyState = 1; this.onopen?.() }
  fail() { this.readyState = 2; this.onerror?.() }
}
FakeEventSource.OPEN = 1
FakeEventSource.CLOSED = 2

const last = () => FakeEventSource.instances.at(-1)
// Lets each new try fail as it is made, for `ms`. → the times of the tries, from the first loss.
async function stayAway(ms) {
  const lostAt = Date.now()
  const before = FakeEventSource.instances.length
  last().fail()
  let failed = before
  for (let passed = 0; passed < ms; passed += 10) {
    await vi.advanceTimersByTimeAsync(10)
    if (FakeEventSource.instances.length > failed) { failed = FakeEventSource.instances.length; last().fail() }
  }
  return FakeEventSource.instances.slice(before).map(es => es.madeAt - lostAt)
}
const gaps = times => times.map((at, i) => at - (times[i - 1] ?? 0))

let unsubscribe
beforeEach(async () => {
  vi.resetModules()
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.useFakeTimers()
  const { unifiedJsonl } = await import('../../src/transport/unified.ts')
  unsubscribe = unifiedJsonl.subscribe(() => {})
  last().open()
  await vi.advanceTimersByTimeAsync(60_000)
})
afterEach(() => {
  unsubscribe()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('the stream after a loss', () => {
  it('tries at once, then waits longer each time, up to 3 s', async () => {
    const waits = gaps(await stayAway(30_000))
    expect(waits[0]).toBeLessThanOrEqual(10)
    expect(waits[1]).toBeGreaterThan(waits[0])
    expect(waits[1]).toBeLessThan(500)
    expect(Math.max(...waits)).toBeLessThanOrEqual(3_010)
    expect(waits.at(-1)).toBeGreaterThanOrEqual(2_990)
  })

  it('is back within 1 s of a backend that took 3 s to restart', async () => {
    const times = await stayAway(3_000)
    await vi.advanceTimersByTimeAsync(1_000)
    expect(FakeEventSource.instances.length - 1).toBeGreaterThan(times.length)
  })

  it('starts the waits over after a connection that held, and not after one that did not', async () => {
    await stayAway(10_000)
    await vi.advanceTimersByTimeAsync(3_000)
    last().open()
    await vi.advanceTimersByTimeAsync(100)   // accepted and dropped at once
    const before = FakeEventSource.instances.length
    last().fail()
    await vi.advanceTimersByTimeAsync(1_000)
    expect(FakeEventSource.instances.length).toBe(before)

    await vi.advanceTimersByTimeAsync(3_000)
    last().open()
    await vi.advanceTimersByTimeAsync(60_000)
    const count = FakeEventSource.instances.length
    last().fail()
    await vi.advanceTimersByTimeAsync(10)
    expect(FakeEventSource.instances.length).toBe(count + 1)
  })
})
