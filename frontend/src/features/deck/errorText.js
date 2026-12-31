// A failure of a press of the operator's, in their words. Used by every part of Deck that writes for the operator and says a refusal under what was pressed.

import { machineLabel } from './agentNames.js'
import { DeckApiError } from './deckApi.js'
import { refusedEntries, refusedLine } from './refusedRows.js'

// The words of a failure for the screen. The backend's own sentence names the tab that is gone, and a tab's id is not for the operator's eyes.
const SCREEN_WORDS = { deck_tab_gone: 'deck.error_tab_gone', deck_tab_unreachable: 'deck.sheet_talk_refusal_deck_tab_unreachable', deck_peer_version_old: 'deck.error_peer_version_old' }

/** A failure in the operator's words. `titleOf(item, entry)` (when the screen can give the title of a row) turns a refusal of a decision into one line for each
 *  row it is about, never the commands the backend's own sentence tells a tab. */
export const errorText = (error, t, titleOf = null) => {
  if (!(error instanceof DeckApiError) || error.code === 'network') return t('deck.error_network')
  const refused = titleOf ? refusedEntries(error, t) : []
  if (refused.length) return refused.map((one) => refusedLine(one, titleOf, t)).join('\n')
  // The other machine does not answer: the card says so (with the machine) and that nothing was written; a call that left may have been written there, which a new read shows
  if (error.code === 'deck_peer_no_answer') return t(error.params?.sent ? 'deck.error_peer_no_answer_sent' : 'deck.error_peer_no_answer', { machine: error.params?.machine ? machineLabel(error.params.machine) : '' })
  return SCREEN_WORDS[error.code] ? t(SCREEN_WORDS[error.code], { machine: machineLabel(error.params?.machine) }) : error.message
}
