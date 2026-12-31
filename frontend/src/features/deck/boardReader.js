// Reads the rows and the outlook into the board's state, and asks the backend to put a row in a new place. The screens call
// `readBoard` again whenever a revision of the deck channel changes.

import { fetchItems, fetchOutlook, postReorder } from './deckApi.js'
import { applyBoardFailure, applyBoardHere, applyBoardRead, applyReordered, isNewBoardRead, startBoardRead } from './boardState.js'
import { elsewhereOf } from './yourTurnData.js'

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
    items = await itemsFetcher(null, signal, { here: true })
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
