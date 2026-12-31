// What the buttons of running do, through the operator's doors: start the picked rows, stop rows, and mark results looked at. A press is over when its door answered:
// the rows it wrote are put on the screen from the answer, and the list is read behind it (`boardReader.js:readAfterWrite`). No screen.

import { markSeen } from '../changedActions.js'
import { readAfterWrite, readBoard } from '../boardReader.js'
import { applyResultsSeen, applyWrittenRows } from '../boardState.js'
import { postRun, postRunStop } from '../deckApi.js'

const asRow = (row) => ({ book: row.item.book, item: row.item.id })

/**
 * Put on the screen the rows a run door wrote (`written`, `{book, item}`), which it answered with as `items`. The press waits for the
 * read of the list only where the answer cannot say how a row stands: a backend of an earlier version, which sends no `items`, and a
 * row of a book the other machine keeps.
 */
async function putOnScreen(written, items) {
  if (written.length === 0) { readBoard(); return }      // nothing was taken: what the screen shows may be why
  if (!items) { await readBoard(); return }
  applyWrittenRows(items)
  const answered = new Set(items.map((item) => `${item.book}:${item.id}`))
  if (written.every((row) => answered.has(`${row.book}:${row.item}`))) readAfterWrite()
  else await readBoard()
}

/**
 * @param {import('./runRows.js').RunRow[]} rows what was picked
 * @returns {Promise<{ started: number, refused: { book: string, item: number, code: string, title: string }[] }>} `refused` with the title of each row
 */
export async function startRun(rows) {
  const answer = await postRun(rows.map(asRow))
  const titles = new Map(rows.map((row) => [row.key, row.item.title]))
  await putOnScreen(answer.started, answer.items)
  return { started: answer.started.length, refused: answer.refused.map((line) => ({ ...line, title: titles.get(`${line.book}:${line.item}`) ?? `${line.book}#${line.item}` })) }
}

/** @param {import('./runRows.js').RunRow[]} rows */
export async function stopRows(rows) {
  const answer = await postRunStop(rows.map(asRow))
  await putOnScreen(answer.stopped, answer.items)
}

/** Mark the results of done rows looked at: they leave "Running" (and the changes the operator has not looked at). */
export async function seeResults(rows) {
  const lines = rows.filter((row) => row.item.run.done_event_id !== null).map((row) => ({ book: row.item.book, eventId: row.item.run.done_event_id }))
  try {
    // a book at a time, so that the rows of a book leave as it answers, also when the next one refuses
    for (const book of new Set(lines.map((line) => line.book))) {
      const mine = lines.filter((line) => line.book === book)
      await markSeen(mine)
      applyResultsSeen(mine)
    }
  } finally {
    readAfterWrite()
  }
}
