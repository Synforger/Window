// A row that waits for the operator. It is shut at first: the ▸, the head (the title, with the recommendation in one line under it) and the cells of its fixed columns. Under them stands the line of actions: "Talk ›"
// (to the conversation of the tab, opening the tab first when it sleeps or is gone, where the recommendation is argued about), the one button that decides by the recommendation (the operator's own write, which
// also finishes a row only a human's answer can finish) and the one line that writes the tab (`RowActions.jsx`). An answer other than the recommendation is said in the conversation or in that line. The drawer
// holds the rest of what the row says, and opens the sheet of the row, where the answers of the tab are read.

import { whoText } from './holderLabel.js'
import { useState } from 'react'
import RowActions from './RowActions.jsx'
import { DrawerToggle, RowDrawer } from './RowDrawer.jsx'
import RowCells, { TalkThere } from './RowCells.jsx'
import RecommendLine from './RecommendLine.jsx'
import RowHead from './RowHead.jsx'
import OpenRowSheet from './OpenRowSheet.jsx'
import LookAt from './LookAt.jsx'
import { touchText } from './lastTouch.js'
import { questionPrefill, rowPrefill } from './talkPrefill.js'
import { useGoToConversation } from './useGoToConversation.js'
import { WAIT } from './yourTurnData.js'
import { counterpartOf, rowOf } from './yourTurnRow.js'

/** @param {{ turn: object, places?: number, columns: string[], today: string | null, t: Function }} props `turn` is the row of the table (`turnRowOf`): the entry, the tab that asks and where it belongs */
export default function YourTurnRow({ turn, places, columns, today, t }) {
  const row = rowOf(turn.entry, today)
  const counterpart = counterpartOf(row.counterpart, turn.tab)
  const waiting = row.waiting || whoText(row.waitingOn, { t, withAgent: false, machine: row.machine || null })
  // A row of another machine is read here and talked about there: it has no conversation on this machine and nothing the operator writes
  const here = !row.machine
  const { go, opening, error: openError } = useGoToConversation(here ? counterpart : null, here ? { book: row.book, id: row.id } : null, null, row.kind === WAIT ? rowPrefill(row, t) : questionPrefill(row, t))
  const [open, setOpen] = useState(false)
  return (
    <div className={`deck-table-row deck-turn-row${row.state === 'waiting' ? ' deck-turn-row-waiting' : ''}`} data-testid="deck-row" data-book={row.book} data-item={row.id} data-machine={row.machine || undefined}>
      <DrawerToggle open={open} onToggle={() => setOpen(!open)} title={row.title} t={t} />
      <RowHead row={row} onGo={go} places={places} lock={row.needsHuman ? t('deck.turn_human_mark') : undefined}>
        <LookAt lookAt={row.lookAt} t={t} />
        {row.touchKnown && <span className="deck-turn-line deck-turn-touch" data-testid="deck-row-touch">{touchText(row.touch, t)}</span>}
        {row.recommendation && <RecommendLine text={row.recommendation} t={t} />}
        {row.question && <span className="deck-turn-line deck-turn-question" data-testid="deck-row-question">{t('deck.turn_asks', { text: row.question })}</span>}
        {waiting && <span className="deck-turn-line" data-testid="deck-row-waiting">{t('deck.turn_waiting', { text: waiting })}</span>}
        {row.recheck && <span className="deck-turn-line deck-turn-recheck" data-testid="deck-row-recheck">{t('deck.turn_recheck')}</span>}
      </RowHead>
      <RowCells row={row} columns={columns} places={turn.places} counterpart={counterpart} t={t} />
      {here ? (
        <RowActions item={row} kind={row.kind} recommendation={row.recommendation} go={go} opening={opening} openError={openError} testIds={{ actions: 'deck-turn-actions', go: 'deck-row-go' }} sendTestId="deck-row-send" t={t} />
      ) : (row.talkUrl || row.openUrl) && (
        <div className="deck-do-actions deck-turn-actions" data-testid="deck-turn-actions"><TalkThere row={row} t={t} /></div>
      )}
      {open && (
        <RowDrawer row={row} counterpart={counterpart} t={t}>
          {row.needsHuman && <p className="deck-turn-human-note" data-testid="deck-row-human">🔒 {t('deck.turn_human_note')}</p>}
          {here && <OpenRowSheet row={row} t={t} />}
        </RowDrawer>
      )}
    </div>
  )
}
