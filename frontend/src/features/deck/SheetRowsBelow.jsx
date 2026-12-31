// The rows directly under a row in its open sheet (the tasks of a PJ, say): each a line that opens its own sheet, with who holds it, its due day and its state. Used by `ItemSheet.jsx`.

import { whoText } from './holderLabel.js'
import LevelTag from './LevelTag.jsx'
import { dayText } from './listFormat.js'
import { openRowSheet } from './sheetState.js'

/** @param {{ rows: object[], today: string | null, withAgent: boolean, t: Function }} props `rows` are the rows under the row of the sheet, in the hand's order */
export default function SheetRowsBelow({ rows, today, withAgent, t }) {
  if (rows.length === 0) return null
  return (
    <section className="deck-sheet-below" aria-label={t('deck.sheet_below_title', { count: rows.length })} data-testid="deck-sheet-below">
      <h3>{t('deck.sheet_below_title', { count: rows.length })}</h3>
      <ul>
        {rows.map((row) => (
          <li key={row.id}>
            <LevelTag level={row.level} />
            <button type="button" className="deck-sheet-open" onClick={() => openRowSheet(row.book, row.id)} data-testid="deck-sheet-below-row">{row.title}</button>
            <span className="dim">{[whoText(row.assignee, { t, withAgent, machine: row.machine || null }), row.due && t('deck.list_due', { date: dayText(row.due, today) }), t(`deck.state_${row.state}`)].filter(Boolean).join(' · ')}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
