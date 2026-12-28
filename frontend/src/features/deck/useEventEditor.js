// What the form that writes an event holds and does: its fields, the send (a new event, or the changed fields of one that was read), why a send was refused, and the newer
// version Google answered when the event had moved under the form. Called by `EventNewSheet.jsx` and `EventSheet.jsx`, which draw it with `EventForm.jsx`.

import { useEffect, useRef, useState } from 'react'
import { patchCalendarEvent, postCalendarEvent } from './calendarApi.js'
import { calendarWritten } from './calendarWriteState.js'
import { changesOf, createBody, draftOf, isSendable, newDraft, newEventId, rebased } from './eventDraft.js'

/**
 * @param {{ event?: import('./calendarApi.js').CalendarEvent | null, books?: string[], onSaved: (event: import('./calendarApi.js').CalendarEvent) => void }} props
 *   `event` is the event to change (none for a new one); `books` are the books a new one can be made in; `onSaved` is given the event as it stands after the write
 */
export function useEventEditor({ event = null, books = [], onSaved }) {
  // The id of a new event is chosen once for the form, so that sending it again makes no second event.
  const [newId] = useState(newEventId)
  const [first] = useState(() => (event ? draftOf(event) : newDraft(new Date())))
  const [base, setBase] = useState(first)
  const [draft, setDraft] = useState(first)
  // The version the form stands on.
  const [seen, setSeen] = useState(event)
  const [book, setBook] = useState(event?.book ?? books[0])
  const [sending, setSending] = useState(false)
  const [refusal, setRefusal] = useState(null)
  const [theirs, setTheirs] = useState(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  const changes = seen ? changesOf(base, draft) : null
  const canSend = !sending && isSendable(draft) && (seen ? Object.keys(changes).length > 0 : Boolean(draft.title.trim() && book))

  const send = async (write) => {
    setSending(true)
    setRefusal(null)
    try {
      const body = await write()
      calendarWritten()
      if (alive.current) onSaved(body.event)
    } catch (error) {
      const newer = error.code === 'calendar_event_changed' ? error.params?.event : null
      // The list is behind Google when the event moved or went away.
      if (newer || error.code === 'calendar_event_gone') calendarWritten()
      if (newer) setTheirs(newer)
      else setRefusal({ code: error.code, field: error.params?.field })
    } finally {
      setSending(false)
    }
  }

  const patch = (version, fields) => send(() => patchCalendarEvent({ book: version.book, id: version.id, etag: version.etag, changes: fields }))

  const save = () => {
    if (!canSend) return
    if (seen) patch(seen, changes)
    else send(() => postCalendarEvent({ book, id: newId, ...createBody(draft) }))
  }

  /** Write what was typed over the newer version: the fields typed into are sent with its `etag`, the others stay as Google has them. */
  const writeMine = () => {
    const newer = draftOf(theirs)
    const next = rebased(base, draft, newer)
    const fields = changesOf(newer, next)
    setBase(newer)
    setDraft(next)
    setSeen(theirs)
    setTheirs(null)
    if (Object.keys(fields).length === 0) onSaved(theirs)
    else patch(theirs, fields)
  }

  const chooseBook = (name) => {
    setBook(name)
    // A room is one of the rooms of a book.
    setDraft((was) => ({ ...was, room: '', typingRoom: false }))
  }

  return { draft, setDraft, base, seen, book, chooseBook, sending, refusal, theirs, canSend, save, writeMine }
}
