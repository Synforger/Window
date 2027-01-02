// The picture of the rows the list, today and week screens keep (the truth is the notebook files behind the backend): every row of
// every book, the 7-day outlook, and the day the backend counts as today. One read fills all three screens; the steps that change
// the picture are here, with which reads are on their way (several parts of a screen ask at once, and reads come back in any
// order), and the read itself is in boardReader.js.

import { createStore } from '../../state/_store.js'
import { applyOrder, rowKey } from './boardData.js'
import { agentNamesAsAnswer, resetAgentNames, takeAgentNames } from './agentNames.js'
import { kindsOf, peersOf } from './yourTurnData.js'
import { forgetHeldItems } from './heldItems.js'

const INITIAL = {
  loaded: false,        // there are rows to show: a read has come back, or the last picture was taken from the device
  stale: false,         // what is shown is from before the screen was opened, and the read asked for since has not come back
  waitingFor: [],       // the other machines whose rows are still to come since the screen was opened, this machine's being there already
  today: null,          // the day on the machine of the backend, YYYY-MM-DD
  books: [],            // [{ name, items, links, health_advice }] as the backend gives them
  picture: null,        // the backend's mark of the rows of `books`, null when they are not all as the answer of that mark gave them
  outlook: null,        // { accounts, today } or null before the read (and when only the outlook could not be read)
  readFailure: null,    // the code of the failure of the last read of the rows, null after one that went through
  outlookFailed: false, // the outlook could not be read though the rows could
  machines: [],         // [{ machine, books }]: the books of the other machines that gave their picture, read only
  peers: { machines: [], down: {} }, // the other machines the last read named, and why one gave no picture
  kinds: {},            // by the name of every declared book of this machine, one that did not answer too: `company` or `personal`
}

const store = createStore(INITIAL, { name: 'deck-board' })

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

// Reads are numbered as they are asked for. One numbered at or below `shownRead` is not put on the screen: the picture of a
// later one already is, or the operator has changed the picture since it was asked for.
let askedRead = 0
let shownRead = 0
let sharedRead = null   // `{ key, holders }` while a read the screens asked for by themselves is on its way and somebody holds it

/** The number of a read that starts now. */
export function startBoardRead() {
  askedRead += 1
  return askedRead
}

/** How many reads were asked for so far: it moved when one was asked for since. */
export const askedBoardReads = () => askedRead

/** Whether what the read numbered `read` brought is still news. */
export const isNewBoardRead = (read) => read > shownRead

/**
 * Hold the read on its way for `key`, or the one `start` makes now when there is none: all who hold the same `key` while it is on
 * its way share it, and it goes on whether or not any of them stays. Once nobody holds it (the screen is shut), the next to ask
 * makes a read of its own.
 * @param {string} key what the read is asked for (the revisions of the books)
 * @param {() => unknown} start makes the read
 * @returns {() => void} lets go of it
 */
export function holdBoardRead(key, start) {
  if (sharedRead?.key !== key) {
    const made = { key, holders: 0 }
    sharedRead = made
    Promise.resolve(start()).finally(() => { if (sharedRead === made) sharedRead = null })
  }
  const read = sharedRead
  read.holders += 1
  return () => {
    read.holders -= 1
    if (read.holders === 0 && sharedRead === read) sharedRead = null
  }
}

const isBook = (book) => !!book && typeof book.name === 'string' && Array.isArray(book.items)

/** The blocks of the other machines an answer carries: each with the books it gave, in the shape of a book of this machine. */
const machinesOf = (items) => (Array.isArray(items.machines) ? items.machines : [])
  .filter((block) => !!block && typeof block.machine === 'string' && Array.isArray(block.books))
  .map((block) => ({
    machine: block.machine,
    books: block.books.filter(isBook).map((book) => ({ ...book, links: book.links || [], health_advice: book.health_advice || {} })),
  }))

/** The mark of the rows of an answer, null for an answer that has none (one that asked the other machines too). */
const markOf = (items) => (typeof items.picture === 'string' ? items.picture : null)

const booksOf = (items) => (Array.isArray(items.books) ? items.books : []).filter(isBook)
  .map((book) => ({ ...book, links: book.links || [], health_advice: book.health_advice || {} }))

/**
 * The rows of this machine's books came back first, with `elsewhere` (`yourTurnData.js:elsewhereOf`) still to come in the read
 * numbered `read`: they go in, and the books and rows of the other machines stay as they were.
 */
