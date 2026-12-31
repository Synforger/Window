// The mark of a row with a reply of its tab that the operator has not seen ("a reply came"), wherever the row is drawn (the table, the kanban, a card of "Running", a row of "your turn").
// A press opens the sheet of the row, where the talk is; the sheet tells the backend that the reply was seen and the mark leaves. A row of another machine's Deck has none: its sheet is not read here.

import { useT } from '../../i18n/t.js'
import { openRowSheet } from './sheetState.js'
import './ReplyMark.css'

/** @param {{ row: { book: string, id: number, machine?: string | null } }} props `row` says which row to open; draw it only for a row with an unseen reply */
export default function ReplyMark({ row }) {
  const t = useT()
  if (row.machine) return null
  const open = (event) => {
    // the row or the card under the mark has presses of its own
    event.stopPropagation()
    openRowSheet(row.book, row.id)
  }
  return <button type="button" className="deck-reply-mark" onClick={open} data-testid="deck-reply-mark">{t('deck.reply_came')}</button>
}
