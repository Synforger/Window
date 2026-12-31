// What a table drawn as cards works out besides its cells: the headings the cards stand under, what those headings have said already over each line, and how late a row is. Used by `TableView.jsx`,
// `TableBody.jsx`, `CardCells.jsx`, `../turn/TurnTable.jsx` and `../RowCells.jsx`. No screen, no request.

import { daysBetween } from '../pages/pageDays.js'
import { MILESTONE, PROJECT, TASK, THEME } from './rowRelations.js'
import { HAND } from './viewShape.js'

/** The headings cards stand under when the face chose none. One value, so that what reads it is not rebuilt at every draw. */
export const CARD_HEADINGS = Object.freeze([THEME])

/**
 * Whether cards head their rows by theme of their own accord: the face chose no heading, and the order does not begin with the hand's (headings take away the handle the hand's order is made with).
 * @param {boolean} cards whether the rows are drawn as cards
 * @param {string[]} groups the headings the face chose
 * @param {{ column: string }[]} sort the order the face chose
 */
export const headsByTheme = (cards, groups, sort) => cards && groups.length === 0 && sort[0]?.column !== HAND

/**
 * What the headings over each line have said already: the keys of the rows they stand for. A card does not say its parent again when a heading above it names it.
 * @param {import('./groupTree.js').Node[]} nodes
 * @param {(item: object) => string} keyOf the key of a row a heading stands for
 * @param {string[]} [base] keys said above the whole table (the row of the page it stands in)
 * @returns {Map<object, Set<string>>} by node
 */
export function saidAbove(nodes, keyOf, base = []) {
  const said = new Map()
  const walk = (list, above) => {
    for (const node of list) {
      said.set(node, above)
      if (node.type !== 'heading') continue
      // only a heading of a row (a theme, a milestone, a PJ) says a row's name
      walk(node.nodes, node.value && typeof node.value === 'object' && node.value.id !== undefined ? new Set([...above, keyOf(node.value)]) : above)
    }
  }
  walk(nodes, new Set(base))
  return said
}

/**
 * The rows a card names as the ones its row is a part of. None is named when a heading over the card has named one of their kind (a row in two themes stands under each, and the heading says which). When the
 * column of that kind is shown and the row stands in several, the card names them all in the column's place; else the one the row is a part of.
 * @param {object | null | undefined} part the row it is a part of
 * @param {object[]} places the rows of the kind of `part` that the row stands in
 * @param {{ named: Set<string> | undefined, listed: boolean, keyOf: (item: object) => string }} card `named` are the keys the headings have said, `listed` is true when the face shows the column of that kind
 * @returns {object[]}
 */
export function partsNamed(part, places, { named, listed, keyOf }) {
  if (!part || [part, ...places].some((place) => named?.has(keyOf(place)))) return []
  return listed && places.length > 1 ? places : [part]
}

/** The columns a card says first on the line under a title, in this order whatever order the face put the columns in. */
const SAID_FIRST = ['progress', 'assignee']

/** The columns of that line cut in two: `first` in the order of a card, `rest` in the order of the face. */
export const cardColumns = (columns) => ({ first: SAID_FIRST.filter((column) => columns.includes(column)), rest: columns.filter((column) => !SAID_FIRST.includes(column)) })

/**
 * The kinds of rows under a row that its progress has counted on a card, so that their own columns do not count them again: a PJ counts its tasks, a milestone its PJs and the tasks straight under it. None when
 * the face took the progress away, or for a row the progress says nothing of.
 * @param {{ kind: string, progress: { total: number, tasks?: { total: number } } | null }} row
 * @param {string[]} columns the columns the face shows
 * @returns {Set<string>}
 */
export function countedKinds({ kind, progress }, columns) {
  if (!columns.includes('progress') || !progress) return new Set()
  if (kind === PROJECT) return new Set(progress.total > 0 ? [TASK] : [])
  if (kind !== MILESTONE) return new Set()
  return new Set([...(progress.total > 0 ? [PROJECT] : []), ...(progress.tasks?.total > 0 ? [TASK] : [])])
}

/** How many days past the day a card shows an open row is; 0 for one that is not, or whose days cannot be counted. The day alone says it: the rows of "your turn" come with no marks. */
export function lateDays(due, today) {
  if (!due || !today) return 0
  return Math.max(0, daysBetween(due, today) ?? 0)
}
