// What rows are estimated to cost, have cost and have left, added up account by account (`../accountUse.js`: shares of two accounts are never added together). Pure.
// Used by `pickPlan.js` and `runningPlan.js`.

import { byAccount, estimateShares, leftShares, spentShares } from '../accountUse.js'

const sumsOf = (items, shares) => byAccount(items.flatMap(shares))

/** @returns {import('../accountUse.js').AccountShare[]} what the rows are estimated to cost */
export const estimatedByAccount = (items) => sumsOf(items, estimateShares)

/** @returns {import('../accountUse.js').AccountShare[]} what the rows have cost so far */
export const spentByAccount = (items) => sumsOf(items, spentShares)

/** @returns {import('../accountUse.js').AccountShare[]} what the rows are still to cost */
export const leftByAccount = (items) => sumsOf(items, leftShares)