export function applyBoardHere(items, elsewhere, read) {
  shownRead = read - 1   // the reads before are no news; the rest of this one is
  takeAgentNames(items)
  store.setState((prev) => {
    const stayed = prev.books.filter((book) => elsewhere.books.includes(book.name))
    return {
      ...prev,
      loaded: true,
      stale: false,
      waitingFor: !prev.loaded || prev.stale || prev.waitingFor.length > 0 ? elsewhere.machines : [],
      today: typeof items.today === 'string' ? items.today : prev.today,
      books: [...booksOf(items), ...stayed],
      picture: stayed.length === 0 ? markOf(items) : null,
      kinds: kindsOf(items, prev.kinds),
      readFailure: null,
    }
  })
}

/**
 * A read came back: the rows (the `items` answer) and the outlook, which is undefined when it could not be read. `read` is its
 * number; the reads asked for before it are no news from then on.
 */
export function applyBoardRead({ items, outlook }, read = shownRead) {
  shownRead = read
  takeAgentNames(items)
  store.setState((prev) => ({
    ...prev,
    loaded: true,
    stale: false,
    waitingFor: [],
    today: typeof items.today === 'string' ? items.today : prev.today,
    books: booksOf(items),
    picture: markOf(items),
    outlook: outlook ?? null,
    outlookFailed: outlook === undefined,
    machines: machinesOf(items),
    peers: peersOf(items),
    kinds: kindsOf(items, prev.kinds),
    readFailure: null,
  }))
}

export function applyBoardFailure(code) {
  store.setState((prev) => ({ ...prev, readFailure: code, waitingFor: [] }))
}

/** The operator put the children of one row in a new order: `reordered` is the backend's answer, the rows with their new places. */
export function applyReordered(book, reordered) {
  shownRead = askedRead   // a read on its way may still hold the old places
  store.setState((prev) => ({
    ...prev,
    books: prev.books.map((entry) => (entry.name === book ? { ...entry, items: applyOrder(entry.items, reordered) } : entry)),
    picture: null,
  }))
}

/**
 * Put `change(row, book)` in the place of each row of this machine's books it gives something else for. A read asked for before
 * now may still hold what a changed row was, so it is no news from then on.
 */
function changeRows(change) {
  const { books } = store.getSnapshot()
  const changed = books.map((book) => {
    const items = book.items.map((item) => change(item, book.name))
    return items.some((item, place) => item !== book.items[place]) ? { ...book, items } : book
  })
  if (!changed.some((book, place) => book !== books[place])) return
  shownRead = askedRead
  store.setState((prev) => ({ ...prev, books: changed, picture: null }))
}

/**
 * A door answered a write with `rows`, rows of this machine's books as they now stand: each takes its place at once.
 * @returns whether every one of them is on the screen; a row of another machine is not this machine's to put there
 */
export function applyWrittenRows(rows) {
  const written = new Map(rows.map((row) => [rowKey(row), row]))
  const put = new Set()
  changeRows((item, book) => {
    const key = rowKey({ book, id: item.id })
    const row = written.get(key)
    if (row === undefined) return item
    put.add(key)
    return row
  })
  return put.size === written.size
}

/** The operator looked at the results `lines` (`{book, eventId}`) of done rows of the run: those rows leave "Running" now. */
export function applyResultsSeen(lines) {
  const seen = new Set(lines.map(({ book, eventId }) => `${book}:${eventId}`))
  changeRows((item, book) => (item.run && seen.has(`${book}:${item.run.done_event_id}`) ? { ...item, run: { ...item.run, seen: true } } : item))
}

/** The screen is opened anew: the rows it has are from before, until a read comes back. */
export function markBoardStale() {
  store.setState((prev) => (prev.loaded && !prev.stale ? { ...prev, stale: true } : prev))
}

const KEPT = ['today', 'books', 'picture', 'outlook', 'machines', 'peers', 'kinds']

/** What of the picture is kept on the device, with the names its tier ids are written by. */
export function keptBoard(picture) {
  return { ...Object.fromEntries(KEPT.map((name) => [name, picture[name]])), names: agentNamesAsAnswer() }
}

/** Whether what `keptBoard` keeps differs between two pictures. */
export const isOtherBoard = (one, other) => KEPT.some((name) => one?.[name] !== other[name])

/** Show the picture kept on the device, as stale, unless a read has come back first. */
export function restoreBoard(kept) {
  if (store.getSnapshot().loaded || !Array.isArray(kept?.books)) return
  takeAgentNames(kept.names)
  store.setState((prev) => ({ ...prev, ...Object.fromEntries(KEPT.map((name) => [name, kept[name] ?? prev[name]])), loaded: true, stale: true }))
}

/** Forget everything (a test starts from the same place). */
export function resetBoard() {
  shownRead = askedRead
  sharedRead = null
  resetAgentNames()
  forgetHeldItems()
  store.setState(INITIAL)
}
