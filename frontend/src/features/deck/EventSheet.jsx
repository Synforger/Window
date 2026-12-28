// The sheet of an event of a calendar: what the calendar gave of it, as text. For a book whose calendar can be written, the event is read from Google as it is now while the
// text stays up, and one that can be changed (the operator's own, not a repeating one) gets "Edit" (the form, `EventWriteSheet.jsx`) and "Delete", which asks once more
// before it takes the event away. Used by `DeckSheet.jsx`.

import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useT } from '../../i18n/t.js'
import { deleteCalendarEvent } from './calendarApi.js'
import { calendarWritten, getSnapshot, subscribe } from './calendarWriteState.js'
import { eventFields, shownEvent } from './eventFields.js'
import { refusalText } from './eventRefusal.js'
import EventWriteSheet from './EventWriteSheet.jsx'
import { labelOr } from './labelOr.js'
import SheetFields from './SheetFields.jsx'
import SheetFrame from './SheetFrame.jsx'
import { closeSheet } from './sheetState.js'
import { useEventEditor } from './useEventEditor.js'
import { useLiveEvent } from './useLiveEvent.js'
import './EventForm.css'

// Reads that failed for these say that there is nothing to change here, not that something went wrong.
const NOTHING_TO_CHANGE = new Set(['calendar_event_gone', 'calendar_not_writable'])

/** The form on the event as it was read when "Edit" was pressed. */
function EventEdit({ event, onDone, onCancel, t }) {
  const editor = useEventEditor({ event, onSaved: onDone })
  return <EventWriteSheet editor={editor} heading={t('deck.event_edit_heading')} onCancel={onCancel} onTakeTheirs={onDone} t={t} />
}

/** "Edit" and "Delete", and the question before a delete. */
function EventActions({ event, onEdit, onGone, onMoved, t }) {
  const [asking, setAsking] = useState(false)
  const [sending, setSending] = useState(false)
  const [refusal, setRefusal] = useState(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  const remove = async () => {
    setSending(true)
    setRefusal(null)
    try {
      await deleteCalendarEvent({ book: event.book, id: event.id, etag: event.etag })
      calendarWritten()
      if (alive.current) onGone()
    } catch (error) {
      const newer = error.code === 'calendar_event_changed' ? error.params?.event : null
      if (newer || error.code === 'calendar_event_gone') calendarWritten()
      if (newer) {
        setAsking(false)
        onMoved(newer)
      } else setRefusal({ code: error.code, field: error.params?.field })
    } finally {
      setSending(false)
    }
  }

  const declined = event.rooms.some((room) => room.state === 'declined')
  return (
    <>
      {declined && !asking && <p className="deck-event-note deck-event-warn">{t('deck.event_room_pick_again')}</p>}
      {asking && (
        <>
          <p className="deck-event-note" data-testid="deck-event-delete-question">{t('deck.event_delete_question')}</p>
          {event.guest_count > 0 && <p className="deck-event-note deck-event-warn" data-testid="deck-event-guests">{t('deck.event_guests_told', { count: event.guest_count })}</p>}
        </>
      )}
      {refusal && <p className="deck-event-note deck-event-warn" role="alert" data-testid="deck-event-refused">{refusalText(refusal, t)}</p>}
      <div className="deck-event-buttons">
        {asking ? (
          <>
            <button type="button" className="deck-choice" disabled={sending} onClick={() => setAsking(false)} data-testid="deck-event-delete-back">{t('common.cancel')}</button>
            <button type="button" className="deck-choice deck-event-danger" disabled={sending} onClick={remove} data-testid="deck-event-delete-yes">{t(sending ? 'deck.event_sending' : 'deck.event_delete_yes')}</button>
          </>
        ) : (
          <>
            <button type="button" className="deck-choice" onClick={() => setAsking(true)} data-testid="deck-event-delete">{t('deck.event_delete')}</button>
            <button type="button" className="deck-choice deck-event-primary" onClick={onEdit} data-testid="deck-event-edit">{t('deck.event_edit')}</button>
          </>
        )}
      </div>
    </>
  )
}

/**
 * @param {{ event: Parameters<typeof eventFields>[0], initial?: import('./calendarApi.js').CalendarEvent | null }} props
 *   `event` is the event as the list gave it; `initial` is the event as a write just answered it
 */
export default function EventSheet({ event, initial = null }) {
  const t = useT()
  const { writable } = useSyncExternalStore(subscribe, getSnapshot)
  const canWrite = writable.includes(event.book)
  const [editing, setEditing] = useState(false)
  const [moved, setMoved] = useState(false)
  const { live, code, adopt } = useLiveEvent({ book: event.book, id: event.id, enabled: canWrite, paused: editing, initial })
  const done = (fresh) => {
    adopt(fresh)
    setEditing(false)
  }

  if (editing) return <EventEdit event={live} onDone={done} onCancel={() => setEditing(false)} t={t} />

  const shown = shownEvent(event, live)
  const title = shown.title || t('deck.week_no_title')
  const fields = eventFields(shown, { t, bookName: (book) => labelOr(t, `deck.book_${book}`, book), live })
  const head = (
    <>
      <span className="deck-sheet-event-dot" style={event.color ? { background: event.color } : undefined} aria-hidden="true" />
      <strong className="deck-sheet-title" data-testid="deck-sheet-title">{title}</strong>
      <span className="deck-sheet-state">{t('deck.sheet_event')}</span>
    </>
  )
  const unread = canWrite && !live && code && !NOTHING_TO_CHANGE.has(code)
  const editable = canWrite && live?.editable
  const foot = (unread || editable) && (
    <div className="deck-event-foot">
      {unread && <p className="deck-event-note" data-testid="deck-event-unread">{t('deck.event_unread')}</p>}
      {moved && <p className="deck-event-note deck-event-warn" role="alert" data-testid="deck-event-moved">{t('deck.event_not_deleted')}</p>}
      {editable && (
        <EventActions
          event={live} t={t} onGone={closeSheet}
          onEdit={() => {
            setMoved(false)
            setEditing(true)
          }}
          onMoved={(newer) => {
            adopt(newer)
            setMoved(true)
          }}
        />
      )}
    </div>
  )
  return (
    <SheetFrame title={title} head={head} foot={foot || null} t={t}>
      <SheetFields fields={fields} t={t} />
    </SheetFrame>
  )
}
