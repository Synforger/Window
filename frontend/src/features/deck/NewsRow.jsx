// The news that a row the operator asked for is done by someone else: the way, the title, "done" and when, with "Talk ›" to the tab that closed it (by the row's door when that tab is gone), "Seen" (the news leaves the picture,
// as the card of the changes does: a line of the record that names the line that closed the row) and the one line for a sentence, kept in the record and told to the tab. The news also goes by itself
// after the days the backend keeps it.
// The same row says that a reply came to words the operator sent about a row that stands nowhere else in the picture: "a reply came" and when, "Talk ›" to the tab that answered and the way to the
// sheet of the row. It has no "Seen": it leaves once the sheet shows the reply.

import { useState } from 'react'
import { markSeen } from './changedActions.js'
import { applyNewsSeen } from './deckState.js'
import { DrawerToggle } from './RowDrawer.jsx'
import RowCells, { TalkThere } from './RowCells.jsx'
import RowHead from './RowHead.jsx'
import ProposalNote from './ProposalNote.jsx'
import OpenRowSheet from './OpenRowSheet.jsx'
import { newsPrefill, rowPrefill } from './talkPrefill.js'
import { timeText } from './recordLines.js'
import { useGoToConversation } from './useGoToConversation.js'
import { errorText } from './errorText.js'
import { counterpartOf, rowOf } from './yourTurnRow.js'

/** @param {{ turn: object, columns: string[], today: string | null, t: Function }} props `turn` is the row of the table (`turnRowOf`): `payload` is the line of the look (`{ item, event_id, at, writer_id }`, or `{ item, talk, at, writer_id }` for a reply), `tab` the tab that closed the row or answered */
export default function NewsRow({ turn, columns, today, t }) {
  const line = turn.payload
  const row = rowOf(turn.entry, today)
  const counterpart = counterpartOf(line.writer_id, turn.tab)
  const here = !row.machine
  const isReply = line.talk !== undefined
  const rowRef = here ? { book: row.book, id: row.id } : null
  // The news goes to the tab that closed the row while it is there, as the card of the changes does. A reply, and the news of a tab that is gone, go by the row's door.
  const isToCloser = !isReply && !!counterpart && counterpart.kind !== 'gone'
  const { go, opening, error: openError } = useGoToConversation(here ? counterpart : null, isToCloser ? null : rowRef, null, isReply ? rowPrefill(row, t) : newsPrefill(row, t), { talkRow: rowRef })
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const [seeing, setSeeing] = useState(false)
  const [error, setError] = useState(null)

  const seen = async () => {
    setSeeing(true)
    setError(null)
    try {
      const lines = [{ book: row.book, eventId: line.event_id }]
      await markSeen(lines, { decision: 'seen', note: note.trim(), label: row.title })
      applyNewsSeen(lines)
    } catch (caught) {
      setError(caught)
      setSeeing(false)
    }
  }

  const shown = error || openError
  return (
    <div className="deck-table-row deck-turn-row deck-news-row" data-testid="deck-news-row" data-book={row.book} data-item={row.id} data-machine={row.machine || undefined} data-reply={isReply || undefined}>
      <DrawerToggle open={open} onToggle={() => setOpen(!open)} title={row.title} t={t} />
      <RowHead row={row} onGo={here ? go : null}>
        {row.askedWords && <span className="deck-turn-line" data-testid="deck-news-request">{t('deck.turn_sum_request', { text: row.askedWords })}</span>}
      </RowHead>
      <RowCells row={row} columns={columns} places={turn.places} counterpart={counterpart} t={t} onGo={null} stateKey={isReply ? 'deck.reply_came' : 'deck.state_done'} stateWhen={timeText(line.at)} />
      <div className="deck-do-actions" data-testid="deck-news-actions">
        {here ? (
          <>
            {go && <button type="button" className="deck-turn-link" disabled={opening} onClick={go} data-testid="deck-news-go">{t('deck.turn_go')}</button>}
            {isReply ? <OpenRowSheet row={row} t={t} /> : (
              <>
                <button type="button" className="deck-turn-button deck-turn-button-primary" disabled={seeing} onClick={seen} data-testid="deck-news-seen">{t('deck.changed_seen')}</button>
                <ProposalNote value={note} busy={seeing} onChange={setNote} t={t} />
              </>
            )}
          </>
        ) : (
          <TalkThere row={row} t={t} />
        )}
      </div>
      {open && (
        <div className="deck-turn-drawer" data-testid="deck-row-drawer">
          <dl className="deck-turn-fields">
            {row.evidence && <div className="deck-turn-field"><dt>{t('deck.turn_d_evidence')}</dt><dd>{row.evidence}</dd></div>}
            {row.doneCondition && <div className="deck-turn-field"><dt>{t('deck.do_d_done_when')}</dt><dd>{row.doneCondition}</dd></div>}
          </dl>
        </div>
      )}
      {shown && <p className="deck-turn-error" role="alert" data-testid="deck-row-error">{errorText(shown, t)}</p>}
    </div>
  )
}
