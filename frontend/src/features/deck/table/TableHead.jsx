// The heading line of the table: a press on a column's heading puts the rows in the order of that column (a second press turns it round) and makes it the first of the order. The place of a column in the order
// stands beside its name with the way it runs: a mark drawn as lines, so that it is as thick on every device (a phone draws the arrow of two heads as a colour picture when it is written as a
// character). The column of a kind that is not an order (the count of what is under a row) is only a name.

import { rankOf } from './tableSort.js'
import { SORT_COLUMNS } from './viewShape.js'

const SUPERSCRIPT = ['⁰', '¹', '²', '³', '⁴', '⁵', '⁶', '⁷', '⁸', '⁹']
const superscriptOf = (rank) => String(rank).split('').map((digit) => SUPERSCRIPT[Number(digit)]).join('')

// The lines of the mark in a box of 10 by 12: up, down, and both for a column the order does not use.
const MARK_LINES = {
  asc: 'M5 11V1M1.5 4.5 5 1l3.5 3.5',
  desc: 'M5 1v10M1.5 7.5 5 11l3.5-3.5',
  none: 'M5 1v10M1.5 4.5 5 1l3.5 3.5M1.5 7.5 5 11l3.5-3.5',
}

/** @param {{ columns: string[], rowKind: string, sort: { column: string, direction: string }[], onPress: (column: string) => void, t: Function, sortable?: string[] }} props
 *  `rowKind` is the kind of row the table lists (the title column is named after it); `sortable` the columns whose heading is pressed to put the rows in order (the table's own by default) */
export default function TableHead({ columns, rowKind, sort, onPress, t, sortable = SORT_COLUMNS }) {
  return (
    <div className="deck-table-head" data-testid="deck-table-head">
      <span />
      {['name', ...columns].map((column) => {
        const label = t(column === 'name' ? `deck.table_column_name_${rowKind}` : `deck.table_column_${column}`)
        if (!sortable.includes(column)) return <span key={column} className="deck-table-heading" data-testid={`deck-table-heading-${column}`}>{label}</span>
        const rank = rankOf(sort, column)
        const part = rank ? sort[rank - 1] : null
        const direction = part ? part.direction : 'none'
        const place = part && sort.length > 1 ? superscriptOf(rank) : ''
        return (
          <button
            key={column}
            type="button"
            className={`deck-table-heading${part ? ' deck-table-heading-sorted' : ''}`}
            aria-sort={part ? (part.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
            onClick={() => onPress(column)}
            data-testid={`deck-table-heading-${column}`}
          >
            {label}{' '}
            <span aria-hidden="true">
              <svg className="deck-table-sort-mark" viewBox="0 0 10 12" data-direction={direction}><path d={MARK_LINES[direction]} /></svg>
              {place}
            </span>
          </button>
        )
      })}
    </div>
  )
}
