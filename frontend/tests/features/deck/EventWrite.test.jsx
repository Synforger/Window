// @vitest-environment jsdom
//
// Writing into a calendar from the screen: the button of a new event in the bar of the calendar seat, the form that makes and changes an event, and the sheet of an event of
// a calendar that can be written (what it offers, what it asks before a delete, how it reads again while Google has something to decide, and the choice when Google's
// version moved under the form). The doors of the backend are stood in for.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchCalendar: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
const doors = vi.hoisted(() => ({ fetchCalendarEvent: vi.fn(), postCalendarEvent: vi.fn(), patchCalendarEvent: vi.fn(), deleteCalendarEvent: vi.fn(), fetchCalendarRooms: vi.fn() }))
vi.mock('../../../src/features/deck/calendarApi.js', () => doors)
vi.mock('../../../src/features/deck/WeekGrid.jsx', () => ({ default: () => <div data-testid="deck-week-grid" /> }))

import CalendarSeat from '../../../src/features/deck/CalendarSeat.jsx'
import DeckSheet from '../../../src/features/deck/DeckSheet.jsx'
import { DeckApiError } from '../../../src/features/deck/deckApi.js'
import { resetBoard } from '../../../src/features/deck/boardState.js'
import { resetCalendarWrite } from '../../../src/features/deck/calendarWriteState.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { closeSheet, openEventSheet } from '../../../src/features/deck/sheetState.js'
import { setLang } from '../../../src/state/locale.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'

const LISTED = { id: 'e1', book: 'company', color: null, title: 'Planning', start: '2027-01-05T10:00:00+09:00', end: '2027-01-05T11:00:00+09:00', all_day: false, location: 'Desk' }
const ROOM = { email: 'blue@resource.calendar.google.com', name: 'Blue room' }
const OTHER_ROOM = { email: 'green@resource.calendar.google.com', name: 'Green room' }

/** The event as Google has it, as the doors give it. */
const event = (over = {}) => ({
  id: 'e1', etag: 'v1', book: 'company', title: 'Planning', start: LISTED.start, end: LISTED.end, all_day: false, location: 'Desk', description: 'Agenda',
  description_has_format: false, editable: true, why_not: null, guest_count: 0, rooms: [], meeting: { state: 'none', url: null }, html_link: null, ...over,
})

const calendar = (writable) => ({
  events: [LISTED], unread_calendars: 0,
  books: ['company', 'personal'].map((book) => ({ book, unread_calendars: 0, error: null, can_write: writable.includes(book) })),
})

const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(0) })
const wait = (ms) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
const press = async (testId) => {
  fireEvent.click(screen.getByTestId(testId))
  await settle()
}
const type = (testId, value) => fireEvent.change(screen.getByTestId(testId), { target: { value } })
const has = (testId) => screen.queryByTestId(testId) !== null
const textOf = (testId) => screen.getByTestId(testId).textContent
const fieldText = (key) => document.querySelector(`[data-field="${key}"] dd`)?.textContent

/** The calendar seat and the sheet over it, with `writable` as the books that can be written. */
async function show({ writable = ['company'] } = {}) {
  api.fetchCalendar.mockResolvedValue(calendar(writable))
  render(<><CalendarSeat /><DeckSheet /></>)
  await settle()
}

async function openListed(fresh = event(), options) {
  doors.fetchCalendarEvent.mockResolvedValue({ event: fresh })
  await show(options)
  act(() => openEventSheet(LISTED))
  await settle()
}

beforeEach(() => {
  setLang('ja')
  vi.useFakeTimers()
  vi.setSystemTime(new Date(2027, 0, 4, 10, 5))
  api.fetchItems.mockResolvedValue(ITEMS_RESPONSE)
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  doors.fetchCalendarRooms.mockResolvedValue({ rooms: [ROOM, OTHER_ROOM] })
})

afterEach(() => {
  cleanup()
  act(() => { closeSheet(); resetCalendarWrite(); resetBoard(); resetDeck(); resetSeats() })
  vi.useRealTimers()
  vi.resetAllMocks()
  localStorage.clear()
})

describe('the button of a new event', () => {
  it('is not shown when no calendar can be written', async () => {
    await show({ writable: [] })
    expect(has('deck-calendar-new-event')).toBe(false)
  })

  it('opens the form from the next half hour for one hour, and asks the book only when several can be written', async () => {
    await show()
    await press('deck-calendar-new-event')
    expect(has('deck-event-book')).toBe(false)
    expect([screen.getByTestId('deck-event-start-day').value, screen.getByTestId('deck-event-start-time').value]).toEqual(['2027-01-04', '10:30'])
    expect([screen.getByTestId('deck-event-end-day').value, screen.getByTestId('deck-event-end-time').value]).toEqual(['2027-01-04', '11:30'])
    cleanup()
    act(() => { closeSheet(); resetCalendarWrite() })

    await show({ writable: ['company', 'personal'] })
    await press('deck-calendar-new-event')
    expect([...screen.getByTestId('deck-event-book').options].map((option) => option.value)).toEqual(['company', 'personal'])
  })
})

