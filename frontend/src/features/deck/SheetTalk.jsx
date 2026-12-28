// The foot of the open sheet of a row: "Talk ›" (to the conversation of the tab that holds the row, with the field of that conversation already naming the row), the talk of a task
// or a subtask that has one (`SheetTalkList.jsx`, as tall as it is and no taller than what leaves the row in sight, `useKeptBody.js`) and, right under it, a field to write in and
// send, which the tab that holds the row is given as the operator's words (`RowSend.jsx`). Only an open sheet has it; the row in a list or a card is as it was. Used by `ItemSheet.jsx`.

import { labelOr } from './labelOr.js'
import RowSend from './RowSend.jsx'
import SheetTalkList from './SheetTalkList.jsx'
import { useGoToConversation } from './useGoToConversation.js'
import { useKeptBody } from './useKeptBody.js'
import { useRowTalks } from './useRowTalks.js'

// The levels that have a talk of their own: a task and a request under it.
const TALK_LEVELS = new Set(['task', 'subtask'])

/** @param {{ item: { book: string, id: number, level: string, title: string }, t: Function }} props */
export default function SheetTalk({ item, t }) {
  const { go, opening, error } = useGoToConversation(null, { book: item.book, id: item.id }, null, t('deck.talk_prefill_row', { title: item.title }))
  const hasTalk = TALK_LEVELS.has(item.level)
  const { talks, failed, add, reload } = useRowTalks(hasTalk ? { book: item.book, id: item.id } : null)
  const foot = useKeptBody(talks.length > 0)

  // The line just sent stands in the talk at once; the read after it brings what the backend wrote. A backend that names no line is only read again.
  const sent = (answer, words) => {
    if (!hasTalk) return
    if (answer.talk) add({ id: answer.talk, words, sent_at: new Date().toISOString(), via: 'sheet', tab: answer.tab, tab_name: answer.tab_name ?? null, state: 'waiting', reply: null, replied_at: null })
    reload()
  }

  return (
    <footer ref={foot} className="deck-sheet-talk" data-testid="deck-sheet-talk" data-talks={talks.length || undefined}>
      <div className="deck-sheet-talk-head">
        <button type="button" className="deck-choice" onClick={go ?? undefined} disabled={!go || opening} data-testid="deck-sheet-talk-go">{t('deck.sheet_talk_go')}</button>
        <span className="dim">{t('deck.sheet_talk_note')}</span>
      </div>
      {talks.length > 0 && <SheetTalkList talks={talks} onGo={go} opening={opening} t={t} />}
      {failed && <p className="dim" role="status" data-testid="deck-talk-unread">{t('deck.talk_unread')}</p>}
      <RowSend item={item} t={t} testId="deck-sheet-talk" onSent={sent} />
      {error && <p className="deck-sheet-failed" role="alert" data-testid="deck-sheet-talk-go-failed">{labelOr(t, `deck.sheet_talk_refusal_${error.code}`, t('deck.sheet_talk_go_failed'))}</p>}
    </footer>
  )
}
