// One line of the table: a row of the kind the table lists with the cells of the columns it shows, in their order, and under it the list a count of a kind opened. A row
// of another machine, or while the order is not the hand's, has no handle. While rows are picked to run, the box of the row stands in the handle's place. Drawn as a card, the row says the same in the places a card has (`CardCells.jsx`).

import { useState } from 'react'
import RunPickCell from '../run/RunPickCell.jsx'
import { useRunRowClass } from '../run/useRunRowClass.js'
import CardCells from './CardCells.jsx'
import { parentKeyOf } from './dragParent.js'
import { BelowList } from './KindCells.jsx'
import PlacesMark from './PlacesMark.jsx'
import RowCell from './RowCell.jsx'
import { MarkCell, NameCell } from './TableCells.jsx'
import { useTableBook } from './TableContext.js'

function Line({ row, places = 1, columns, draggable, openKind, onToggle }) {
  const { item } = row
  const { cards } = useTableBook()
  const closed = row.state === 'done' || row.state === 'cancelled'
  const runClass = useRunRowClass(row)
  return (
    <div
      className={`deck-table-row deck-table-level-${item.level}${closed ? ' deck-table-closed' : ''}${runClass}`}
      data-testid="deck-table-row"
      data-row-id={item.id}
      data-book={item.book}
      data-parent={draggable ? parentKeyOf(item) : undefined}
      data-level={item.level}
    >
      <RunPickCell row={row}><MarkCell row={row} draggable={draggable} /></RunPickCell>
      {/* a card says the places of the row on the line under its title, with the rest */}
      <NameCell row={row} places={cards ? 1 : places} />
      {cards
        ? <CardCells row={row} columns={columns} places={places} openKind={openKind} onToggle={onToggle} />
        : columns.map((column) => <RowCell key={column} column={column} row={row} open={openKind === column} onToggle={() => onToggle(column)} />)}
    </div>
  )
}

/** @param {{ line: { id: string, row: object, places: number }, columns: string[] }} props `columns` are the columns after the title */
export default function TableRow({ line, columns }) {
  const { canDrag } = useTableBook()
  const [openKind, setOpenKind] = useState(null)
  const toggle = (column) => setOpenKind((was) => (was === column ? null : column))
  return (
    <>
      <Line row={line.row} places={line.places} columns={columns} draggable={canDrag} openKind={openKind} onToggle={toggle} />
      {openKind && <BelowList items={line.row.below[openKind] ?? []} kind={openKind} />}
    </>
  )
}
