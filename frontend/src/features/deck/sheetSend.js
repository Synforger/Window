// The door of the field at the foot of the open sheet of a row: the words the operator wrote go to the tab that holds the row, as the operator's own words
// (`POST /deck/operator/items/{book}/{item}/message`). A failure is thrown as `DeckApiError` (`deck_message_empty`, `deck_row_gone`, `deck_no_conversation`, `deck_peer_no_answer`). Used by `RowSend.jsx`.

import { call, postJson } from './deckApi.js'

// A tab may have to be placed and woken before it takes the words, as the doors of "to the conversation" do.
const SEND_TIMEOUT_MS = 30_000

/**
 * @param {{ book: string, id: number, text: string }} message
 * @returns {Promise<{ ok: boolean, tab: string, kept: boolean, talk?: number, tab_name?: string | null }>} `kept` when the account hold keeps the words for the tab; `talk` is the line
 *   of the talk of the row the words became, `tab_name` the name of the tab they went to
 */
export function postRowMessage({ book, id, text }) {
  return call(`/deck/operator/items/${encodeURIComponent(book)}/${encodeURIComponent(id)}/message`, { ...postJson({ text }), timeoutMs: SEND_TIMEOUT_MS })
}
