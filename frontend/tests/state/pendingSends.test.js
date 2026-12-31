// The count of the sends of this screen that have no answer yet: one send is counted until it is ended, once.
import { describe, it, expect, vi } from 'vitest'
import { hasPendingSends, holdPendingSend, subscribePendingSends } from '../../src/state/pendingSends.js'

describe('pending sends', () => {
  it('holds until every send ended, ending one twice taking off only one, and tells of each change', () => {
    const told = vi.fn()
    const stop = subscribePendingSends(told)
    const endFirst = holdPendingSend()
    const endSecond = holdPendingSend()
    endFirst()
    endFirst()
    expect(hasPendingSends()).toBe(true)
    endSecond()
    expect(hasPendingSends()).toBe(false)
    expect(told).toHaveBeenCalledTimes(4)
    stop()
  })
})
