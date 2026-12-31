// The column at the right of a card: how the row stands (a late row says by how many days, a waiting one that it waits, a done one its mark) over its day. The two are cells of the columns "state" and
// "due", so what hides a cell hides them, and a column the face took away is not passed. Used by `CardCells.jsx` and `../RowCells.jsx`.

/**
 * @param {{ state?: import('react').ReactNode, due?: import('react').ReactNode, t: Function }} props `state` and `due` are what the two cells hold; one that is not passed has no cell
 */
export default function CardSide({ state, due, t }) {
  if (state === undefined && due === undefined) return null
  return (
    <div className="deck-card-side">
      {state !== undefined && <div className="deck-table-cell deck-card-word" data-column="state" data-label={t('deck.table_column_state')}>{state}</div>}
      {due !== undefined && <div className="deck-table-cell deck-card-day" data-column="due" data-label={t('deck.table_column_due')}>{due}</div>}
    </div>
  )
}
