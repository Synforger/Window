// The buttons that act on a row, the same wherever the row is opened (a row of "your turn", the foot of the sheet of a row): "Talk ›", then "Decide by the recommendation" for a row that asks or
// "Did it" with the line for a sentence for a thing the operator does, and the line that writes the tab (`RowSend.jsx`). Which of the two a row is comes from the backend (`kind`); nothing is
// judged here. The writes of the two buttons and what is said of a refusal are here alone; a row that stands in two places is held in both until the write is back (`rowWrites.js`).
// Used by `YourTurnRow.jsx`, `DoRow.jsx` and `SheetTalk.jsx`.

import { useState } from 'react'
import { postAnswer, postState } from './deckApi.js'
import { applyAnswered, applyDone } from './deckState.js'
import { errorText } from './errorText.js'
import ProposalNote from './ProposalNote.jsx'
import RowSend from './RowSend.jsx'
import { runRowWrite, useRowWrite } from './rowWrites.js'
import './YourTurn.css'
import './Proposals.css'

/**
 * @param {{ item: { book: string, id: number }, kind: 'question' | 'do' | null, recommendation?: string, go: (() => void) | null, opening: boolean, openError?: Error | null,
 *   testIds: { actions: string, go: string }, sendTestId: string, onSent?: (answer: object, words: string) => void, onWritten?: (row: object | null) => unknown, t: Function }} props
 *   `kind` is null for a row that asks nothing (or one a backend says nothing of): it has "Talk ›" and the line to the tab alone. `openError` is the failure of "Talk ›", said under the
 *   buttons with the refusals. `onWritten` runs after a press that wrote (with the row the backend answered) or was refused (with null), and the buttons stay held until what it returns is done.
 */
export default function RowActions({ item, kind, recommendation = '', go, opening, openError = null, testIds, sendTestId, onSent, onWritten, t }) {
  const [note, setNote] = useState('')
  const row = { book: item.book, id: item.id }
  const { busy, error } = useRowWrite(row)

  const write = (post, apply) => runRowWrite(row, async () => {
    let written = null
    try {
      written = (await post()).item
      apply(written)
    } finally {
      await onWritten?.(written)
    }
  })
  const decide = () => write(() => postAnswer({ ...row, recommend: true }), applyAnswered)
  const did = () => write(() => postState({ ...row, to: 'done', evidence: note.trim() }), applyDone)

  const shown = error || openError
  return (
    <>
      <div className="deck-do-actions deck-turn-actions" data-testid={testIds.actions}>
        {go && <button type="button" className="deck-turn-link" disabled={opening} onClick={go} data-testid={testIds.go}>{t('deck.turn_go')}</button>}
        {kind === 'question' && recommendation && (
          <button type="button" className="deck-turn-button deck-turn-button-primary" disabled={busy} onClick={decide} data-testid="deck-decide">{t('deck.turn_decide')}</button>
        )}
        {kind === 'do' && (
          <>
            <button type="button" className="deck-turn-button deck-turn-button-primary" disabled={busy} onClick={did} data-testid="deck-do-did">{t('deck.do_did')}</button>
            <ProposalNote value={note} busy={busy} onChange={setNote} t={t} />
          </>
        )}
        <RowSend item={row} t={t} testId={sendTestId} onSent={onSent} />
      </div>
      {shown && <p className="deck-turn-error" role="alert" data-testid="deck-row-error">{errorText(shown, t)}</p>}
    </>
  )
}
