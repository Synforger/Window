// The tokens of the head, account by account. While rows are picked: what they are estimated to cost, beside what the account's 7-day window has left and what
// is planned to be spent of it yet. While they run: what they have cost so far against the estimate. Used by `PickHead.jsx` and `RunningHead.jsx`.

import { accountName, shareText } from '../accountUse.js'
import { pctText } from '../listFormat.js'
import { accountCells, plannedText } from '../outlookData.js'

/** @param {{ tokens: import('../accountUse.js').AccountShare[], outlook: { accounts: object[] } | null, t: Function }} props */
export function EstimatedTokens({ tokens, outlook, t }) {
  return tokens.map(({ account, pct }) => {
    const entry = outlook?.accounts.find((found) => found.account === account)
    const cells = entry ? accountCells(entry) : null
    return (
      <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
        {t('deck.run_tokens', { account: accountName(account, t) })} <b>{pct === null ? t('deck.share_unconvertible') : t('deck.run_about', { value: pctText(pct) })}</b>
        {cells?.remaining && ` ${t('deck.run_remaining', { remaining: cells.remaining, planned: plannedText(cells, t) })}`}
      </span>
    )
  })
}

// From this % on, the head of "Running" writes no decimals.
const WHOLE_FROM_PCT = 10

/** `24%`, and `0.30%` below ten, where the decimals still tell two runs apart. */
const headPct = (pct) => (pct >= WHOLE_FROM_PCT ? `${Math.round(pct)}%` : pctText(pct))

/**
 * One line of spent against planned for each account; the account is named only when there are two or more.
 * @param {{ planned: import('../accountUse.js').AccountShare[], spent: import('../accountUse.js').AccountShare[], t: Function }} props
 */
export function SpentTokens({ planned, spent, t }) {
  const accounts = [...new Set([...planned, ...spent].map((entry) => entry.account))]
  const of = (list, account) => {
    const found = list.find((entry) => entry.account === account)
    return found ? shareText(found, t, headPct) : '—'
  }
  return accounts.map((account) => (
    <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
      {accounts.length > 1 ? t('deck.run_spent_of', { account: accountName(account, t) }) : t('deck.run_spent')} <b>{of(spent, account)}</b> {t('deck.run_planned', { value: of(planned, account) })}
    </span>
  ))
}
