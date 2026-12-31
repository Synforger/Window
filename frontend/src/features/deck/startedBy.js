// The words for why a row is in the run ("Started by"), made here and nowhere else, so that a card of "Running" and the sheet of a row say the same. The
// backend says which of the ways it was (`started_by` of a row). No screen, no request.

import { timeText } from './recordLines.js'

/**
 * @param {{ kind: string, at: string | null, words: string | null, title: string | null } | null | undefined} startedBy `started_by` of a row
 * @param {Function} t the words
 * @returns {string} empty for a row not in the run (and for a row of a machine that does not say)
 */
export function startedByText(startedBy, t) {
  if (!startedBy) return ''
  const when = startedBy.at ? t('deck.started_at', { time: timeText(startedBy.at) }) : ''
  switch (startedBy.kind) {
    case 'screen': return t('deck.started_screen', { when })
    case 'talk': return t('deck.started_talk', { when, words: startedBy.words ?? '' })
    case 'given': return t('deck.started_given', { when })
    case 'needed': return startedBy.title ? t('deck.started_needed', { title: startedBy.title }) : t('deck.started_needed_other')
    case 'answered': return startedBy.title
      ? t('deck.started_answered', { title: startedBy.title, when, words: startedBy.words ?? '' })
      : t('deck.started_answered_other', { when, words: startedBy.words ?? '' })
    case 'after_done': return startedBy.title ? t('deck.started_after_done', { title: startedBy.title, when }) : t('deck.started_after_done_other', { when })
    case 'after_cancel': return startedBy.title ? t('deck.started_after_cancel', { title: startedBy.title, when }) : t('deck.started_after_cancel_other', { when })
    default: return t('deck.started_unknown')
  }
}
