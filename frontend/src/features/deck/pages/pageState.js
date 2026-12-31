// Which page of Deck the screen is on: the page of the book (the top one), of a goal, of a project or of a milestone, or none while the screen shows the list it had. The page is also
// written in the address (`#deck/<kind>/<book>/<id>`, `#deck/book/<book>` for the book's own), so a reload or a link comes back to it. A task or a request has no page: it is a sheet over the
// screen as it stands (`openRowOnPage`). No request. Called by the rows, cards and bars that go to a page, and by `PageHost.jsx`.

import { createStore } from '../../../state/_store.js'
import { closeSheet, closeSheetForPage, openRow } from '../sheetState.js'

export const PAGE_KINDS = Object.freeze(['book', 'goal', 'project', 'milestone'])
const HASH_PREFIX = '#deck/'

const store = createStore({ page: null }, { name: 'deck-page' })

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

/** @typedef {{ kind: 'book' | 'goal' | 'project' | 'milestone', book: string, id: number | null }} Page `id` is null for the page of a book */

/** The address of a page. */
export function hashOf(page) {
  const book = encodeURIComponent(page.book)
  return page.kind === 'book' ? `${HASH_PREFIX}book/${book}` : `${HASH_PREFIX}${page.kind}/${book}/${page.id}`
}

/** The page an address names, null for an address that names none (or a kind or an id that is not one). */
export function pageFromHash(hash) {
  if (typeof hash !== 'string' || !hash.startsWith(HASH_PREFIX)) return null
  const [kind, book, id] = hash.slice(HASH_PREFIX.length).split('/')
  if (!PAGE_KINDS.includes(kind) || !book) return null
  if (kind === 'book') return { kind, book: decodeURIComponent(book), id: null }
  return /^\d+$/.test(id ?? '') ? { kind, book: decodeURIComponent(book), id: Number(id) } : null
}

const samePage = (a, b) => a === b || (!!a && !!b && a.kind === b.kind && a.book === b.book && a.id === b.id)

function writeHash(page) {
  const next = page ? hashOf(page) : ''
  if (window.location.hash !== next) window.history.replaceState(window.history.state, '', `${window.location.pathname}${window.location.search}${next}`)
}

/** Go to a page (the address follows). A sheet that is open is shut, so that the page is seen. */
export function openPage({ kind, book, id = null }) {
  const page = { kind, book, id: kind === 'book' ? null : id }
  // the page under the sheet already: its address stands under the sheet's entry, which is taken out
  if (samePage(store.getSnapshot().page, page)) return closeSheet()
  closeSheetForPage()
  store.setState({ page })
  writeHash(page)
}

/** Leave the page for the list the screen had. */
export function closePage() {
  store.setState({ page: null })
  writeHash(null)
}

/**
 * Open a row where it is read: a goal, a project and a milestone as their page; a task or a request as its sheet over the screen as it stands, so that shutting it leaves the operator where
 * they were (a row of another machine as `openRow` opens it).
 * @param {{ book: string, id: number, level: string, machine?: string | null }} item
 */
export function openRowOnPage(item) {
  if (!item.machine && (item.level === 'goal' || item.level === 'project' || item.level === 'milestone')) return openPage({ kind: item.level, book: item.book, id: item.id })
  openRow(item)
}

/** Follow the address: the page it names now, and each change of it afterwards. → the function that stops following. */
export function followHash() {
  const read = () => {
    const page = pageFromHash(window.location.hash)
    if (!samePage(store.getSnapshot().page, page)) store.setState({ page })
  }
  read()
  window.addEventListener('hashchange', read)
  return () => window.removeEventListener('hashchange', read)
}
