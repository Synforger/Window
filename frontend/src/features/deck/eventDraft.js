// What the sheet that writes an event of a calendar holds in its fields (the draft), and what is worked out from it: its first values, whether it can be sent, what is sent for
// a new event and for a change, and how what was typed stands against a newer version of Google's. No screen, no request. Called by `useEventEditor.js`, `EventForm.jsx`,
// `EventConflict.jsx` and `useLiveEvent.js`.

/** @typedef {{ title: string, allDay: boolean, startDay: string, startTime: string, endDay: string, endTime: string, location: string, description: string,
 *   room: string, typingRoom: boolean, meet: boolean, length?: number | null }} EventDraft days are `YYYY-MM-DD` and times `HH:MM` of the device; `endDay` of a whole-day event is its last day;
 *   `room` is the address of the meeting room ('' for none), `typingRoom` that the address is being typed rather than picked; `length` is how long the event was kept when
 *   the start was last moved (not sent) */

const HALF_HOUR_MS = 30 * 60_000
const HOUR_MS = 60 * 60_000
const DAY_MS = 24 * HOUR_MS
// The hours a whole-day event takes when its "whole day" is taken off.
const DAY_START = '09:00'
const DAY_END = '10:00'
const ADDRESS = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

const pad = (value) => String(value).padStart(2, '0')
const dayText = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
const timeText = (date) => `${pad(date.getHours())}:${pad(date.getMinutes())}`

/** The day `count` days after `day` (both `YYYY-MM-DD`), counted by the calendar and not by the clock. */
function addDays(day, count) {
  const [year, month, date] = day.split('-').map(Number)
  return dayText(new Date(year, month - 1, date + count))
}

/** A time of the device with the offset it has on that day, as Deck takes it. */
function offsetTime(day, time) {
  const minutes = -new Date(`${day}T${time}`).getTimezoneOffset()
  const size = Math.abs(minutes)
  return `${day}T${time}:00${minutes < 0 ? '-' : '+'}${pad(Math.floor(size / 60))}:${pad(size % 60)}`
}

/** A new id of an event: 32 hexadecimal letters. */
export const newEventId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => pad(byte.toString(16))).join('')

/** The first values of a new event: from the next half hour after `now`, for one hour. @returns {EventDraft} */
export function newDraft(now) {
  const start = new Date(Math.floor(now.getTime() / HALF_HOUR_MS) * HALF_HOUR_MS + HALF_HOUR_MS)
  const end = new Date(start.getTime() + HOUR_MS)
  return {
    title: '', allDay: false, startDay: dayText(start), startTime: timeText(start), endDay: dayText(end), endTime: timeText(end),
    location: '', description: '', room: '', typingRoom: false, meet: false,
  }
}

/** The room the form starts on: the first that has not declined, else the first. */
export const currentRoom = (event) => event.rooms.find((room) => room.state !== 'declined') ?? event.rooms[0] ?? null

/**
 * The fields of an event as Google has it.
 * @param {import('./calendarApi.js').CalendarEvent} event
 * @returns {EventDraft}
 */
export function draftOf(event) {
  const times = event.all_day
    ? { startDay: event.start, startTime: DAY_START, endDay: addDays(event.end, -1), endTime: DAY_END }
    : { startDay: dayText(new Date(event.start)), startTime: timeText(new Date(event.start)), endDay: dayText(new Date(event.end)), endTime: timeText(new Date(event.end)) }
  return {
    ...times, title: event.title ?? '', allDay: event.all_day, location: event.location ?? '', description: (event.description ?? '').replace(/\r\n/g, '\n'),
    room: currentRoom(event)?.email ?? '', typingRoom: false, meet: event.meeting.state === 'making' || event.meeting.state === 'ready',
  }
}

/** The start and the end as they are sent: days for a whole-day event (the end is the day after the last), else times with their offset. */
export function timesOf(draft) {
  if (draft.allDay) return { start: draft.startDay, end: addDays(draft.endDay, 1), all_day: true }
  return { start: offsetTime(draft.startDay, draft.startTime), end: offsetTime(draft.endDay, draft.endTime), all_day: false }
}

const isTimed = (draft) => Boolean(draft.startDay && draft.endDay && (draft.allDay || (draft.startTime && draft.endTime)))

/** Whether the end is before the start (a whole-day event may start and end on one day). */
export function endsBeforeStart(draft) {
  if (!isTimed(draft)) return false
  if (draft.allDay) return draft.endDay < draft.startDay
  return `${draft.endDay}T${draft.endTime}` < `${draft.startDay}T${draft.startTime}`
}

