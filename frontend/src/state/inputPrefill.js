// The sentence Deck writes in the input field of a conversation the operator is sent to ("to the conversation" of a proposal, of a change, of an answered
// row), so that the talk starts with what it is about. It is only written: the operator sends it, and a field that already holds what the operator was
// typing keeps it. One sentence for each tab, kept until the field of that tab takes it (`takePrefill`, in `features/chat/ChatInput.jsx`). A sentence about a row keeps
// which row it is, also after the field took it, so that a message sent with the sentence still at its head can be kept in the talk of that row (`takeHeadedRow`).

import { createStore } from './_store.js'

const store = createStore({}, { name: 'inputPrefill' })

// The sentences about a row that a field has taken, by tab: `[{ text, row }]`. Nothing draws them, so they are not in the store.
const heads = new Map()
// The row of the sentence still waiting in the store, by tab.
const rows = new Map()

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

/**
 * Keep `text` for the input field of the tab `sid` (an empty text keeps nothing). `row` is the row the sentence is about, for one a sent message is to be kept for.
 * @param {string} sid
 * @param {string} text
 * @param {{ book: string, id: number } | null} [row]
 */
export function setPrefill(sid, text, row = null) {
  if (!sid || !text) return
  if (row) rows.set(sid, row)
  else rows.delete(sid)
  store.setState((prev) => ({ ...prev, [sid]: text }))
}

/** The sentence kept for the tab `sid` ('' for none), which is no longer kept after this. */
export function takePrefill(sid) {
  const text = sid ? getSnapshot()[sid] || '' : ''
  const row = rows.get(sid)
  if (text && row) {
    rows.delete(sid)
    heads.set(sid, [...(heads.get(sid) ?? []).filter((head) => head.text !== text), { text, row }])
  }
  if (text) store.setState((prev) => { const next = { ...prev }; delete next[sid]; return next })
  return text
}

/**
 * The row whose sentence still stands at the head of `sent`, a message sent to the tab `sid` (null for none). The sentence is forgotten with it, so one "Talk ›" keeps one message.
 * @returns {{ book: string, id: number } | null}
 */
export function takeHeadedRow(sid, sent) {
  const kept = heads.get(sid) ?? []
  const text = (sent ?? '').trimStart()
  // the send trims the text, so a sentence sent with nothing after it has lost its last space
  const found = kept.findLast((head) => text.startsWith(head.text.trim()))
  if (!found) return null
  heads.set(sid, kept.filter((head) => head !== found))
  return found.row
}