describe('making an event', () => {
  async function openNew() {
    await show()
    await press('deck-calendar-new-event')
  }

  it('cannot be sent without a title or with an end before the start, and keeps the length when the start moves', async () => {
    await openNew()
    expect(screen.getByTestId('deck-event-save').disabled).toBe(true)
    type('deck-event-title', 'Review')
    expect(screen.getByTestId('deck-event-save').disabled).toBe(false)
    type('deck-event-end-time', '09:00')
    expect(has('deck-event-backwards')).toBe(true)
    expect(screen.getByTestId('deck-event-save').disabled).toBe(true)
    type('deck-event-end-time', '12:00')
    type('deck-event-start-day', '2027-01-08')
    expect([screen.getByTestId('deck-event-end-day').value, screen.getByTestId('deck-event-end-time').value]).toEqual(['2027-01-08', '12:00'])
  })

  it('sends the times with the offset of the device, the room and the meeting, and then shows the event that was made', async () => {
    const made = event({ id: 'made', title: 'Review', rooms: [{ ...ROOM, state: 'asked' }], meeting: { state: 'making', url: null } })
    doors.postCalendarEvent.mockResolvedValue({ event: made })
    doors.fetchCalendarEvent.mockResolvedValue({ event: made })
    await openNew()
    type('deck-event-title', 'Review')
    type('deck-event-room', ROOM.email)
    fireEvent.click(screen.getByTestId('deck-event-meet'))
    const reads = api.fetchCalendar.mock.calls.length
    await press('deck-event-save')

    const [body] = doors.postCalendarEvent.mock.calls[0]
    expect(body.id).toMatch(/^[0-9a-f]{32}$/)
    expect(body).toMatchObject({ book: 'company', title: 'Review', all_day: false, room: ROOM.email, meet: true })
    expect(body.start).toMatch(/^2027-01-04T10:30:00[+-]\d\d:\d\d$/)
    expect(new Date(body.start).getTime()).toBe(new Date(2027, 0, 4, 10, 30).getTime())
    expect(Object.keys(body)).not.toContain('location')
    expect(fieldText('event_rooms')).toContain('依頼中')
    expect(fieldText('event_meeting')).toBe('作成中')
    expect(api.fetchCalendar.mock.calls.length).toBeGreaterThan(reads)
  })

  it('sends the day after the last one as the end of a whole-day event', async () => {
    doors.postCalendarEvent.mockResolvedValue({ event: event({ all_day: true, start: '2027-01-04', end: '2027-01-07' }) })
    await openNew()
    type('deck-event-title', 'Offsite')
    fireEvent.click(screen.getByTestId('deck-event-all-day'))
    type('deck-event-end-day', '2027-01-06')
    await press('deck-event-save')
    expect(doors.postCalendarEvent.mock.calls[0][0]).toMatchObject({ start: '2027-01-04', end: '2027-01-07', all_day: true })
  })

  it('sends the same id again after a failure, holds the button while it sends, and takes a new id for a form opened again', async () => {
    let fail
    doors.postCalendarEvent.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
    doors.postCalendarEvent.mockRejectedValue(new DeckApiError('calendar_bad_event', '', 400, [], {}, { field: 'title' }))
    await openNew()
    type('deck-event-title', 'Review')
    await press('deck-event-save')
    expect(screen.getByTestId('deck-event-save').disabled).toBe(true)
    expect(screen.getByTestId('deck-event-cancel').disabled).toBe(true)
    await act(async () => fail(new DeckApiError('network', '', 0)))
    expect(textOf('deck-event-refused')).toContain('送り直します')
    await press('deck-event-save')
    expect(textOf('deck-event-refused')).toContain('「題」')
    expect(doors.postCalendarEvent.mock.calls[1][0].id).toBe(doors.postCalendarEvent.mock.calls[0][0].id)

    await press('deck-event-cancel')
    await press('deck-calendar-new-event')
    type('deck-event-title', 'Review')
    await press('deck-event-save')
    expect(doors.postCalendarEvent.mock.calls[2][0].id).not.toBe(doors.postCalendarEvent.mock.calls[0][0].id)
  })

  it('takes an address typed in for a room, and not a word that is no address', async () => {
    doors.postCalendarEvent.mockResolvedValue({ event: event() })
    await openNew()
    type('deck-event-title', 'Review')
    type('deck-event-room', 'typed')
    type('deck-event-room-address', 'blue')
    expect(screen.getByTestId('deck-event-save').disabled).toBe(true)
    type('deck-event-room-address', 'other@resource.calendar.google.com')
    await press('deck-event-save')
    expect(doors.postCalendarEvent.mock.calls[0][0].room).toBe('other@resource.calendar.google.com')
  })
})