export const isSendable = (draft) => isTimed(draft) && !endsBeforeStart(draft) && (!draft.typingRoom || ADDRESS.test(draft.room.trim()))

// A year still being typed into a date field (`0002`, `0020`, …) is not a day to count from.
const isCountable = (draft) => isTimed(draft) && draft.startDay >= '1970' && draft.endDay >= '1970'
const instant = (draft, day, time) => new Date(`${day}T${draft.allDay ? '00:00' : time}`).getTime()

/** `draft` with a new start, the end moved along so that the event stays as long as it was. */
export function withStart(draft, start) {
  const kept = isCountable(draft) && !endsBeforeStart(draft) ? instant(draft, draft.endDay, draft.endTime) - instant(draft, draft.startDay, draft.startTime) : null
  const length = draft.length ?? kept
  const next = { ...draft, ...start, length }
  if (length === null || !next.startDay || next.startDay < '1970' || (!next.allDay && !next.startTime)) return next
  if (next.allDay) return { ...next, endDay: addDays(next.startDay, Math.round(length / DAY_MS)) }
  const end = new Date(instant(next, next.startDay, next.startTime) + length)
  return { ...next, endDay: dayText(end), endTime: timeText(end) }
}

/** `draft` with a new end, or with "whole day" put on or off: the length is taken anew from what it then holds. */
export const withEnd = (draft, change) => ({ ...draft, ...change, length: null })

/** The body of a new event (without its id and book): a field with nothing in it is left out. */
export function createBody(draft) {
  const room = draft.room.trim()
  return {
    title: draft.title.trim(), ...timesOf(draft),
    ...(draft.location ? { location: draft.location } : {}), ...(draft.description ? { description: draft.description } : {}),
    ...(room ? { room } : {}), ...(draft.meet ? { meet: true } : {}),
  }
}

/** The fields of `draft` that differ from `base`, in the form a change is sent. A change of "whole day" changes the form of the start and the end, so both go with it. */
export function changesOf(base, draft) {
  const [was, now] = [timesOf(base), timesOf(draft)]
  const changes = now.all_day !== was.all_day ? { ...now } : {}
  if (now.start !== was.start) changes.start = now.start
  if (now.end !== was.end) changes.end = now.end
  if (draft.title.trim() !== base.title.trim()) changes.title = draft.title.trim()
  if (draft.location !== base.location) changes.location = draft.location
  if (draft.description !== base.description) changes.description = draft.description
  if (draft.room.trim() !== base.room) changes.room = draft.room.trim() || null
  if (draft.meet !== base.meet) changes.meet = draft.meet
  return changes
}

/** What was typed, put on a newer version: each field changed from `base` keeps what was typed, every other takes the newer one. */
export function rebased(base, mine, theirs) {
  const next = { ...theirs }
  const take = (...names) => names.forEach((name) => { next[name] = mine[name] })
  const changed = changesOf(base, mine)
  if ('all_day' in changed) take('allDay', 'startDay', 'startTime', 'endDay', 'endTime')
  else {
    if ('start' in changed) take('startDay', 'startTime')
    if ('end' in changed) take('endDay', 'endTime')
  }
  if ('title' in changed) take('title')
  if ('location' in changed) take('location')
  if ('description' in changed) take('description')
  if ('room' in changed) take('room', 'typingRoom')
  if ('meet' in changed) take('meet')
  return next
}

const COMPARED = ['title', 'when', 'location', 'description', 'room', 'meet']
const valueOf = (draft, key) => (key === 'when' ? timesOf(draft) : draft[key])
const isSame = (a, b) => JSON.stringify(a) === JSON.stringify(b)

/**
 * The fields to show when Google's version moved under the form: those typed and those Google changed since `base`.
 * @returns {{ key: string, theirs: unknown, mine: unknown }[]} `mine` is null for a field nothing was typed into
 */
export function conflictRows(base, mine, theirs) {
  return COMPARED.flatMap((key) => {
    const [was, own, now] = [valueOf(base, key), valueOf(mine, key), valueOf(theirs, key)]
    const isTyped = !isSame(own, was)
    return isTyped || !isSame(now, was) ? [{ key, theirs: now, mine: isTyped ? own : null }] : []
  })
}

/** Whether Google still has something to decide: a room that has not answered, or a meeting that is being made. */
export const isWaiting = (event) => event.meeting.state === 'making' || event.rooms.some((room) => room.state === 'asked')
