// A small book for the tests of running and for its pictures, in the shape of `GET /deck/operator/items` with the fields running reads: two themes, three
// PJs, and tasks joined by `depends` lines (two prerequisites, a prerequisite in another theme, a cancelled one, a circle, rows with no estimate).

import { row, TODAY, TIER_CLIENT, TIER_DECK } from '../sampleBoard.js'

export { TIER_CLIENT, TIER_DECK }

const estimate = (hours, pct, account = 'personal') => ({ estimate_hours: hours, estimate_head_pct: pct / 2, estimate_children_pct: pct / 2, accounts: { head: account, child: account } })
const task = (id, projectId, position, title, extra = {}) => row(id, 'task', projectId, position, title, { assignee: TIER_DECK, run: null, ...extra })

export const RUN_ITEMS = [
  row(1, 'goal', null, 1, 'Make Deck easier'),
  row(2, 'goal', null, 2, 'Upkeep'),
  row(10, 'project', 1, 1, 'Order of dependencies', { owner: TIER_DECK }),
  row(11, 'project', 1, 2, 'Your turn', { owner: TIER_DECK }),
  row(20, 'project', 2, 1, 'Checks', { owner: TIER_CLIENT }),
  task(101, 10, 1, 'Write the dependencies', estimate(1.5, 0.6)),
  task(102, 10, 2, 'Add the order', estimate(2, 0.5)),
  task(103, 10, 3, 'Draw the arrows', estimate(1, 0.3)),
  task(111, 11, 1, 'Decide the order of questions', { assignee: 'operator' }),
  task(112, 11, 2, 'Sort the questions', estimate(1, 0.2)),
  task(201, 20, 1, 'Test the restore', estimate(1, 0.2, 'company')),
  task(202, 20, 2, 'Swap the picture'),
  task(203, 20, 3, 'Look at the certificate', { state: 'doing', ...estimate(0.2, 0.1) }),
  task(204, 20, 4, 'Dropped idea', { state: 'cancelled' }),
  task(205, 20, 5, 'Tidy the branches', estimate(0.5, 0.1)),
]

/** `item_id` waits for `other_id`. */
const depends = (itemId, otherId) => ({ id: itemId * 1000 + otherId, kind: 'depends', item_id: itemId, other_id: otherId, external_db: null })

export const RUN_LINKS = [
  depends(102, 101),
  depends(103, 102),
  // two prerequisites
  depends(112, 102),
  depends(112, 111),
  // a prerequisite that was cancelled holds nothing back
  depends(205, 204),
]

export const book = (items = RUN_ITEMS, links = RUN_LINKS) => ({ name: 'personal', items, links, health_advice: {} })

export const response = (items = RUN_ITEMS, links = RUN_LINKS) => ({ ok: true, machine: 'work', agents: { agent_a: 'Alpha' }, peer_agents: {}, today: TODAY, books: [book(items, links)] })

/** The rows with `changes` (by id) laid over them. */
export const changed = (changes, items = RUN_ITEMS) => items.map((item) => (changes[item.id] ? { ...item, ...changes[item.id] } : item))

export const started = (extra = {}) => ({ at: '2026-12-12T09:00:00+09:00', done_event_id: null, seen: false, stuck: false, ...extra })

export const key = (id) => `personal:${id}`
