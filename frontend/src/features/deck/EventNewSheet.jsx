// The sheet that makes a new event in a calendar. Once it is made, the sheet of the event takes its place, so that the answer of a room and the address of a meeting can be
// seen coming in. Used by `DeckSheet.jsx`.

import { useSyncExternalStore } from 'react'
import { useT } from '../../i18n/t.js'
import { getSnapshot, subscribe } from './calendarWriteState.js'
import { shownEvent } from './eventFields.js'
import EventWriteSheet from './EventWriteSheet.jsx'
import { closeSheet, openEventSheet } from './sheetState.js'
import { useEventEditor } from './useEventEditor.js'

export default function EventNewSheet() {
  const t = useT()
  const { writable } = useSyncExternalStore(subscribe, getSnapshot)
  const editor = useEventEditor({
    books: writable,
    onSaved: (made) => openEventSheet(shownEvent({ id: made.id, book: made.book, color: null }, made), made),
  })
  return <EventWriteSheet editor={editor} heading={t('deck.event_new_heading')} books={writable} onCancel={closeSheet} t={t} />
}
