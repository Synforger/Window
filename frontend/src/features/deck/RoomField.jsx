// The meeting room of the form of an event: none, one of the rooms the book has had (and the ones on the event), or an address typed in; under it, how the room on the
// event has answered. Called by `EventForm.jsx`.

import { useEffect, useState } from 'react'
import { fetchCalendarRooms } from './calendarApi.js'

const TYPED = 'typed'
const NONE_READ = { book: null, rooms: [], failed: false }

/** The rooms of a book, read when the form opens and when the book changes. */
function useRooms(book) {
  const [read, setRead] = useState(NONE_READ)
  useEffect(() => {
    const abort = new AbortController()
    fetchCalendarRooms(book, abort.signal).then(
      (body) => { if (!abort.signal.aborted) setRead({ book, rooms: body.rooms, failed: false }) },
      () => { if (!abort.signal.aborted) setRead({ book, rooms: [], failed: true }) },
    )
    return () => abort.abort()
  }, [book])
  return read.book === book ? read : NONE_READ
}

/**
 * @param {{ book: string, draft: import('./eventDraft.js').EventDraft, onChange: (change: object) => void,
 *   eventRooms: import('./calendarApi.js').CalendarEvent['rooms'], t: Function }} props `eventRooms` are the rooms on the event that is changed (none for a new one)
 */
export default function RoomField({ book, draft, onChange, eventRooms, t }) {
  const { rooms, failed } = useRooms(book)
  const listed = new Map([...eventRooms, ...rooms].map((room) => [room.email, room.name || room.email]))
  if (draft.room && !draft.typingRoom && !listed.has(draft.room)) listed.set(draft.room, draft.room)
  const answerOf = (email) => eventRooms.find((room) => room.email === email)?.state
  const answer = draft.typingRoom ? undefined : answerOf(draft.room)
  const pick = (value) => onChange(value === TYPED ? { typingRoom: true, room: '' } : { typingRoom: false, room: value })
  return (
    <>
      <label className="deck-event-field">
        <span>{t('deck.event_field_room')}</span>
        <select value={draft.typingRoom ? TYPED : draft.room} onChange={(event) => pick(event.target.value)} data-testid="deck-event-room">
          <option value="">{t('deck.event_room_none')}</option>
          {[...listed].map(([email, name]) => (
            <option key={email} value={email}>{answerOf(email) === 'declined' ? `${name} (${t('deck.event_room_declined')})` : name}</option>
          ))}
          <option value={TYPED}>{t('deck.event_room_type')}</option>
        </select>
      </label>
      {draft.typingRoom && (
        <input
          type="email" className="deck-event-input" value={draft.room} autoCapitalize="none" autoCorrect="off"
          aria-label={t('deck.event_room_address')} placeholder={t('deck.event_room_address')}
          onChange={(event) => onChange({ room: event.target.value })} data-testid="deck-event-room-address"
        />
      )}
      {answer && <p className={`deck-event-note${answer === 'declined' ? ' deck-event-warn' : ''}`} data-testid="deck-event-room-answer">{t(`deck.event_room_${answer}`)}</p>}
      {eventRooms.length > 1 && <p className="deck-event-note">{t('deck.event_rooms_one', { count: eventRooms.length })}</p>}
      {failed && <p className="deck-event-note">{t('deck.event_rooms_unread')}</p>}
    </>
  )
}
