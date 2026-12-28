// What the views of the calendar and the sheets tell each other about writing: the books whose calendar can be written (`can_write` of the last read, `useWeekEvents.js`),
// and a count that goes up after a write, on which the views read their events again. Held in memory only.

import { createStore } from '../../state/_store.js'

const store = createStore({ writable: [], revision: 0 }, { name: 'deck-calendar-write' })

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

/** @param {string[]} books the books that can be written, as the last read of the calendars said */
export function setWritableBooks(books) {
  const was = store.getSnapshot().writable
  if (was.length === books.length && was.every((book, at) => book === books[at])) return
  store.setState({ ...store.getSnapshot(), writable: books })
}

/** Something was written into a calendar: what is shown of the events is read again. */
export const calendarWritten = () => store.setState({ ...store.getSnapshot(), revision: store.getSnapshot().revision + 1 })

export const resetCalendarWrite = () => store.setState({ writable: [], revision: 0 })
