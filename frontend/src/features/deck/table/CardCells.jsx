// What a row of the table says as a card, after its title: at the right how it stands and its day (`CardSide.jsx`), and on the line under the title the row it is a part of (when no heading above has said it), the mark
// of a row in several places, its kind, how far it has come, who holds it, whom it waits for and then the other columns the face shows, their values without their names. The cells are the table's own (`RowCell.jsx`). Used by `TableRow.jsx` and `HeadingRow.jsx`.

import { describeRow } from '../boardRow.js'
import { isClosed } from '../boardData.js'
import { doneDayOf } from '../doneDay.js'
import { isEstimateDue } from '../dueKind.js'
import { whoText } from '../holderLabel.js'
import { dayText } from '../listFormat.js'
import { milestoneLeftText } from '../milestoneData.js'
import CardSide from './CardSide.jsx'
import CardPlaces from './CardPlaces.jsx'
import { cardColumns, countedKinds, lateDays, partsNamed } from './cardLines.js'
import PlacesMark from './PlacesMark.jsx'
import RowCell from './RowCell.jsx'
import { useLine, useTableBook } from './TableContext.js'
import { isAbove } from './rowRelations.js'

const SIDE_COLUMNS = new Set(['state', 'due'])
/** The mark that says what the word of a late row says already. */
const DAY_PASSED = 'due_passed'
const PLACE_KINDS = new Set(['theme', 'milestone', 'project'])
const KIND_COLUMNS = new Set([...PLACE_KINDS, 'task'])
const KIND_OF_LEVEL = { goal: 'theme', milestone: 'milestone', project: 'project', task: 'task' }

/** The word and the day of the column at the right; each is left out with its column. */
function useStanding(row, columns) {
  const { t, today } = useTableBook()
  const { item, state } = row
  const info = describeRow(item)
  const closed = isClosed(item)
  const late = closed ? 0 : lateDays(info.dueMark, info.due, today)
  const word = late ? t('deck.card_late', { count: late }) : item.state === 'done' ? t('deck.card_done') : t(state === 'done_ready' ? 'deck.state_done_ready' : `deck.state_${state}`)
  const tone = late ? 'late' : state === 'waiting' ? 'wait' : closed ? 'done' : 'open'
  const day = item.state === 'done' ? dayText(doneDayOf(item), today) : !closed && info.due ? dayText(info.due, today) : ''
  const left = row.kind === 'milestone' ? milestoneLeftText(item, t, today) : ''
  return {
    saysLate: late > 0 && columns.includes('state'),
    // a theme has no state: what it says in its place stands on the line under its title
    state: columns.includes('state') && row.kind !== 'theme' ? <span className={`deck-card-standing deck-card-${tone}`} data-testid="deck-table-state" data-state={state}>{word}</span> : undefined,
    due: columns.includes('due') ? (
      <>
        {day && (
          <span className={`deck-table-due${info.dueMark && !closed ? ` deck-row-due-${info.dueMark}` : ''}${isEstimateDue(item) && !closed ? ' deck-table-due-estimate' : ''}`} data-testid="deck-table-due">{day}</span>
        )}
        {left && <small className="deck-table-left" data-testid="deck-table-left">{left}</small>}
      </>
    ) : undefined,
  }
}

/**
 * @param {{ row: object, columns: string[], places?: number, openKind: string | null, onToggle: (column: string) => void, heading?: boolean }} props `columns` are the columns the table shows after the title, `places`
 *   how many places the row has; `heading` is true for the row a heading stands for, which says neither its kind nor its parent (its tag does, and it stands where its parent is)
 */
export default function CardCells({ row, columns, places = 1, openKind, onToggle, heading = false }) {
  const { t, keyOf, withAgent } = useTableBook()
  const said = useLine()?.said
  const side = useStanding(row, columns)
  const { item } = row
  const unsaid = side.saysLate ? { ...row, item: { ...item, marks: item.marks.filter((mark) => mark !== DAY_PASSED) } } : row
  const parentKind = row.parent ? KIND_OF_LEVEL[row.parent.level] : null
  const parts = heading ? [] : partsNamed(row.parent, row.places[parentKind] ?? [], { named: said, listed: columns.includes(parentKind), keyOf })
  const told = new Set([...(said ?? []), ...parts.map(keyOf)])
  // a column of the places says nothing when the headings and the parent have said them all, and a count of a kind nothing when there is none or the progress has counted it
  const counted = countedKinds(row, columns)
  const says = (column) => {
    if (SIDE_COLUMNS.has(column)) return column === 'state' && row.kind === 'theme'
    if (PLACE_KINDS.has(column) && isAbove(column, row.kind)) return row.places[column].some((place) => !told.has(keyOf(place)))
    return !KIND_COLUMNS.has(column) || (!counted.has(column) && (row.below[column]?.length ?? 0) > 0)
  }
  const waiting = item.state === 'waiting' && item.waiting_on ? whoText(item.waiting_on, { t, withAgent, machine: item.machine || null }) : ''
  const { situation } = item
  const going = row.kind === 'project' && situation && situation.level !== 'on_track' && !isClosed(item) ? situation : null
  const shown = cardColumns(columns.filter(says))
  const cell = (column) => <RowCell key={column} column={column} row={column === 'marks' ? unsaid : row} open={openKind === column} onToggle={() => onToggle(column)} />
  return (
    <>
      <CardSide state={side.state} due={side.due} t={t} />
      <div className="deck-table-cell deck-card-sub" data-column="card-sub">
        <CardPlaces places={parts} kind={parentKind} testId="deck-card-parent" t={t} />
        <PlacesMark count={places} />
        {!heading && <span className="deck-card-kind">{t(`deck.list_level_${item.level}`)}</span>}
        {shown.first.map(cell)}
        {waiting && <span className="deck-card-waiting" data-testid="deck-card-waiting">{t('deck.card_waiting_on', { who: waiting })}</span>}
        {going && <span className={`deck-situation deck-situation-${going.level}`} title={going.why.join('\n')} data-testid="deck-table-situation" data-level={going.level}>{t(`deck.situation_${going.level}`)}</span>}
        {shown.rest.map(cell)}
      </div>
    </>
  )
}
