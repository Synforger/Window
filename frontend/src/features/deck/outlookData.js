// What the 7-day outlook band says of each account, worked out from `GET /deck/operator/outlook`. No screen, no request.
//
// An account has `planned_open` (what the rows due in its window and not done yet are estimated at), `actual` (what the same rows
// have cost) and `remaining_pct` (what is left of the window), with `over` true when the first is more than the last. Every figure
// is a share of that account's 7-day window in %, counted up to the time the window resets; no hours are shown.

/** @typedef {import('../../../../contracts/_generated/http-endpoints.ts').GetDeckOperatorOutlookResponse['accounts'][number]} Account */

const PCT_DIGITS = 2
const STALE_AFTER_MS = 60 * 60 * 1000

const pad = (number) => String(number).padStart(2, '0')

/** `12/16 18:00` (the device's time) for an ISO time, or null when there is none. */
export function resetLabel(iso) {
  if (!iso) return null
  const time = new Date(iso)
  if (Number.isNaN(time.getTime())) return null
  return `${time.getMonth() + 1}/${time.getDate()} ${pad(time.getHours())}:${pad(time.getMinutes())}`
}

/** When the other machine's account table was last received, as `resetLabel` writes it, only when that is older than an hour; null otherwise (`accounts_read_at` of each book's picture, null for a book that needs none). */
export function staleAccountsRead(books, now) {
  const read = books.map((book) => Date.parse(book.accounts_read_at ?? '')).filter((time) => !Number.isNaN(time))
  if (read.length === 0) return null
  const oldest = Math.min(...read)
  return now - oldest > STALE_AFTER_MS ? resetLabel(new Date(oldest).toISOString()) : null
}

export const formatPct = (pct) => `${pct.toFixed(PCT_DIGITS)}%`

/** `4.20%`: the % of the account's window the head and the children take. */
export function describeFigures(block) {
  return formatPct((block?.head_pct || 0) + (block?.children_pct || 0))
}

/**
 * The cells of one account's card.
 * @param {Account} account
 * @returns {{ name: string, reset: string | null, planned: string, actual: string, remaining: string | null, over: boolean, isPartial: boolean }} `isPartial`: some of what is planned cannot be turned into this account's % and is not in `planned`
 */
export function accountCells(account) {
  return {
    name: account.account,
    reset: resetLabel(account.window_end),
    planned: describeFigures(account.planned_open),
    actual: describeFigures(account.actual),
    remaining: typeof account.remaining_pct === 'number' ? formatPct(account.remaining_pct) : null,
    over: account.over === true,
    isPartial: account.unknown === true,
  }
}
