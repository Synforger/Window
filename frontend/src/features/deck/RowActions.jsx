// The buttons that act on a row, the same wherever the row is opened (a row of "your turn", the foot of the sheet of a row): "Talk ›", then "Decide by the recommendation" for a row that asks or
// "Did it" with the line for a sentence for a thing the operator does, and the line that writes the tab (`RowSend.jsx`). Which of the two a row is comes from the backend (`kind`); nothing is
// judged here. The question on a milestone has no recommendation, so it has one button for each of its candidates with what is asked, the condition and the proof above them, and no line to the
// tab, which would read as the place to answer it. The writes of the buttons and what is said of a refusal are here alone; a row that stands in two places is held in both until the write is
// back (`rowWrites.js`).
// Used by `YourTurnRow.jsx`, `DoRow.jsx` and `SheetTalk.jsx`.

import { useState } from 'react'
import { postAnswer, postState } from './deckApi.js'
import { applyAnswered, applyDone } from './deckState.js'
import { errorText } from './errorText.js'
import { milestoneCandidates } from './milestoneQuestion.js'
import ProposalNote from './ProposalNote.jsx'
import RefLine from './RefLine.jsx'
import { evidenceWrittenAt } from './refs/writtenAt.js'
import RowSend from './RowSend.jsx'
import { runRowWrite, useRowWrite } from './rowWrites.js'
import './YourTurn.css'
import './Proposals.css'

/**
 * @param {{ item: { book: string, id: number, level: string, candidates?: string[], done_condition?: string, done_evidence?: string }, kind: 'question' | 'do' | null, recommendation?: string, go: (() => void) | null, opening: boolean, openError?: Error | null,
 *   testIds: { actions: string, go: string }, sendTestId: string, onSent?: (answer: object, words: string) => void, onWritten?: (row: object | null) => unknown, t: Function }} props
 *   `item` is the row as the backend sends it. `kind` is null for a row that asks nothing (or one a backend says nothing of): it has "Talk ›" and the line to the tab alone. `openError` is the failure of "Talk ›", said under the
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
  const answerWith = (text) => write(() => postAnswer({ ...row, text }), applyAnswered)
  const candidates = milestoneCandidates(item, kind)
  const asksMilestone = candidates.length > 0

  const shown = error || openError
  return (
    <>
      <div className="deck-do-actions deck-turn-actions" data-testid={testIds.actions}>
        {asksMilestone && (
          <div className="deck-milestone-proof" data-testid="deck-milestone-proof">
            <p className="deck-milestone-asks">{t('deck.milestone_asks')}</p>
            <p>{t('deck.do_done_when', { text: item.done_condition })}</p>
            <p><RefLine text={t('deck.milestone_reached_by', { text: item.done_evidence })} writtenAt={evidenceWrittenAt(item)} /></p>
          </div>
        )}
        {go && <button type="button" className="deck-turn-link" disabled={opening} onClick={go} data-testid={testIds.go}>{t('deck.turn_go')}</button>}
        {kind === 'question' && recommendation && (
          <button type="button" className="deck-turn-button deck-turn-button-primary" disabled={busy} onClick={decide} data-testid="deck-decide">{t('deck.turn_decide')}</button>
        )}
        {candidates.map((candidate, index) => (
          <button key={candidate} type="button" className={`deck-turn-button${index === 0 ? ' deck-turn-button-primary' : ''}`} disabled={busy} onClick={() => answerWith(candidate)} data-testid="deck-milestone-answer">{candidate}</button>
        ))}
        {kind === 'do' && (
          <>
            <button type="button" className="deck-turn-button deck-turn-button-primary" disabled={busy} onClick={did} data-testid="deck-do-did">{t('deck.do_did')}</button>
            <ProposalNote value={note} busy={busy} onChange={setNote} t={t} />
          </>
        )}
        {!asksMilestone && <RowSend item={row} t={t} testId={sendTestId} onSent={onSent} />}
      </div>
      {shown && <p className="deck-turn-error" role="alert" data-testid="deck-row-error">{errorText(shown, t)}</p>}
    </>
  )
}
