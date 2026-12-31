// The words for who holds a row, who owns it and whom it waits for, made here and nowhere else: the operator is "You", a tier is its name ("AP / Deck"), a
// person or anyone outside is as written. No screen, no request.

import { isTierId, parseTierId, tierLabel } from './tierId.js'

const OPERATOR = 'operator'

/** Whether a name as a row keeps it says the operator, however it is capitalised or spaced. */
export const isOperatorName = (text) => typeof text === 'string' && text.trim().toLowerCase() === OPERATOR

/**
 * @param {import('./boardData.js').Item} item
 * @param {import('./tierId.js').Tier | null} tier the tier the row stands in (`tierResolver`)
 * @returns {{ kind: 'operator' } | { kind: 'person', name: string } | { kind: 'tier', tier: import('./tierId.js').Tier } | null} null for a row held by nobody
 */
export function holderOf(item, tier) {
  if (isOperatorName(item.assignee)) return { kind: 'operator' }
  // a tier is named by the tier the row stands in, so only a person is named by the field itself
  if (item.assignee && !parseTierId(item.assignee)) return { kind: 'person', name: item.assignee }
  return tier ? { kind: 'tier', tier } : null
}

/** The words of a holder: "You" (`deck.assignee_operator`), the person's name, or the tier's name (the agent in front only when `withAgent`; `machine` is the machine of a row of another machine, whose table names its agents). */
export function holderText(holder, { t, withAgent, machine = null }) {
  if (holder.kind === 'operator') return t('deck.assignee_operator')
  if (holder.kind === 'person') return holder.name
  return tierLabel(holder.tier, { withAgent, machine })
}

/**
 * The words of one name as a field of a row or a line of its record keeps it (`assignee`, `owner`, `waiting_on`, the writer): the operator and a tier id are
 * named as `holderText` names them, any other text is as written, a colon in it too; empty for no name.
 */
export function whoText(text, { t, withAgent, machine = null }) {
  if (!text) return ''
  if (isOperatorName(text)) return holderText({ kind: 'operator' }, { t })
  return isTierId(text) ? holderText({ kind: 'tier', tier: parseTierId(text) }, { t, withAgent, machine }) : text
}
