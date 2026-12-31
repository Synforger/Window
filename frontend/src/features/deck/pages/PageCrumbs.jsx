// The way at the top of a page: where the row of the page stands, as grey boxes in boxes, one under the other. The outermost box is the book (pressed, it goes back to the task seat); in it stands one way of boxes for
// each parent the row has (two at most, then "N more"), the highest row's box first, each holding the box of the row under it, and the innermost place is the tag "This page" (the name of the row stands right below, in the
// head). A row of a milestone in a milestone, or of a theme in a theme, shows the whole way up through its own kind. The only colour is a small square at the head of each box, by the kind of its row; no title is cut and
// no box is folded away. Each box above the page is pressed at its title to go to its page. The way a row says elsewhere (a cell of the table, the title of a row) is `table/PlaceBox.jsx`. Used by `Page.jsx`.

import { useMemo } from 'react'
import { relationsOf } from '../table/rowRelations.js'
import { openPage, openRowOnPage } from './pageState.js'

/** The ways shown before the rest are said as "N more". */
const WAYS_SHOWN = 2

/** One box: its title at the head (pressed to go there) and under it what stands in it. The other props go on the button. */
function WayBox({ level, title, onPress, children, ...rest }) {
  return (
    <div className="deck-way-box">
      <button type="button" className="deck-way-name" onClick={onPress} {...rest}>
        <i className={`deck-way-mark deck-way-mark-${level}`} aria-hidden="true" />
        <span>{title}</span>
      </button>
      {children}
    </div>
  )
}

/** The boxes of one way, the highest row first, down to `end`. */
function Way({ rows, end }) {
  const [row, ...rest] = rows
  if (!row) return end
  return (
    <WayBox level={row.level} title={row.title} onPress={() => openRowOnPage(row)} data-testid="deck-table-chip" data-row-id={row.id}>
      <Way rows={rest} end={end} />
    </WayBox>
  )
}

/** @param {{ item: object, book: { name: string, items: object[], links?: object[] }, t: Function }} props `item` is the row of the page */
export default function PageCrumbs({ item, book, t }) {
  const ways = useMemo(() => {
    const relations = relationsOf(book)
    return relations.parentsOf(item).map((parent) => [...relations.chainOf(parent), parent])
  }, [item, book])
  // a row right under the book has one way with no row in it
  const shown = ways.length === 0 ? [[]] : ways.slice(0, WAYS_SHOWN)
  const here = <span className="deck-way-here" aria-current="page" data-testid="deck-page-crumb-here">{t('deck.page_here')}</span>
  return (
    <nav className="deck-page-crumbs" aria-label={t('deck.page_crumbs')} data-testid="deck-page-crumbs">
      <WayBox level="book" title={t('deck.page_book')} onPress={() => openPage({ kind: 'book', book: book.name })} data-testid="deck-page-crumb" data-kind="book">
        {shown.map((way, at) => <Way key={at} rows={way} end={here} />)}
        {ways.length > WAYS_SHOWN && <span className="deck-way-more" title={ways.slice(WAYS_SHOWN).map((way) => way[way.length - 1].title).join(', ')} data-testid="deck-page-crumbs-more">{t('deck.table_place_more', { count: ways.length - WAYS_SHOWN })}</span>}
      </WayBox>
    </nav>
  )
}
