// The doors of the field at the foot of the open sheet of a row: the words the operator wrote are kept for the tab that holds the row and given to it as the operator's own words
// (`POST /deck/operator/items/{book}/{item}/message`), and words that did not get through are sent once more (`.../talks/{talk}/resend`) or deleted (`.../talks/{talk}/discard`). A failure is thrown as `DeckApiError`
// (`deck_message_empty`, `deck_row_gone`, `deck_no_conversation`, `deck_tab_unreachable`, `deck_talk_not_unsent`). Used by `RowSend.jsx` and `TalkUnsent.jsx`.

import { call, postJson } from './deckApi.js'

// The door answers once the words are kept. It still types them before it answers on the other machine while that one runs an older version, and for words the guard keeps out of its
// book, and a tab that sleeps takes about two minutes to wake: the backend gives the other machine 180 seconds (`DELIVERY_TIMEOUT_SEC` of `relay_send.py`), so the screen waits a little longer.
const SEND_TIMEOUT_MS = 200_000

const itemPath = (book, id) => `/deck/operator/items/${encodeURIComponent(book)}/${encodeURIComponent(id)}`

/**
 * @param {{ book: string, id: number, text: string }} message
 * @returns {Promise<{ ok: boolean, tab: string, kept: boolean, talk?: number, tab_name?: string | null }>} `talk` is the line of the talk of the row the words became, which says how far
 *   they got, `tab_name` the name of the tab they go to; `kept` only when the words were typed before the answer and the account hold keeps them for the tab
 */
export function postRowMessage({ book, id, text }) {
  return call(`${itemPath(book, id)}/message`, { ...postJson({ text }), timeoutMs: SEND_TIMEOUT_MS })
}

/**
 * Send once more the words of the talk `talk` of a row.
 * @param {{ book: string, id: number, talk: number }} asked
 */
export function postRowResend({ book, id, talk }) {
  return call(`${itemPath(book, id)}/talks/${encodeURIComponent(talk)}/resend`, { method: 'POST', timeoutMs: SEND_TIMEOUT_MS })
}

/**
 * Delete the words of the talk `talk` of a row that did not get through, without sending them.
 * @param {{ book: string, id: number, talk: number }} asked
 */
export function postRowDiscard({ book, id, talk }) {
  return call(`${itemPath(book, id)}/talks/${encodeURIComponent(talk)}/discard`, { method: 'POST', timeoutMs: SEND_TIMEOUT_MS })
}
