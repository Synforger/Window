// The fields of the form that writes an event: the book (a new event, when several can be written), the title, the start and the end, whole day, the place, the description,
// the meeting room and the meeting. Drawn inside the sheet by `EventWriteSheet.jsx`.

import { endsBeforeStart, withEnd, withStart } from './eventDraft.js'
import { labelOr } from './labelOr.js'
import RoomField from './RoomField.jsx'

/** A day, and a time when the event has one. */
function When({ name, day, time, onDay, onTime, t }) {
  const label = t(`deck.event_field_${name}`)
  return (
    <div className="deck-event-field" role="group" aria-label={label}>
      <span>{label}</span>
      <div className="deck-event-when">
        <input type="date" value={day} aria-label={label} onChange={(event) => onDay(event.target.value)} data-testid={`deck-event-${name}-day`} />
        {onTime && <input type="time" value={time} aria-label={label} onChange={(event) => onTime(event.target.value)} data-testid={`deck-event-${name}-time`} />}
      </div>
    </div>
  )
}

/** @param {{ editor: ReturnType<import('./useEventEditor.js').useEventEditor>, books: string[], t: Function }} props */
export default function EventForm({ editor, books, t }) {
  const { draft, setDraft, base, seen, book, chooseBook, sending } = editor
  const change = (fields) => setDraft((was) => ({ ...was, ...fields }))
  const moveStart = (fields) => setDraft((was) => withStart(was, fields))
  const moveEnd = (fields) => setDraft((was) => withEnd(was, fields))
  const losesFormat = seen?.description_has_format && draft.description !== base.description
  const meeting = seen?.meeting.state
  return (
    <fieldset className="deck-event-form" disabled={sending} data-testid="deck-event-form">
      {!seen && books.length > 1 && (
        <label className="deck-event-field">
          <span>{t('deck.event_field_book')}</span>
          <select value={book} onChange={(event) => chooseBook(event.target.value)} data-testid="deck-event-book">
            {books.map((name) => <option key={name} value={name}>{labelOr(t, `deck.book_${name}`, name)}</option>)}
          </select>
        </label>
      )}
      <label className="deck-event-field">
        <span>{t('deck.event_field_title')}</span>
        <input type="text" value={draft.title} onChange={(event) => change({ title: event.target.value })} data-testid="deck-event-title" />
      </label>
      <label className="deck-event-check">
        <input type="checkbox" checked={draft.allDay} onChange={(event) => moveEnd({ allDay: event.target.checked })} data-testid="deck-event-all-day" />
        <span>{t('deck.event_field_all_day')}</span>
      </label>
      <When
        name="start" day={draft.startDay} time={draft.startTime} t={t}
        onDay={(startDay) => moveStart({ startDay })} onTime={draft.allDay ? null : (startTime) => moveStart({ startTime })}
      />
      <When
        name="end" day={draft.endDay} time={draft.endTime} t={t}
        onDay={(endDay) => moveEnd({ endDay })} onTime={draft.allDay ? null : (endTime) => moveEnd({ endTime })}
      />
      {endsBeforeStart(draft) && <p className="deck-event-note deck-event-warn" role="alert" data-testid="deck-event-backwards">{t('deck.event_ends_before_start')}</p>}
      <label className="deck-event-field">
        <span>{t('deck.event_field_location')}</span>
        <input type="text" value={draft.location} onChange={(event) => change({ location: event.target.value })} data-testid="deck-event-location" />
      </label>
      <label className="deck-event-field">
        <span>{t('deck.event_field_description')}</span>
        <textarea rows={5} value={draft.description} onChange={(event) => change({ description: event.target.value })} data-testid="deck-event-description" />
      </label>
      {losesFormat && <p className="deck-event-note deck-event-warn" data-testid="deck-event-format">{t('deck.event_format_lost')}</p>}
      <RoomField book={book} draft={draft} onChange={change} eventRooms={seen?.rooms ?? []} t={t} />
      <label className="deck-event-check">
        <input type="checkbox" checked={draft.meet} onChange={(event) => change({ meet: event.target.checked })} data-testid="deck-event-meet" />
        <span>{t('deck.event_field_meet')}</span>
      </label>
      {(meeting === 'making' || meeting === 'failed') && <p className="deck-event-note">{t(`deck.event_meet_${meeting}`)}</p>}
    </fieldset>
  )
}
