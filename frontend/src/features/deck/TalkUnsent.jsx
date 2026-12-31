// What is said of words that did not get into a tab, or are not known to have: why, the button that sends them once more, the one that deletes them unsent, and for words that may have
// arrived the way to the conversation to look. They are never sent again by themselves. Used by the talk of an open sheet (`SheetTalkList.jsx`) and by "your turn" (`UnsentWords.jsx`).

import { useState } from 'react'
import { labelOr } from './labelOr.js'
import { refusalWords } from './RowSend.jsx'
import { postRowDiscard, postRowResend } from './sheetSend.js'
import './Unsent.css'

/**
 * @param {{ row: { book: string, id: number }, talk: { id: number, state: 'failed' | 'unsure', reason?: string }, onGo: (() => void) | null, opening: boolean, onResent: () => void, t: Function }} props
 *   `onResent` is told that the words were sent again or deleted, so that they are read again
 */
export default function TalkUnsent({ row, talk, onGo, opening, onResent, t }) {
  const [isSending, setIsSending] = useState(false)
  const [refusal, setRefusal] = useState(null)
  const why = labelOr(t, `deck.talk_reason_${talk.reason}`, t('deck.talk_reason_unknown'))

  async function ask(post) {
    setIsSending(true)
    setRefusal(null)
    try {
      await post({ book: row.book, id: row.id, talk: talk.id })
      onResent()
    } catch (caught) {
      setRefusal(refusalWords(caught, t))
    } finally {
      setIsSending(false)
    }
  }

  return (
    <div className="deck-talk-unsent" data-testid="deck-talk-unsent" data-state={talk.state}>
      <p className="deck-sheet-failed" role="status">{t(talk.state === 'unsure' ? 'deck.talk_unsure' : 'deck.talk_failed', { why })}</p>
      <div className="deck-talk-unsent-actions">
        <button type="button" className="deck-choice" disabled={isSending} onClick={() => ask(postRowResend)} data-testid="deck-talk-resend">{t('deck.talk_resend')}</button>
        <button type="button" className="deck-choice" disabled={isSending} onClick={() => ask(postRowDiscard)} data-testid="deck-talk-discard">{t('deck.talk_discard')}</button>
        {talk.state === 'unsure' && <button type="button" className="deck-choice" disabled={!onGo || opening} onClick={onGo ?? undefined} data-testid="deck-talk-look">{t('deck.sheet_talk_go')}</button>}
      </div>
      {refusal && <p className="deck-sheet-failed" role="alert" data-testid="deck-talk-resend-failed">{refusal}</p>}
    </div>
  )
}
