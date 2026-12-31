// A heading of the table as a row of it: the fold in the mark's place, the tag and title with how many rows it holds, and, for a heading that stands for a theme, a milestone or a PJ, the values of that row in the
// columns the rows under it have (its state, days, ⚑ deadline, holder, progress, the places it stands in and what is under it), so that the heading is a line of the table as well as the head of a group. A heading of
// another kind (a holder, a state, a band of days, a label) has only its title. Over cards a heading is the name of what the cards under it are a part of and how many they are; a theme says no more there.

import { useState } from 'react'
import RunHeadingPick from '../run/RunHeadingPick.jsx'
import { openProposals } from '../seatState.js'
import CardCells from './CardCells.jsx'
import { BelowList } from './KindCells.jsx'
import RowCell from './RowCell.jsx'
import { CloseButton } from './TableCells.jsx'
import { HeadingFold, HeadingLabel, HeadingTag, LEVEL_OF_GROUP } from './HeadingParts.jsx'
import { LateTasks } from './NameNotes.jsx'
import { useTableBook } from './TableContext.js'

/** @param {{ node: import('./groupTree.js').Heading, open: boolean, columns: string[], depth: number }} props `columns` are the columns after the title, `depth` how many headings it stands inside */
export default function HeadingRow({ node, open, columns, depth }) {
  const [openKind, setOpenKind] = useState(null)
  const { group, row } = node
  const item = LEVEL_OF_GROUP[group] ? node.value : null
  const toggle = (column) => setOpenKind((was) => (was === column ? null : column))
  const { t, cards } = useTableBook()
  return (
    <>
      <div className={`deck-table-row deck-table-heading-row deck-table-heading-row-${group}`} data-testid="deck-table-group" data-group={node.id} data-group-kind={group} data-depth={depth} data-row-id={item?.id}>
        <div className="deck-table-mark"><RunHeadingPick node={node} /><HeadingFold node={node} open={open} /></div>
        <div className="deck-table-cell deck-table-name" data-column="name">
          <HeadingTag node={node} />
          <span className="deck-table-title">
            <span className="deck-table-title-line"><span className="deck-table-group-title" data-testid="deck-table-group-title"><HeadingLabel node={node} /></span><span className="deck-table-group-count" data-testid="deck-table-group-count">{cards ? t('deck.card_count', { count: node.count }) : node.count}</span></span>
            {item && (group === 'theme' || group === 'project') && <LateTasks item={item} className="deck-table-group-late" />}
          </span>
          {item && <CloseButton item={item} />}
        </div>
        {row && !cards && columns.map((column) => <RowCell key={column} column={column} row={row} open={openKind === column} onToggle={() => toggle(column)} />)}
        {row && cards && group !== 'theme' && <CardCells row={row} columns={columns} openKind={openKind} onToggle={toggle} heading />}
        {row && cards && group === 'theme' && row.proposalCount > 0 && <div className="deck-table-cell deck-card-sub" data-column="card-sub"><button type="button" className="deck-table-theme-proposals" onClick={openProposals} data-testid="deck-table-theme-proposals">{t('deck.list_goal_proposals', { count: row.proposalCount })}</button></div>}
      </div>
      {openKind && row && <BelowList items={row.below[openKind] ?? []} kind={openKind} />}
    </>
  )
}
