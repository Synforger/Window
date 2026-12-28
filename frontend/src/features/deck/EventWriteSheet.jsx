// The sheet of the form that writes an event (a new one, or a change of one): the fields, or the choice between Google's version and what was typed, and in the foot, which
// stays under what slides, what a send does to the guests, why one was refused and the buttons. Called by `EventNewSheet.jsx` and `EventSheet.jsx`.

import EventConflict from './EventConflict.jsx'
import EventForm from './EventForm.jsx'
import { refusalText } from './eventRefusal.js'
import SheetFrame from './SheetFrame.jsx'
import './EventForm.css'

/**
 * @param {{ editor: ReturnType<import('./useEventEditor.js').useEventEditor>, heading: string, books?: string[], onCancel: () => void,
 *   onTakeTheirs?: (event: import('./calendarApi.js').CalendarEvent) => void, t: Function }} props
 */
export default function EventWriteSheet({ editor, heading, books = [], onCancel, onTakeTheirs, t }) {
  const { draft, base, seen, theirs, sending, refusal, canSend, save, writeMine } = editor
  const guests = (theirs ?? seen)?.guest_count ?? 0
  const choosing = theirs !== null
  const head = <strong className="deck-sheet-title" data-testid="deck-sheet-title">{heading}</strong>
  const foot = (
    <div className="deck-event-foot">
      {guests > 0 && <p className="deck-event-note deck-event-warn" data-testid="deck-event-guests">{t('deck.event_guests_told', { count: guests })}</p>}
      {choosing && theirs.description_has_format && draft.description !== base.description && <p className="deck-event-note deck-event-warn">{t('deck.event_format_lost')}</p>}
      {refusal && <p className="deck-event-note deck-event-warn" role="alert" data-testid="deck-event-refused">{refusalText(refusal, t)}</p>}
      <div className="deck-event-buttons">
        {choosing ? (
          <>
            <button type="button" className="deck-choice" disabled={sending} onClick={() => onTakeTheirs(theirs)} data-testid="deck-event-take-theirs">{t('deck.event_take_theirs')}</button>
            <button type="button" className="deck-choice deck-event-primary" disabled={sending} onClick={writeMine} data-testid="deck-event-write-mine">{t('deck.event_write_mine')}</button>
          </>
        ) : (
          <>
            <button type="button" className="deck-choice" disabled={sending} onClick={onCancel} data-testid="deck-event-cancel">{t('common.cancel')}</button>
            <button type="button" className="deck-choice deck-event-primary" disabled={!canSend} onClick={save} data-testid="deck-event-save">
              {t(sending ? 'deck.event_sending' : seen ? 'deck.event_save' : 'deck.event_create')}
            </button>
          </>
        )}
      </div>
    </div>
  )
  return (
    <SheetFrame title={heading} head={head} foot={foot} t={t}>
      {choosing ? <EventConflict editor={editor} t={t} /> : <EventForm editor={editor} books={books} t={t} />}
    </SheetFrame>
  )
}
