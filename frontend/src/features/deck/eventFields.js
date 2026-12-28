// The fields of the sheet of an event of a calendar: everything `GET /deck/operator/calendar` gives of it (title, when, whole day or not, the place, the description,
// the address that joins its meeting, the guests, the organizer, the attachments, the calendar it is in, the address of its page in the calendar, the book it is of and its
// colour, its id), what a person reads above what is for the machine. A field the calendar gave nothing for is an empty one, which the sheet says "none" for. An event that was
// read from Google as it is now (of a calendar that can be written) is shown with what that read says, and with its meeting rooms and how each answered. No screen, no
// request. Used by `EventSheet.jsx`, `EventNewSheet.jsx` and `EventConflict.jsx`.

const DAY_MS = 86_400_000
const pad = (value) => String(value).padStart(2, '0')
// A day is written without its year for this year, as the sheet of a row writes a time (`recordLines.js`).
const dayOf = (time, now) => `${time.getFullYear() === now.getFullYear() ? '' : `${time.getFullYear()}/`}${time.getMonth() + 1}/${time.getDate()}`
const clockOf = (time) => `${pad(time.getHours())}:${pad(time.getMinutes())}`

/** A date `YYYY-MM-DD` as a day of the device's time (midnight). */
const dateOnly = (text) => {
  const [year, month, day] = text.split('-').map(Number)
  return new Date(year, month - 1, day)
}

/**
 * When an event is, as one line: a whole day or days as dates (the end a calendar gives is the day after the last, which is taken back here), else the day and the
 * start, and the end (with its day when it is another day).
 * @param {{ start: string, end: string, all_day: boolean }} event
 */
export function whenText({ start, end, all_day: isAllDay }, now = new Date()) {
  if (isAllDay) {
    const first = dateOnly(start)
    const last = new Date(dateOnly(end).getTime() - DAY_MS)
    return last > first ? `${dayOf(first, now)} – ${dayOf(last, now)}` : dayOf(first, now)
  }
  const from = new Date(start)
  const to = new Date(end)
  if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return `${start} – ${end}`
  const [first, last] = [dayOf(from, now), dayOf(to, now)]
  return first === last ? `${first} ${clockOf(from)} – ${clockOf(to)}` : `${first} ${clockOf(from)} – ${last} ${clockOf(to)}`
}

const WEB_ADDRESS = /^https:\/\//
// The answers to an invitation the sheet has a word for; "needs action" (no answer yet) and any other word are left unsaid.
const GUEST_ANSWERS = new Set(['accepted', 'declined', 'tentative'])

/** One guest as a line: the name (the address when the calendar shows no name), then the answer to the invitation when it is one the sheet has a word for. */
export function guestLine({ name, email, response }, t) {
  const who = name || email || ''
  const answer = GUEST_ANSWERS.has(response) ? t(`deck.sheet_guest_${response}`) : ''
  return answer ? `${who} (${answer})` : who
}

/** A link line to `address` worded `text`, only when `address` is a web address. */
const linkLines = (address, text) => (address && WEB_ADDRESS.test(address) ? [{ text, href: address }] : [])

/**
 * The event of the list with what a read of it from Google (`live`, null while there is none) says in its place.
 * @param {object} event as the list gave it
 * @param {import('./calendarApi.js').CalendarEvent | null} live
 */
export function shownEvent(event, live) {
  if (!live) return event
  const { title, start, end, all_day, location, description, meeting } = live
  return { ...event, title, start, end, all_day, location, description, html_link: live.html_link || event.html_link, meeting_url: meeting.url }
}

/** The line where the address of a meeting stands: the link, or how the meeting that is being made stands. */
function meetingLines(address, live, t) {
  const state = live?.meeting.state
  if (state === 'making' || state === 'failed') return [t(`deck.event_meet_${state}`)]
  return linkLines(address, t('deck.sheet_event_join'))
}

/**
 * @param {{ id: string, book?: string, color: string | null, title: string, start: string, end: string, all_day: boolean,
 *   location?: string | null, description?: string | null, guests?: { name: string | null, email: string | null, response: string | null }[],
 *   calendar_name?: string | null, html_link?: string | null, organizer?: { name: string | null, email: string | null } | null, meeting_url?: string | null,
 *   attachments?: { title: string, url: string }[] }} event
 * @param {{ t: Function, bookName: (book: string) => string, live?: import('./calendarApi.js').CalendarEvent | null }} words
 * @returns {import('./sheetFields.js').SheetField[]}
 */
export function eventFields(event, { t, bookName, live = null }) {
  return [
    { key: 'event_title', lines: event.title ? [event.title] : [] },
    { key: 'event_when', lines: [whenText(event)] },
    { key: 'event_all_day', lines: [t(event.all_day ? 'deck.sheet_yes' : 'deck.sheet_no')] },
    { key: 'event_location', lines: event.location ? [event.location] : [] },
    ...(live ? [{ key: 'event_rooms', lines: live.rooms.map((room) => `${room.name || room.email} — ${t(`deck.event_room_${room.state}`)}`) }] : []),
    { key: 'event_meeting', lines: meetingLines(event.meeting_url, live, t) },
    { key: 'event_description', lines: event.description ? event.description.split('\n') : [], scroll: true },
    { key: 'event_guests', lines: (event.guests ?? []).map((guest) => guestLine(guest, t)).filter(Boolean), scroll: true },
    { key: 'event_organizer', lines: event.organizer && (event.organizer.name || event.organizer.email) ? [event.organizer.name || event.organizer.email] : [] },
    { key: 'event_attachments', lines: (event.attachments ?? []).flatMap((item) => linkLines(item.url, item.title || item.url)), scroll: true },
    { key: 'event_calendar_name', lines: event.calendar_name ? [event.calendar_name] : [] },
    { key: 'event_link', lines: linkLines(event.html_link, t('deck.sheet_event_open')) },
    { key: 'event_book', lines: event.book ? [bookName(event.book)] : [] },
    { key: 'event_color', lines: event.color ? [event.color] : [] },
    { key: 'event_id', lines: event.id ? [event.id] : [] },
  ]
}
