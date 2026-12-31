// A thing the operator does with their own hands (a do): a task given to them with no question. The row shows the way, the title, what makes it done and its day;
// the head of the row always holds "Talk ›", "Did it" (the row is done at once; the sentence in the line beside it, if any, is kept as the proof and told to the tab that made the row), the one line for that
// sentence and the line that writes the tab (`RowActions.jsx`). The drawer is the one of every row (`RowDrawer.jsx`). A do is not answered: it stays until the operator presses "Did it", the machine's own check holds, or the tab that made it closes it on their words. A row of another machine is read here and done there.

import { useState } from 'react'
import RowActions from './RowActions.jsx'
import { DrawerToggle, RowDrawer } from './RowDrawer.jsx'
import RowCells, { TalkThere } from './RowCells.jsx'
import RowHead from './RowHead.jsx'
import LookAt from './LookAt.jsx'
import NowLine from './NowLine.jsx'
import OpenRowSheet from './OpenRowSheet.jsx'
import { doPrefill } from './talkPrefill.js'
import { useGoToConversation } from './useGoToConversation.js'
import { counterpartOf, rowOf } from './yourTurnRow.js'

/** @param {{ turn: object, places?: number, columns: string[], today: string | null, t: Function }} props `turn` is the row of the table (`turnRowOf`): the entry, the tab that made it and where it belongs */
export default function DoRow({ turn, places, columns, today, t }) {
  const row = rowOf(turn.entry, today)
  const counterpart = counterpartOf(row.counterpart, turn.tab)
  const here = !row.machine
  const { go, opening, error: openError } = useGoToConversation(here ? counterpart : null, here ? { book: row.book, id: row.id } : null, null, doPrefill(row, t))
  const [open, setOpen] = useState(false)

  return (
    <div className="deck-table-row deck-turn-row deck-do-row" data-testid="deck-do-row" data-book={row.book} data-item={row.id} data-machine={row.machine || undefined}>
      <DrawerToggle open={open} onToggle={() => setOpen(!open)} title={row.title} t={t} />
      <RowHead row={row} onGo={here ? go : null} places={places} lock={row.needsHuman ? t('deck.turn_human_mark') : undefined}>
        <LookAt lookAt={row.lookAt} t={t} />
        {row.doneCondition && <span className="deck-turn-line deck-do-condition" data-testid="deck-do-condition">{t('deck.do_done_when', { text: row.doneCondition })}</span>}
        <NowLine row={row} t={t} />
        {row.recheck && <span className="deck-turn-line deck-turn-recheck" data-testid="deck-row-recheck">{t('deck.turn_recheck')}</span>}
      </RowHead>
      <RowCells row={row} columns={columns} places={turn.places} counterpart={counterpart} t={t} onGo={null} busy={opening} />
      {here ? (
        <RowActions item={row} kind="do" go={go} opening={opening} openError={openError} testIds={{ actions: 'deck-do-actions', go: 'deck-do-go' }} sendTestId="deck-row-send" t={t} />
      ) : (
        <div className="deck-do-actions" data-testid="deck-do-actions"><TalkThere row={row} t={t} /></div>
      )}
      {open && (
        <RowDrawer row={row} counterpart={counterpart} t={t} isDo>
          {row.needsHuman && <p className="deck-turn-human-note" data-testid="deck-row-human">🔒 {t('deck.do_human_note')}</p>}
          {here && <OpenRowSheet row={row} t={t} />}
        </RowDrawer>
      )}
    </div>
  )
}
