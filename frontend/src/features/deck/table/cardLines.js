// What a table drawn as cards works out besides its cells: the headings the cards stand under, what those headings have said already over each line, and how late a row is. Used by `TableView.jsx`,
// `TableBody.jsx`, `CardCells.jsx`, `../turn/TurnTable.jsx` and `../RowCells.jsx`. No screen, no request.

import { daysBetween } from '../pages/pageDays.js'
import { THEME } from './rowRelations.js'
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

/** How many days past its day a row is that the backend marks as late; 0 for one that is not, or whose days cannot be counted. */
export function lateDays(dueMark, due, today) {
  if (dueMark !== 'late' || !due || !today) return 0
  return Math.max(0, daysBetween(due, today) ?? 0)
}
