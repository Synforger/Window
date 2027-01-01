// Whether a row asks the question Deck puts on a milestone (close it, or is there more work?), which is answered by one of its candidates and carries no recommendation.
// A pure function. Used by `RowActions.jsx` (the buttons that answer it) and `SheetTalk.jsx` (which says nothing of the line to the tab, since the row has none).

/**
 * @param {{ level: string, candidates?: string[] | null }} item the row as the backend sends it
 * @param {string | null} kind what the row asks of the operator (`turn_kind`)
 * @returns {string[]} the words to answer with, the one that closes the milestone first; empty for any other row
 */
export function milestoneCandidates(item, kind) {
  if (kind !== 'question' || item.level !== 'milestone') return []
  return Array.isArray(item.candidates) ? item.candidates : []
}
