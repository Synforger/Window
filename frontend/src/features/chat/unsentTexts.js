// The texts a person sent that the backend has not answered yet, kept in localStorage from the press until the answer, so
// that closing the page while the machine is away loses none of them: the next start of the screen posts them again, with
// the same key (`postSend.js`), and the backend types each at most once. Attachments are not kept here (a file does not
// fit); their send lives as long as the page. Used by `useChatStream.js`.
import { lsGet, lsSet } from '../../_common/storage.js'

const LS_KEY = 'cpc_unsent_texts'
/** How long a text is posted again before it goes back into the input: an older one may no longer be meant. */
export const KEEP_TRYING_MS = 24 * 60 * 60 * 1000

/** → `{ send_id, to, text, body, voice, at }[]`, in the order they were sent. */
export function readUnsentTexts() {
  const kept = lsGet(LS_KEY, [])
  return Array.isArray(kept) ? kept.filter(entry => entry?.send_id && entry.to && typeof entry.body === 'string') : []
}

export function keepUnsentText(entry) {
  lsSet(LS_KEY, [...readUnsentTexts().filter(kept => kept.send_id !== entry.send_id), entry])
}

export function dropUnsentText(sendId) {
  const kept = readUnsentTexts()
  const left = kept.filter(entry => entry.send_id !== sendId)
  if (left.length !== kept.length) lsSet(LS_KEY, left)
}
