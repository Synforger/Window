// Reads the rows and the outlook into the board's state, and asks the backend to put a row in a new place. The screens call
// `readBoard` again whenever a revision of the deck channel changes.

import { fetchItems, fetchOutlook, postReorder } from './deckApi.js'
import { applyBoardFailure, applyBoardHere, applyBoardRead, applyReordered, askedBoardReads, isNewBoardRead, startBoardRead } from './boardState.js'
import { elsewhereOf } from './yourTurnData.js'
import { readHereItems } from './heldItems.js'

/** How long a write waits for the frame of the deck channel to have the board read, before it reads it itself. */
export const READ_AFTER_WRITE_MS = 5000

/**
 * Read every book's rows and the outlook. The rows are what the screens need: when they cannot be read the failure is kept and the
 * picture stays; when only the outlook cannot, the rows are shown and the outlook says it could not be read. A read that comes back
 * after a later one is dropped, rows and failure alike.
 * @param {{ signal?: AbortSignal, itemsFetcher?: typeof fetchItems, outlookFetcher?: typeof fetchOutlook }} [options]
 * @returns whether what was read is on the screen
 */
export async function readBoard({ signal, itemsFetcher = fetchItems, outlookFetcher = fetchOutlook } = {}) {
  const read = startBoardRead()
  const outlookAsked = Promise.allSettled([outlookFetcher(signal)])
  let items
  try {
    items = await readHereItems(itemsFetcher, signal)
    const elsewhere = elsewhereOf(items)
    if (elsewhere) {
      // this machine's rows first: another machine that is slow to answer does not hold them back
      if (isNewBoardRead(read)) applyBoardHere(items, elsewhere, read)
      items = await itemsFetcher(null, signal)
    }
  } catch (error) {
    if (error?.name === 'AbortError' || !isNewBoardRead(read)) return false
    applyBoardFailure(error?.code || 'unknown')
    return false
  }
  const [outlook] = await outlookAsked
  if (outlook.status === 'rejected' && outlook.reason?.name === 'AbortError') return false
  if (!isNewBoardRead(read)) return false
  applyBoardRead({ items, outlook: outlook.status === 'fulfilled' ? outlook.value : undefined }, read)
  return true
}

/**
 * The read a write that was put on the screen still owes the board, held by nobody. The write moves a revision of the deck
 * channel, whose frame has the screen read (`useBoard.js`), so a read of its own here would be a second one of the whole list; one
 * is made only when none was asked for within `READ_AFTER_WRITE_MS`, as when the channel is down.
 */
export function readAfterWrite() {
  const asked = askedBoardReads()
  setTimeout(() => { if (askedBoardReads() === asked) readBoard() }, READ_AFTER_WRITE_MS)
}

/**
 * Put the children of `parentId` in the order `ids`. The picture takes the new places at once from the answer.
 * @returns {Promise<string | null>} null when it went through, else the code of the refusal (the caller reads again)
 */
export async function reorderRows({ book, parentId, ids, reorderer = postReorder }) {
  try {
    const answer = await reorderer({ book, parentId, ids })
    applyReordered(book, answer.items)
    return null
  } catch (error) {
    return error?.code || 'unknown'
  }
}
