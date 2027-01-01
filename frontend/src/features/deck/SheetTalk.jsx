// The foot of the open sheet of a row: the talk of a row that has one (`SheetTalkList.jsx`, as tall as it is and no taller than what leaves the row in sight, `useKeptBody.js`) and under it the same
// buttons the row has in "your turn" (`RowActions.jsx`): "Talk ›" (to the conversation of the tab that holds the row, with the field of that conversation already naming the row), "Decide by the
// recommendation" or "Did it" by what the backend says the row asks (the candidates of the question on a milestone), and the field to write in and send, which that question has none of. A question shows its recommendation above the button that decides by it. A write puts the row
// the backend answered on the board, so the sheet stays and says the new state, and the list is read behind it. Only an open sheet has it; the row in a list or a card is as it was. Used by `ItemSheet.jsx`.

import { labelOr } from './labelOr.js'
import { readAfterWrite, readBoard } from './boardReader.js'
import { applyWrittenRows } from './boardState.js'
import { milestoneCandidates } from './milestoneQuestion.js'
import RecommendLine from './RecommendLine.jsx'
import RowActions from './RowActions.jsx'
import SheetTalkList from './SheetTalkList.jsx'
import { rowPrefill } from './talkPrefill.js'
import { useGoToConversation } from './useGoToConversation.js'
import { useKeptBody } from './useKeptBody.js'
import { useRowTalks } from './useRowTalks.js'

/** @param {{ item: { book: string, id: number, level: string, title: string, turn_kind?: string | null, recommendation?: string | null }, t: Function }} props */
export default function SheetTalk({ item, t }) {
  const { go, opening, error } = useGoToConversation(null, { book: item.book, id: item.id }, null, rowPrefill(item, t))
  const { talks, failed, add, reload } = useRowTalks({ book: item.book, id: item.id })
  const foot = useKeptBody(talks.length > 0)
  // A row read from a backend of an earlier version says nothing of what it asks: it has "Talk ›" and the field alone, as it had.
  const kind = item.turn_kind ?? null
  const recommendation = (item.recommendation ?? '').trim()

  // The row the backend answered takes its place at once and the buttons are free; the list is read behind them. A refused press reads it
  // now, holding nothing. A row of another machine is not in this machine's books: the buttons are held until the read brings it, as before.
  const written = (now) => {
    if (!now) readBoard()
    else if (applyWrittenRows([now])) readAfterWrite()
    else return readBoard()
    return undefined
  }

  // The line just sent stands in the talk at once; the read after it brings what the backend wrote. A backend that names no line is only read again.
  const sent = (answer, words) => {
    if (answer.talk) add({ id: answer.talk, words, sent_at: new Date().toISOString(), via: 'sheet', tab: answer.tab, tab_name: answer.tab_name ?? null, state: 'sending', reply: null, replied_at: null })
    reload()
  }

  return (
    <footer ref={foot} className="deck-sheet-talk" data-testid="deck-sheet-talk" data-talks={talks.length || undefined}>
      {talks.length === 0 && milestoneCandidates(item, kind).length === 0 && <p className="dim" data-testid="deck-sheet-talk-note">{t('deck.sheet_talk_note')}</p>}
      {talks.length > 0 && <SheetTalkList row={{ book: item.book, id: item.id }} talks={talks} onGo={go} opening={opening} onResent={reload} t={t} />}
      {failed && <p className="dim" role="status" data-testid="deck-talk-unread">{t('deck.talk_unread')}</p>}
      {kind === 'question' && recommendation && <RecommendLine text={recommendation} t={t} />}
      <RowActions item={item} kind={kind} recommendation={recommendation} go={go} opening={opening} testIds={{ actions: 'deck-sheet-actions', go: 'deck-sheet-talk-go' }} sendTestId="deck-sheet-talk" onSent={sent} onWritten={written} t={t} />
      {error && <p className="deck-sheet-failed" role="alert" data-testid="deck-sheet-talk-go-failed">{labelOr(t, `deck.sheet_talk_refusal_${error.code}`, t('deck.sheet_talk_go_failed'))}</p>}
    </footer>
  )
}
