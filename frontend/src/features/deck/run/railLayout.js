// Where the cards of running stand: rows joined by dependency make one rail, read from the left in the order of the dependencies, a row that waits for
// several standing right of the last of them; rows that are joined to nothing are left for the caller to draw together. Pure. Used by `pickPlan.js` and `runningPlan.js`.

/**
 * The keys in an order where each stands after the ones it waits for, with the column each comes to. Rows that wait for each other in a circle, and the
 * rows behind them, are `looped`: they are put in one by one, so that they still have a column.
 * @param {string[]} keys
 * @param {(key: string) => string[]} needsOf the keys among `keys` a key waits for
 * @returns {{ order: string[], columns: Map<string, number>, looped: Set<string> }}
 */
export function orderByNeeds(keys, needsOf) {
  const order = []
  const columns = new Map()
  const looped = new Set()
  let rest = [...keys]
  while (rest.length > 0) {
    let ready = rest.filter((key) => needsOf(key).every((need) => columns.has(need)))
    if (ready.length === 0) {
      // nothing is free: every key left is in a circle or behind one
      for (const key of rest) looped.add(key)
      ready = [rest[0]]
    }
    for (const key of ready) {
      columns.set(key, Math.max(-1, ...needsOf(key).filter((need) => columns.has(need)).map((need) => columns.get(need))) + 1)
      order.push(key)
    }
    rest = rest.filter((key) => !columns.has(key))
  }
  return { order, columns, looped }
}

/** The groups of keys joined by a dependency, each in the order of `keys`. */
function groupsOf(keys, needsOf) {
  const near = new Map(keys.map((key) => [key, []]))
  for (const key of keys) {
    for (const need of needsOf(key)) {
      near.get(key).push(need)
      near.get(need).push(key)
    }
  }
  const seen = new Set()
  const groups = []
  for (const first of keys) {
    if (seen.has(first)) continue
    const found = new Set()
    const todo = [first]
    while (todo.length > 0) {
      const key = todo.pop()
      if (seen.has(key)) continue
      seen.add(key)
      found.add(key)
      todo.push(...near.get(key))
    }
    groups.push(keys.filter((key) => found.has(key)))
  }
  return groups
}

/** The line of each card of one rail. The columns between a row and the rows that wait for it are held too, so that a line never runs over a card. */
function linesOf(keys, needsOf, columns) {
  const taken = new Set()
  const lines = new Map()
  const isFree = (line, from, to) => {
    for (let column = from; column <= to; column += 1) if (taken.has(`${line}:${column}`)) return false
    return true
  }
  for (const key of [...keys].sort((a, b) => columns.get(a) - columns.get(b))) {
    const column = columns.get(key)
    const reach = Math.max(column, ...keys.filter((other) => needsOf(other).includes(key)).map((other) => columns.get(other) - 1))
    const above = needsOf(key).filter((need) => lines.has(need)).map((need) => lines.get(need))
    let line = above.length > 0 ? Math.min(...above) : 0
    while (!isFree(line, column, reach)) line += 1
    lines.set(key, line)
    for (let at = column; at <= reach; at += 1) taken.add(`${line}:${at}`)
  }
  return lines
}

/**
 * @typedef {{ keys: string[], columns: Map<string, number>, lines: Map<string, number>, edges: [string, string][], steps: number, lineCount: number }} Rail
 *   `edges` run from the row waited for to the row that waits, only those that run to the right (a circle's way back is not drawn)
 */

/**
 * @param {string[]} keys every card to place
 * @param {(key: string) => string[]} needsOf the keys among `keys` a key waits for
 * @returns {{ rails: Rail[], alone: string[], looped: Set<string>, order: string[] }} `alone` are the keys joined to nothing
 */
export function railsOf(keys, needsOf) {
  const { order, columns, looped } = orderByNeeds(keys, needsOf)
  const rails = []
  const alone = []
  for (const group of groupsOf(keys, needsOf)) {
    if (group.length === 1) {
      alone.push(group[0])
      continue
    }
    const lines = linesOf(group, needsOf, columns)
    rails.push({
      keys: group,
      columns,
      lines,
      edges: group.flatMap((key) => needsOf(key).filter((need) => columns.get(need) < columns.get(key)).map((need) => [need, key])),
      steps: Math.max(...group.map((key) => columns.get(key))) + 1,
      lineCount: Math.max(...group.map((key) => lines.get(key))) + 1,
    })
  }
  return { rails, alone, looped, order }
}
