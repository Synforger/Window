// The list of this machine's books as it was last read, so that the next read brings only what changed (`since`,
// `backend/deck/doors/list_pictures.py`). What comes back is laid over the picture that was named, so the caller of `readHereItems`
// always has the whole answer and knows nothing of the difference. A page that was just loaded holds what the device kept of the
// last read (`holdKeptItems`). Used by `boardReader.js`, `useKeptPicture.js` and `boardState.js`.

/** How long the first read of a page waits for the list kept on the device before it asks for every row. */
export const KEPT_WAIT_MS = 1_000

let held = null      // the `picture` and `books` of the latest read that carried a mark
let looking = null   // settles once the device has been looked at, or `KEPT_WAIT_MS` later; null when no read has to wait
let askedRead = 0
let heldRead = 0

/**
 * `fetcher(null, signal, { here: true })` as a whole answer, asked for as the difference from the one held. A difference that
 * cannot be laid over the picture it was asked from is read again whole.
 * @param {typeof import('./deckApi.js').fetchItems} fetcher
 * @param {AbortSignal} [signal]
 */
export async function readHereItems(fetcher, signal) {
  const read = ++askedRead
  if (looking) await looking
  const base = held   // the difference is from this one, whatever other reads hold by the time it comes
  let answer = await fetcher(null, signal, base ? { here: true, since: base.picture } : { here: true })
  if (answer?.since !== undefined) {
    answer = (base && answer.since === base.picture ? laidOver(base, answer) : null) ?? await fetcher(null, signal, { here: true })
  }
  if (read > heldRead && typeof answer?.picture === 'string') {
    held = answer
    heldRead = read
  }
  return answer
}

/**
 * `kept` is the board being read back from the device. When nothing is held yet, its rows are held from then on, if the mark of
 * them was kept with them, and the reads asked for meanwhile wait for it, no longer than `KEPT_WAIT_MS`.
 * @param {Promise<{ picture?: string | null, books?: object[] } | null>} kept
 */
export function holdKeptItems(kept) {
  if (held) return
  const taken = kept.then((found) => {
    if (!held && typeof found?.picture === 'string' && Array.isArray(found.books)) held = { picture: found.picture, books: found.books }
  })
  const waited = Promise.race([taken, new Promise((resolve) => setTimeout(resolve, KEPT_WAIT_MS))])
    .then(() => { if (looking === waited) looking = null })
  looking = waited
}

/** Forget the picture held (a test starts from the same place). */
export function forgetHeldItems() {
  held = null
  looking = null
  heldRead = askedRead
}

/** The whole answer that the difference `answer` makes of `base`, or null when it does not fit it. */
function laidOver(base, answer) {
  const { books, ...rest } = answer
  delete rest.since   // the whole answer has none
  const whole = []
  for (const { items, gone, order, ...book } of books) {
    const rows = base.books.find((entry) => entry.name === book.name)?.items
    const laid = rows && laidRows(rows, items, gone, order)
    if (!laid) return null
    whole.push({ ...book, items: laid })
  }
  return { ...rest, books: whole }
}

/** The rows of a book: those of `rows` but the `gone`, each of `changed` in its place or after them, in `order` when one is given. */
function laidRows(rows, changed, gone, order) {
  const byId = new Map(rows.map((row) => [row.id, row]))
  for (const id of gone) byId.delete(id)
  for (const row of changed) byId.set(row.id, row)
  if (!order) return [...byId.values()]
  const ordered = order.map((id) => byId.get(id))
  return ordered.length === byId.size && ordered.every(Boolean) ? ordered : null
}
