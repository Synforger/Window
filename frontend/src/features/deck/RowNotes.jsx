// The lines under the title of a row of the list: what the task does next, who it waits for, why it is held back and why a row was cancelled. Each draws nothing when the row has none.

import { isClosed } from './boardData.js'
import { holderText, whoText } from './holderLabel.js'
import { useListBook } from './ListContext.js'
import { blockersOf } from './listStats.js'
import ProposalEntry from './ProposalEntry.jsx'
import { RowDrawer } from './RowDrawer.jsx'
import { rowOf } from './yourTurnRow.js'

export function blockerText(blocker, { t, withAgent }) {
  if (blocker.kind === 'book') return t('deck.list_blocked_by_book', { book: blocker.book })
  if (blocker.kind === 'wait') return t('deck.list_waiting', { text: blocker.text })
  if (blocker.kind === 'hold') return t('deck.hold_reason', { text: blocker.text })
  if (!blocker.holder) return t('deck.list_blocked_by', { title: blocker.title })
  return t('deck.list_blocked_by_holder', { title: blocker.title, holder: holderText(blocker.holder, { t, withAgent }) })
}

/** "Waiting for: <row> (<who holds it>)", one line for each row, book or wait that holds the row back, and the reason it is held back. */
export function Blockers({ item }) {
  const book = useListBook()
  const nameOf = (name) => whoText(name, { t: book.t, withAgent: book.withAgent, machine: item.machine || null })
  return blockersOf(item, book.facts, nameOf).map((blocker) => (
    <div key={`${blocker.kind}:${blocker.title || blocker.book || blocker.text}`} className="deck-task-note" data-testid="deck-list-blocker">{blockerText(blocker, book)}</div>
  ))
}

/** What a task that is not closed does next (the field `next_step`). */
export function NextStep({ item }) {
  const { t } = useListBook()
  if (!item.next_step || isClosed(item)) return null
  return <div className="deck-task-note" data-testid="deck-list-next-step">{t('deck.list_next_step', { text: item.next_step })}</div>
}

/** Why a row was cancelled, under the cancelled row. */
export function CancelReason({ item }) {
  const { t } = useListBook()
  if (item.state !== 'cancelled' || !item.cancel_reason) return null
  return <div className="deck-task-note" data-testid="deck-list-cancel-reason">{t('deck.list_cancel_reason', { text: item.cancel_reason })}</div>
}

/** In a proposal's drawer: what the proposal says about the row (`ProposalEntry`), and the row's own drawer when it was pressed. Draws nothing in the list. */
export function ProposalNotes({ item }) {
  const { t, today, proposal } = useListBook()
  if (!proposal) return null
  const entry = proposal.entryOf.get(item.id)
  const shown = proposal.shown.has(item.id)
  if (!entry && !shown) return null
  return (
    <div className="deck-proposal-notes" data-testid="deck-proposal-notes">
      {entry && <ProposalEntry bundle={proposal.bundle} entry={entry} t={t} />}
      {shown && <RowDrawer row={rowOf({ item, path: [] }, today)} counterpart={null} t={t} />}
    </div>
  )
}
