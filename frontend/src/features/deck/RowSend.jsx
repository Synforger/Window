// The one line that writes the tab holding a row: the words go to it as the operator's own (`sheetSend.js`), with what came of it said under the line (sent, kept for a tab that cannot take it yet, or the
// words of the refusal). Used by the foot of the open sheet of a row (`SheetTalk.jsx`) and by the row of a question of "your turn", which says it in the same words; `TalkUnsent.jsx`
// says a refusal to send again in the words of this file.

import { useState } from 'react'
import { DeckApiError } from './deckApi.js'
import { labelOr } from './labelOr.js'
import { postRowMessage } from './sheetSend.js'
import './Sheet.css'

// Why a send failed: the screen's own words for a code it knows, else what the backend says (what the guard objects to, with the places it found), else only that it failed.
function failedWords(outcome, t) {
  const why = outcome.reason ? t('deck.sheet_talk_failed_why', { why: outcome.reason }) : t('deck.sheet_talk_failed')
  return labelOr(t, `deck.sheet_talk_refusal_${outcome.code}`, why)
}

// A call that left before the machine of the tab fell silent may have given it the words, which the screen says apart from words that went nowhere.
const codeOf = (refusal) => (refusal.code === 'deck_tab_unreachable' && refusal.params.sent ? 'deck_tab_unreachable_sent' : refusal.code)

const reasonOf = (refusal) => {
  if (refusal.params.reason) return [refusal.params.reason, ...(refusal.params.hits ?? [])].join('\n')
  // a failure with no sentence of its own carries its code as the message
  return refusal.message === refusal.code ? '' : refusal.message
}

/** A refusal of a door that sends words, in the operator's words. */
export function refusalWords(caught, t) {
  const refusal = caught instanceof DeckApiError ? caught : new DeckApiError('network', '', 0)
  return failedWords({ code: codeOf(refusal), reason: reasonOf(refusal) }, t)
}

// What is said under the line after a send: the name of the tab the words went to, when the backend gives one.
function sentWords(outcome, t) {
  if (outcome.tabName) return t(outcome.kept ? 'deck.sheet_talk_kept_to' : 'deck.sheet_talk_sent_to', { name: outcome.tabName })
  return t(outcome.kept ? 'deck.sheet_talk_kept' : 'deck.sheet_talk_sent')
}

/**
 * @param {{ item: { book: string, id: number }, t: Function, testId: string, onSent?: (answer: object, words: string) => void }} props `testId` is the head of the names the parts take
 *   for the tests (`<testId>-input`, `-send`, `-sent`, `-failed`); `onSent` is told the answer of the door and the words that went
 */
export default function RowSend({ item, t, testId, onSent }) {
  const [text, setText] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [outcome, setOutcome] = useState(null)

  async function send(event) {
    event.preventDefault()
    if (!text.trim()) return
    setIsSending(true)
    try {
      const sent = await postRowMessage({ book: item.book, id: item.id, text })
      setText('')
      setOutcome({ ok: true, kept: sent.kept, tabName: sent.tab_name })
      onSent?.(sent, text)
    } catch (caught) {
      setOutcome({ ok: false, words: refusalWords(caught, t) })
    } finally {
      setIsSending(false)
    }
  }

  return (
    <>
      <form className="deck-sheet-talk-form deck-row-send-form" onSubmit={send}>
        <input type="text" value={text} onChange={(event) => setText(event.target.value)} placeholder={t('deck.sheet_talk_placeholder')} aria-label={t('deck.sheet_talk_placeholder')} data-testid={`${testId}-input`} />
        <button type="submit" className="deck-choice deck-row-submit" disabled={isSending || !text.trim()} data-testid={`${testId}-send`}>{t('deck.sheet_talk_send')}</button>
      </form>
      {outcome?.ok && <p className="dim deck-row-send-note" role="status" data-testid={`${testId}-sent`}>{sentWords(outcome, t)}</p>}
      {outcome && !outcome.ok && <p className="deck-sheet-failed deck-row-send-note" role="alert" data-testid={`${testId}-failed`}>{outcome.words}</p>}
    </>
  )
}
