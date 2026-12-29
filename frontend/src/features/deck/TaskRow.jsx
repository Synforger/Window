// A task in the list: its title, what it does next and what holds it back under the title, and the columns of its facts at the right.
// Pressing the row does nothing: it is a row to read.

import LevelTag from './LevelTag.jsx'
import RowColumns from './RowColumns.jsx'
import { Blockers, CancelReason, NextStep, ProposalNotes } from './RowNotes.jsx'
import RowTitle from './RowTitle.jsx'
import { rowAttributes, rowClasses } from './rowClasses.js'
import './DoneRow.css'

export default function TaskRow({ node }) {
  const { item } = node
  return (
    <div className={`${rowClasses('deck-task', node)}${item.state === 'provisional' ? ' deck-task-provisional' : ''}`} {...rowAttributes(node)}>
      <div className="deck-task-main">
        <span className="deck-task-name">
          <LevelTag level="task" />
          <RowTitle item={item} />
        </span>
        <NextStep item={item} />
        <Blockers item={item} />
        {item.labels.length > 0 && <div className="deck-task-note">{item.labels.map((label) => <span key={label} className="deck-row-label">#{label}</span>)}</div>}
        <CancelReason item={item} />
        <ProposalNotes item={item} />
      </div>
      <RowColumns node={node} />
    </div>
  )
}
