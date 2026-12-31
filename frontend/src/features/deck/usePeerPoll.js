// Asks again every `PEER_POLL_MS` while the screen is open and another machine is named: a write on that machine does not wake this
// machine's screen (nothing tells it), so its rows are read again on a clock. Put in the hook of each screen that shows them, which
// stands only while the screen is open. The hooks that stand at once with the same `read` share one clock.

import { useEffect } from 'react'

/** How often the other machines' rows are read again while a screen that shows them is open. */
export const PEER_POLL_MS = 30_000

const clocks = new Map()   // by `read`: `{ holders, timer }`

/** @param {boolean} active whether another machine is named by the last read; @param {() => void} read reads everything again */
export function usePeerPoll(active, read) {
  useEffect(() => {
    if (!active) return undefined
    const clock = clocks.get(read) ?? { holders: 0, timer: setInterval(read, PEER_POLL_MS) }
    clocks.set(read, clock)
    clock.holders += 1
    return () => {
      clock.holders -= 1
      if (clock.holders > 0) return
      clearInterval(clock.timer)
      clocks.delete(read)
    }
  }, [active, read])
}
