// What a row is estimated at, has cost and has left, account by account: shares of the 7-day window of each account, read from `account_use` of the row, and the words that write them.
// Shares of two accounts are never added together. A share that cannot be converted (`pct` null) stays unknown in any sum it is part of, and an assumed one keeps its mark.
// A row without `account_use` (a backend that does not send it) is read from its % fields and its `accounts`. No screen, no request.
// Used by the run heads (`run/tokenSums.js`, `run/RunTokens.jsx`), the sheet (`sheetFields.js`), the page of a row (`pages/PageProgress.jsx`), and the table and kanban.

import { labelOr } from './labelOr.js'
import { pctText } from './listFormat.js'

export const SIDES = ['head', 'children']
const SEPARATOR = ' · '
// between the name of an account and its share, so that a narrow line never breaks them apart
const NO_BREAK = '\u00a0'
// the side of `account_use` and the key of `accounts` that holds its account
const ACCOUNT_KEYS = { head: 'head', children: 'child' }

/** @typedef {{ side?: string, account: string | null, pct: number | null, assumed?: boolean }} Share `pct` is null when it cannot be converted to the account */
/** @typedef {{ account: string | null, pct: number | null, assumed?: boolean }} AccountShare */

/** The shares the % fields of a row give, one for each side that is written. */
const fieldShares = (item, prefix) => SIDES.flatMap((side) => {
  const pct = item[`${prefix}_${side}_pct`]
  return pct === null || pct === undefined ? [] : [{ side, account: item.accounts?.[ACCOUNT_KEYS[side]] ?? null, pct }]
})

/** @returns {Share[]} what the row is estimated to cost */
export const estimateShares = (item) => item.account_use?.estimate ?? fieldShares(item, 'estimate')

/** @returns {Share[]} what the row has cost so far */
export const spentShares = (item) => item.account_use?.spent ?? fieldShares(item, 'actual')

/** @returns {Share[]} what the row is still to cost (the whole estimate for a row without `account_use`) */
export const leftShares = (item) => item.account_use?.left ?? fieldShares(item, 'estimate')

/**
 * The shares added up account by account, by the name of the account, the share of no known account last.
 * @param {Share[]} shares
 * @returns {AccountShare[]}
 */
export function byAccount(shares) {
  const found = new Map()
  for (const { account, pct, assumed } of shares) {
    const was = found.get(account) ?? { account, pct: 0 }
    const sum = { account, pct: was.pct === null || pct === null ? null : was.pct + pct }
    if (was.assumed || assumed) sum.assumed = true
    found.set(account, sum)
  }
  return [...found.values()].sort((a, b) => (a.account === null) - (b.account === null) || String(a.account).localeCompare(String(b.account)))
}

/** The name the screen calls an account by. */
export const accountName = (account, t) => (account === null ? t('deck.run_account_unknown') : labelOr(t, `deck.account_${account}`, account))

/** `0.30%`, the same marked as assumed, or the words for a share that cannot be converted. @param {AccountShare} share */
export function shareText({ pct, assumed }, t) {
  if (pct === null) return t('deck.share_unconvertible')
  return assumed ? t('deck.share_assumed', { value: pctText(pct) }) : pctText(pct)
}

/** `Personal 0.30% · Company 0.10%`; an empty text for no share at all. @param {Share[]} shares */
export const sharesText = (shares, t) => byAccount(shares).map((share) => `${accountName(share.account, t)}${NO_BREAK}${shareText(share, t)}`).join(SEPARATOR)

/** What was spent against what was estimated, for a bar: only when both are of one and the same account and known, else null. */
function comparison(estimate, spent) {
  const [whole, ...others] = byAccount(estimate)
  if (!whole || others.length > 0 || whole.pct === null) return null
  const parts = byAccount(spent)
  if (parts.some((part) => part.account !== whole.account || part.pct === null)) return null
  return { part: parts[0]?.pct ?? 0, whole: whole.pct }
}

/**
 * The estimate and the actual of a row that has a progress, as words, and the two numbers of its bar. The progress of the backend says whether the row shows an estimate; its one figure of each is written only
 * for a row without `account_use`.
 * @param {object} item the row
 * @param {{ estimate_pct: number | null, actual_pct: number | null }} progress
 * @returns {{ estimate: string | null, actual: string | null, bar: { part: number, whole: number } | null }}
 */
export function progressFigures(item, progress, t) {
  const { estimate_pct: estimate, actual_pct: actual } = progress
  if (estimate === null || estimate === undefined) return { estimate: null, actual: null, bar: null }
  if (!item.account_use) {
    return { estimate: pctText(estimate), actual: actual === null || actual === undefined ? null : pctText(actual), bar: { part: actual ?? 0, whole: estimate } }
  }
  const use = item.account_use
  return { estimate: sharesText(use.estimate, t) || null, actual: sharesText(use.spent, t) || null, bar: comparison(use.estimate, use.spent) }
}
