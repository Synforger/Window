// The doors of the operator's side that write into a calendar (`/deck/operator/calendar/*`): read one event, make it, change it, take it away, and list the meeting
// rooms a book has used. A failure is thrown as `DeckApiError` (`deckApi.js`). Called by the sheet of an event and the sheet of a new one.

import { call, postJson } from './deckApi.js'

/**
 * @typedef {{ email: string, name: string | null }} CalendarRoom
 * @typedef {{ id: string, etag: string, book: string, title: string, start: string, end: string, all_day: boolean, location: string | null, description: string | null,
 *   description_has_format: boolean, editable: boolean, why_not: 'not_organizer' | 'recurring' | 'kind' | null, guest_count: number,
 *   rooms: (CalendarRoom & { state: 'asked' | 'accepted' | 'declined' })[], meeting: { state: 'none' | 'making' | 'ready' | 'failed', url: string | null },
 *   html_link: string | null }} CalendarEvent an event as Google has it now
 */

// The backend asks Google before it answers, so these get longer than the usual request.
const TIMEOUT_MS = 30_000

const EVENTS = '/deck/operator/calendar/events'
const eventPath = (book, id) => `${EVENTS}/${encodeURIComponent(book)}/${encodeURIComponent(id)}`

const withBody = (method, body) => ({ ...postJson(body), method, timeoutMs: TIMEOUT_MS })

/** @returns {Promise<{ event: CalendarEvent }>} */
export function fetchCalendarEvent({ book, id }, signal) {
  return call(eventPath(book, id), { signal, timeoutMs: TIMEOUT_MS, retry: 0, waitsWhileAway: true, cache: 'no-store' })
}

/**
 * Make an event. `id` is chosen by the screen, so that sending it again makes no second event.
 * @param {{ book: string, id: string, title: string, start: string, end: string, all_day: boolean, location?: string, description?: string, room?: string, meet?: boolean }} body
 * @returns {Promise<{ event: CalendarEvent }>}
 */
export function postCalendarEvent(body) {
  return call(EVENTS, withBody('POST', body))
}

/**
 * Change the fields named, of the version `etag` the screen read. A version that is no longer Google's is `DeckApiError('calendar_event_changed')` with the new one in `params.event`.
 * @returns {Promise<{ event: CalendarEvent }>}
 */
export function patchCalendarEvent({ book, id, etag, changes }) {
  return call(eventPath(book, id), withBody('PATCH', { etag, ...changes }))
}

/** @returns {Promise<{ ok: boolean }>} */
export function deleteCalendarEvent({ book, id, etag }) {
  return call(`${eventPath(book, id)}?etag=${encodeURIComponent(etag)}`, { method: 'DELETE', timeoutMs: TIMEOUT_MS })
}

/** @returns {Promise<{ rooms: CalendarRoom[] }>} the rooms the events of a book have had, the one used last first */
export function fetchCalendarRooms(book, signal) {
  return call(`/deck/operator/calendar/rooms?book=${encodeURIComponent(book)}`, { signal, timeoutMs: TIMEOUT_MS })
}
