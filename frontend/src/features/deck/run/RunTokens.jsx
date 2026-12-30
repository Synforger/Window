// The tokens of the head, account by account. While rows are picked: what they are estimated to cost and what the account's 7-day window has left before and
// after what the rows are still to cost. While they run: what they have cost so far against the estimate. Used by `PickHead.jsx` and `RunningHead.jsx`.

import { accountName, shareText } from '../accountUse.js'
import { pctText } from '../listFormat.js'

/** What the window has left once the rows are done: the share they are still to cost taken off, or the words for one that cannot be converted. */
function afterText(remaining, rest, t) {
  if (rest?.pct === null) return t('deck.share_unconvertible')
  return pctText(remaining - (rest?.pct ?? 0))
}

/** @param {{ tokens: import('../accountUse.js').AccountShare[], left: import('../accountUse.js').AccountShare[], outlook: { accounts: object[] } | null, t: Function }} props */
export function EstimatedTokens({ tokens, left, outlook, t }) {
  return tokens.map(({ account, pct }) => {
    const remaining = outlook?.accounts.find((entry) => entry.account === account)?.remaining_pct
    const rest = left.find((entry) => entry.account === account)
    return (
      <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
        {t('deck.run_tokens', { account: accountName(account, t) })} <b>{pct === null ? t('deck.share_unconvertible') : t('deck.run_about', { value: pctText(pct) })}</b>
        {typeof remaining === 'number' && ` ${t('deck.run_remaining', { before: pctText(remaining), after: afterText(remaining, rest, t) })}`}
      </span>
    )
  })
}

/** @param {{ planned: import('../accountUse.js').AccountShare[], spent: import('../accountUse.js').AccountShare[], t: Function }} props */
export function SpentTokens({ planned, spent, t }) {
  const accounts = [...new Set([...planned, ...spent].map((entry) => entry.account))]
  const of = (list, account) => {
    const found = list.find((entry) => entry.account === account)
    return found ? shareText(found, t) : '—'
  }
  return accounts.map((account) => (
    <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
      {t('deck.run_tokens', { account: accountName(account, t) })} <b>{of(spent, account)}</b> {t('deck.run_planned', { value: of(planned, account) })}
    </span>
  ))
}
