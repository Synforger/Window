// Reads `GET /machine-load` for the machine's load band. The load watch writes its file once a minute, so the minute of
// `useFrontPoll` is as fast as there is something new; the backend itself answers `unknown` when the watch's file is
// stale.

import { FRONT_POLL_INTERVAL_MS, useFrontPoll } from '../../_common/useFrontPoll.js'

export const READ_INTERVAL_MS = FRONT_POLL_INTERVAL_MS

/** The last answer of `GET /machine-load`, or null before the first answer. */
export function useMachineLoad() {
  return useFrontPoll('/machine-load')
}
