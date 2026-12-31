// What the sheet over the Deck screen holds: the row or the event that was pressed, the form of a new event, or nothing while it is shut. A row is named by its book and id (the
// sheet reads it from the board, so a change the channel brings shows in the open sheet); an event of a calendar is held whole, as the calendar read gave it. An open sheet has one entry of its own
// in the history of the browser, so that the "back" of a device shuts the sheet and nothing else.
// Called by the rows, cards, bars and events that open it, and by `DeckSheet.jsx`.

import { openPreferringApp } from '../../_common/appLink.js'
import { createStore } from '../../state/_store.js'

const store = createStore({ target: null }, { name: 'deck-sheet' })

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

// The mark on the history entry of an open sheet.
const ENTRY = 'deckSheet'
const hasEntry = () => window.history.state?.[ENTRY] === true
// The history has been asked to go back over the entry and has not moved yet (it moves on a later turn).
let isLeaving = false

/** Give an open sheet its entry, when it has none and the history is not on its way. */
function takeEntry() {
  if (store.getSnapshot().target && !isLeaving && !hasEntry()) window.history.pushState({ [ENTRY]: true }, '')
}

function show(target) {
  store.setState({ target })
  // after the caller: what opens a sheet from a marked address (`?deck=item`) takes the mark off right after, in the entry it stands in
  queueMicrotask(takeEntry)
}

window.addEventListener('popstate', () => {
  if (!isLeaving) store.setState({ target: null })
  else {
    isLeaving = false
    // another sheet may have been opened while the history was on its way
    takeEntry()
  }
})

/** Open the sheet of a row of a book. */
export const openRowSheet = (book, id) => show({ kind: 'row', book, id })

/**
 * Open a row where it is kept: the sheet over this screen for a row of this machine, and for a row of another machine (it has `machine` and `open_url`) its page in that
 * machine's client, in the iPhone app when it is installed and else in a new window (`openPreferringApp`; the sheet reads the row from this machine's board, which does not hold it).
 * @param {{ book: string, id: number, machine?: string | null, open_url?: string | null, openUrl?: string | null }} row
 */
export function openRow(row) {
  const there = row.machine ? row.open_url || row.openUrl : null
  if (there) openPreferringApp(there)
  else openRowSheet(row.book, row.id)
}

/**
 * Open the sheet of an event of a calendar (`{ id, book, title, start, end, all_day, color }`, as `GET /deck/operator/calendar` gives it).
 * @param {object} event
 * @param {import('./calendarApi.js').CalendarEvent | null} [fresh] the event as a write just answered it
 */
export const openEventSheet = (event, fresh = null) => show({ kind: 'event', event, fresh })

/** Open the sheet that makes a new event. */
export const openNewEventSheet = () => show({ kind: 'new-event' })

/** Shut the sheet, taking its entry out of the history. */
export function closeSheet() {
  store.setState({ target: null })
  if (isLeaving || !hasEntry()) return
  isLeaving = true
  window.history.back()
}

/** Shut the sheet because a page is gone to from it: the address of the page is written over the sheet's entry, which so becomes the page's. */
export function closeSheetForPage() {
  store.setState({ target: null })
  if (hasEntry()) window.history.replaceState(null, '')
}
