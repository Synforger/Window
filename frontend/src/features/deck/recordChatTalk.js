// Keeps in the talk of a row what the operator sent from a chat field, when the text still begins with the sentence "Talk ›" wrote there about that row. Called by the send of the chat
// (`features/chat/useChatStream.js`) once the text is delivered (not for a text the backend only holds), without waiting for it. A failure to keep it is only logged: the message itself has arrived.

import { takeHeadedRow } from '../../state/inputPrefill.js'
import { postChatTalk } from './talkApi.js'

/** @param {string} tab the tab the text was sent to @param {string} text the text as it was sent */
export function recordChatTalk(tab, text) {
  const row = takeHeadedRow(tab, text)
  if (!row) return
  postChatTalk({ book: row.book, id: row.id, text, tab }).catch((error) => console.warn('deck: the words sent from the chat were not kept in the talk of the row', error?.code ?? error))
}
