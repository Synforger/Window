// The doors of the talk of a row: what the operator asked about the row and the answers of the tabs (`GET /deck/operator/items/{book}/{item}/talks`), and the words sent from a
// chat field, which are only kept there and sent nowhere (`POST` on the same path). A failure is thrown as `DeckApiError`. Used by `useRowTalks.js` and `recordChatTalk.js`.

import { call, postJson } from './deckApi.js'

/**
 * One line of the talk of a row: what the operator asked and the answer to it.
 * @typedef {object} RowTalk
 * @property {number} id
 * @property {string} words
 * @property {string} sent_at
 * @property {'sheet' | 'chat'} via
 * @property {string} tab
 * @property {string | null} tab_name
 * @property {'sending' | 'waiting' | 'answered' | 'elsewhere' | 'failed' | 'unsure'} state `sending`: on the way into the tab; `elsewhere`: the answer is not copied here, it is in the
 *   conversation of the tab; `failed`: not delivered; `unsure`: it is not known whether it arrived
 * @property {string} [reason] of `failed` and `unsure`, why (the code of the refusal); `kept` of a waiting line kept for a tab that cannot take it yet
 * @property {string | null} reply
 * @property {string | null} replied_at
 * @property {boolean} [unseen] an answer to words sent from the row that the operator has not seen
 */

const talksPath = (book, id) => `/deck/operator/items/${encodeURIComponent(book)}/${encodeURIComponent(id)}/talks`

/**
 * The talk of a row, oldest first.
 * @param {{ book: string, id: number }} row
 * @param {AbortSignal} [signal]
 * @returns {Promise<{ talks: RowTalk[] }>}
 */
export function fetchRowTalks({ book, id }, signal) {
  return call(talksPath(book, id), { signal, cache: 'no-store' })
}

/**
 * Say that the operator saw these answers of a row, so that the mark of a reply leaves on every device.
 * @param {{ book: string, id: number, talks: number[] }} seen
 * @returns {Promise<{ ok: boolean }>}
 */
export function postTalksSeen({ book, id, talks }) {
  return call(`${talksPath(book, id)}/seen`, postJson({ talks }))
}

/**
 * Keep words the operator sent about a row from the field of the conversation of `tab`.
 * @param {{ book: string, id: number, text: string, tab: string }} asked
 * @returns {Promise<{ talk: number }>}
 */
export function postChatTalk({ book, id, text, tab }) {
  return call(talksPath(book, id), postJson({ text, tab }))
}
