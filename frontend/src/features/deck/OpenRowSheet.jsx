// The one way in the drawer of a row of "your turn" to the sheet of that row, over this screen: the answers of the tab to what was sent and the record of the row are read there.
// Only a row of this machine has it (the sheet reads the row from this machine's board). Used by `YourTurnRow.jsx`, `DoRow.jsx` and `NewsRow.jsx` (a reply).

import { openRowSheet } from './sheetState.js'

/** @param {{ row: { book: string, id: number }, t: Function }} props */
export default function OpenRowSheet({ row, t }) {
  return <button type="button" className="deck-turn-link" onClick={() => openRowSheet(row.book, row.id)} data-testid="deck-row-open-sheet">{t('deck.turn_open_row')}</button>
}