describe('the sheet of an event of a calendar that can be written', () => {
  it('reads it once and offers to change and delete it only when Google lets it be changed', async () => {
    await openListed()
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(1)
    expect(has('deck-event-edit') && has('deck-event-delete')).toBe(true)
    cleanup()
    act(() => closeSheet())

    await openListed(event({ editable: false, why_not: 'not_organizer' }))
    expect(has('deck-event-edit') || has('deck-event-delete')).toBe(false)
  })

  it('stays as it was when the read fails, and says so unless the event is not in the calendar written to', async () => {
    doors.fetchCalendarEvent.mockRejectedValue(new DeckApiError('calendar_event_gone', '', 404))
    await show()
    act(() => openEventSheet(LISTED))
    await settle()
    expect(fieldText('event_location')).toBe('Desk')
    expect(has('deck-event-edit') || has('deck-event-unread')).toBe(false)

    act(() => closeSheet())
    doors.fetchCalendarEvent.mockRejectedValue(new DeckApiError('calendar_unreachable', '', 502))
    act(() => openEventSheet(LISTED))
    await settle()
    expect(fieldText('event_location')).toBe('Desk')
    expect(has('deck-event-unread')).toBe(true)
  })

  it('reads nothing for a book that cannot be written', async () => {
    await show({ writable: ['personal'] })
    act(() => openEventSheet(LISTED))
    await settle()
    expect(doors.fetchCalendarEvent).not.toHaveBeenCalled()
    expect(has('deck-event-edit')).toBe(false)
  })

  it('reads again every 3 seconds while a room has not answered, for one minute, and not after it is shut', async () => {
    await openListed(event({ rooms: [{ ...ROOM, state: 'asked' }] }))
    await wait(2_000)
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(1)
    await wait(1_000)
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(2)
    // The next read is set up after the screen has drawn the last one, so the time goes on a step at a time.
    for (let step = 0; step < 30; step += 1) await wait(3_000)
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(21)

    act(() => closeSheet())
    act(() => openEventSheet(LISTED))
    await settle()
    act(() => closeSheet())
    await wait(30_000)
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(22)
  })

  it('stops reading once the meeting is made, and shows its link', async () => {
    await openListed(event({ meeting: { state: 'making', url: null } }))
    doors.fetchCalendarEvent.mockResolvedValue({ event: event({ meeting: { state: 'ready', url: 'https://meet.google.com/abc-defg-hij' } }) })
    await wait(3_000)
    expect(document.querySelector('[data-field="event_meeting"] a').getAttribute('href')).toBe('https://meet.google.com/abc-defg-hij')
    await wait(30_000)
    expect(doors.fetchCalendarEvent).toHaveBeenCalledTimes(2)
  })

  it('says a room declined, and lets another be picked in the same sheet', async () => {
    doors.patchCalendarEvent.mockResolvedValue({ event: event({ etag: 'v2', rooms: [{ ...OTHER_ROOM, state: 'asked' }] }) })
    await openListed(event({ rooms: [{ ...ROOM, state: 'declined' }] }))
    expect(fieldText('event_rooms')).toContain('断られた')
    await press('deck-event-edit')
    expect(textOf('deck-event-room-answer')).toBe('断られた')
    type('deck-event-room', OTHER_ROOM.email)
    await press('deck-event-save')
    expect(doors.patchCalendarEvent.mock.calls[0][0]).toEqual({ book: 'company', id: 'e1', etag: 'v1', changes: { room: OTHER_ROOM.email } })
    expect(fieldText('event_rooms')).toContain('依頼中')
  })
})

