// What the buttons of running do, through the operator's doors: start the picked rows, stop rows, and mark results looked at. The rows are read again after each. No screen.

import { markSeen } from '../changedActions.js'
import { readBoard } from '../boardReader.js'
import { postRun, postRunStop } from '../deckApi.js'

const asRow = (row) => ({ book: row.item.book, item: row.item.id })

/**
 * @param {import('./runRows.js').RunRow[]} rows what was picked
 * @returns {Promise<{ started: number, refused: { book: string, item: number, code: string, title: string }[] }>} `refused` with the title of each row
 */
export async function startRun(rows) {
  const answer = await postRun(rows.map(asRow))
  const titles = new Map(rows.map((row) => [row.key, row.item.title]))
  await readBoard({})
  return { started: answer.started.length, refused: answer.refused.map((line) => ({ ...line, title: titles.get(`${line.book}:${line.item}`) ?? `${line.book}#${line.item}` })) }
}

/** @param {import('./runRows.js').RunRow[]} rows */
export async function stopRows(rows) {
  await postRunStop(rows.map(asRow))
  await readBoard({})
}

/** Mark the results of done rows looked at: they leave "Running" (and the changes the operator has not looked at). */
export async function seeResults(rows) {
  const lines = rows.filter((row) => row.item.run.done_event_id !== null).map((row) => ({ book: row.item.book, eventId: row.item.run.done_event_id }))
  await markSeen(lines)
  await readBoard({})
}
