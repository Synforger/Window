// What a box of the table stands for: the task of a line, the tasks under a row of another kind, and for a heading everything its lines stand for. Only
// what can be picked. Pure. Used by `RunPickBox.jsx`, `RunHeadingPick.jsx`.

import { rowKey } from '../boardData.js'
import { isPickable } from './runRows.js'

/** @param {{ kind: string, item: object, tasks?: object[] }} row a row of the table @returns {string[]} the keys of the tasks it stands for */
export function targetsOfRow(row) {
  const items = row.kind === 'task' ? [row.item] : row.tasks ?? []
  return items.filter(isPickable).map(rowKey)
}

/** @param {{ nodes: object[] }} heading a heading of the table @returns {string[]} the keys of the tasks under it, each once */
export function targetsOfHeading(heading) {
  const keys = heading.nodes.flatMap((node) => (node.type === 'heading' ? targetsOfHeading(node) : targetsOfRow(node.row)))
  return [...new Set(keys)]
}