describe('changing an event', () => {
  async function edit(fresh) {
    await openListed(fresh)
    await press('deck-event-edit')
  }

  it('sends only the fields that were changed, with the version that was read', async () => {
    doors.patchCalendarEvent.mockResolvedValue({ event: event({ etag: 'v2', title: 'Plan 2027' }) })
    await edit(event({ rooms: [{ ...ROOM, state: 'accepted' }], meeting: { state: 'ready', url: 'https://meet.google.com/abc' } }))
    expect(screen.getByTestId('deck-event-save').disabled).toBe(true)
    type('deck-event-title', 'Plan 2027')
    type('deck-event-room', '')
    fireEvent.click(screen.getByTestId('deck-event-meet'))
    await press('deck-event-save')
    expect(doors.patchCalendarEvent.mock.calls[0][0]).toMatchObject({ etag: 'v1' })
    expect(doors.patchCalendarEvent.mock.calls[0][0].changes).toEqual({ title: 'Plan 2027', room: null, meet: false })
    expect(textOf('deck-sheet-title')).toBe('Plan 2027')
  })

  it('says the formatting is lost only when a formatted description is changed', async () => {
    await edit(event({ description_has_format: true }))
    type('deck-event-title', 'Plan 2027')
    expect(has('deck-event-format')).toBe(false)
    type('deck-event-description', 'New agenda')
    expect(has('deck-event-format')).toBe(true)
  })

  it('says beforehand that the guests are told', async () => {
    await edit(event({ guest_count: 3 }))
    expect(textOf('deck-event-guests')).toContain('招待者 3 人に知らせが届きます')
    await press('deck-event-cancel')
    await press('deck-event-delete')
    expect(textOf('deck-event-guests')).toContain('招待者 3 人に知らせが届きます')
  })

  it('asks once before a delete even with no guest, then shuts the sheet and reads the list again', async () => {
    doors.deleteCalendarEvent.mockResolvedValue({ ok: true })
    await openListed()
    await press('deck-event-delete')
    expect(doors.deleteCalendarEvent).not.toHaveBeenCalled()
    expect(has('deck-event-guests')).toBe(false)
    const reads = api.fetchCalendar.mock.calls.length
    await press('deck-event-delete-yes')
    expect(doors.deleteCalendarEvent.mock.calls[0][0]).toEqual({ book: 'company', id: 'e1', etag: 'v1' })
    expect(has('deck-sheet')).toBe(false)
    expect(api.fetchCalendar.mock.calls.length).toBeGreaterThan(reads)
  })

  it('does not delete an event that moved in Google, and shows what it is now', async () => {
    const newer = event({ etag: 'v2', title: 'Moved' })
    doors.deleteCalendarEvent.mockRejectedValueOnce(new DeckApiError('calendar_event_changed', '', 409, [], {}, { event: newer }))
    doors.deleteCalendarEvent.mockResolvedValue({ ok: true })
    await openListed()
    await press('deck-event-delete')
    await press('deck-event-delete-yes')
    expect(has('deck-event-moved')).toBe(true)
    expect(textOf('deck-sheet-title')).toBe('Moved')
    await press('deck-event-delete')
    await press('deck-event-delete-yes')
    expect(doors.deleteCalendarEvent.mock.calls[1][0].etag).toBe('v2')
  })
})

describe('an event that moved in Google under the form', () => {
  const newer = event({ etag: 'v2', title: 'Their title', location: 'Their place' })

  async function collide() {
    doors.patchCalendarEvent.mockRejectedValueOnce(new DeckApiError('calendar_event_changed', '', 409, [], {}, { event: newer }))
    await openListed()
    await press('deck-event-edit')
    type('deck-event-title', 'My title')
    await press('deck-event-save')
  }

  const rows = () => screen.getAllByTestId('deck-event-differs').map((row) => [
    row.dataset.field, row.querySelector('[data-testid="deck-event-theirs"]').textContent, row.querySelector('[data-testid="deck-event-mine"]').textContent,
  ])

  it('says nothing was written and puts both side by side, field by field', async () => {
    await collide()
    expect(textOf('deck-event-conflict')).toContain('まだ書いていません')
    expect(rows()).toEqual([['title', 'Their title', 'My title'], ['location', 'Their place', '直していないので、Google の中身が残ります']])
  })

  it('takes Google\'s when asked', async () => {
    await collide()
    await press('deck-event-take-theirs')
    expect(textOf('deck-sheet-title')).toBe('Their title')
    expect(doors.patchCalendarEvent).toHaveBeenCalledTimes(1)
  })

  it('writes what was typed over it with the new version, and leaves Google\'s other changes', async () => {
    doors.patchCalendarEvent.mockResolvedValue({ event: { ...newer, etag: 'v3', title: 'My title' } })
    await collide()
    await press('deck-event-write-mine')
    expect(doors.patchCalendarEvent.mock.calls[1][0]).toEqual({ book: 'company', id: 'e1', etag: 'v2', changes: { title: 'My title' } })
    expect(textOf('deck-sheet-title')).toBe('My title')
    expect(fieldText('event_location')).toBe('Their place')
  })

  it('keeps what was typed in the form when the second send is refused', async () => {
    doors.patchCalendarEvent.mockRejectedValue(new DeckApiError('calendar_write_refused', '', 502))
    await collide()
    await press('deck-event-write-mine')
    expect(screen.getByTestId('deck-event-title').value).toBe('My title')
    expect(screen.getByTestId('deck-event-location').value).toBe('Their place')
    expect(textOf('deck-event-refused')).toContain('Google が書き込みを断りました')
  })
})
