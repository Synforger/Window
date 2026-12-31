// The timing of the screen's way back to a backend that went away, as for the seconds of a restart: the waits between
// two tries, and how long a loss lasts before the screen says so. Used by the stream (`transport/unified.ts`), the
// terminal's socket, the reads that wait for the backend (`awayRetry.js`) and the offline mark.

// A restart of the backend in production answers again 2.0 to 3.5 s after it begins to stop: growing by RETRY_GROWTH
// from FIRST_RETRY_MS keeps the gap between two tries under 1 s through that window.
const FIRST_RETRY_MS = 250
const RETRY_GROWTH = 1.25
export const MAX_RETRY_MS = 3_000

/** The wait before the try that follows `failedCount` tries in a row that did not hold: none before the first. */
export function retryDelayMs(failedCount) {
  if (failedCount <= 0) return 0
  return Math.min(MAX_RETRY_MS, Math.round(FIRST_RETRY_MS * RETRY_GROWTH ** (failedCount - 1)))
}

/** A connection that stayed open this long was a real one: the waits start over after it. */
export const STABLE_CONNECTION_MS = MAX_RETRY_MS

// A loss shorter than this is not said (= the offline mark, the terminal's line): above the longest loss of ten restarts
// measured with the waits above on a heavily loaded machine (4.5 s at the middle, 9.3 s at the longest).
export const LOST_SHOWN_AFTER_MS = 10_000
