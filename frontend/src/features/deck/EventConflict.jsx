// What is shown when Google's version of an event moved under the form: nothing was written, and field by field, what Google has now beside what was typed. The buttons that
// choose between the two stand in the foot of the sheet (`EventWriteSheet.jsx`, which draws this).

import { conflictRows, draftOf } from './eventDraft.js'
import { whenText } from './eventFields.js'

/** A value of a field of the draft as the text it is read as. */
function textOf(key, value, rooms, t) {
  if (key === 'when') return whenText(value)
  if (key === 'meet') return t(value ? 'deck.sheet_yes' : 'deck.sheet_no')
  if (key === 'room') return value ? rooms.find((room) => room.email === value)?.name || value : t('deck.event_room_none')
  return value || t('deck.proposal_none')
}

/** @param {{ editor: ReturnType<import('./useEventEditor.js').useEventEditor>, t: Function }} props */
export default function EventConflict({ editor, t }) {
  const { base, draft, seen, theirs } = editor
  const rows = conflictRows(base, draft, draftOf(theirs))
  const rooms = [...theirs.rooms, ...(seen?.rooms ?? [])]
  return (
    <div className="deck-event-conflict" data-testid="deck-event-conflict">
      <p className="deck-event-warn" role="alert">{t('deck.event_changed_there')}</p>
      {rows.length === 0 && <p className="deck-event-note">{t('deck.event_changed_unshown')}</p>}
      {rows.map(({ key, theirs: now, mine }) => (
        <section key={key} className="deck-event-differs" data-testid="deck-event-differs" data-field={key}>
          <h3>{t(`deck.event_field_${key}`)}</h3>
          <dl>
            <dt>{t('deck.event_theirs')}</dt>
            <dd data-testid="deck-event-theirs">{textOf(key, now, rooms, t)}</dd>
            <dt>{t('deck.event_mine')}</dt>
            <dd data-testid="deck-event-mine">{mine === null ? <span className="deck-sheet-none">{t('deck.event_not_typed')}</span> : textOf(key, mine, rooms, t)}</dd>
          </dl>
        </section>
      ))}
    </div>
  )
}
