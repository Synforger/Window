// The tokens of the head, account by account. While rows are picked: what they are estimated to cost and what the account's 7-day window has left before and
// after. While they run: what they have cost so far against the estimate. Used by `PickHead.jsx` and `RunningHead.jsx`.

import { pctText } from '../listFormat.js'

const nameOf = (account, t) => account ?? t('deck.run_account_unknown')

/** @param {{ tokens: { account: string | null, pct: number }[], outlook: { accounts: object[] } | null, t: Function }} props */
export function EstimatedTokens({ tokens, outlook, t }) {
  return tokens.map(({ account, pct }) => {
    const left = outlook?.accounts.find((entry) => entry.account === account)?.remaining_pct
    return (
      <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
        {t('deck.run_tokens', { account: nameOf(account, t) })} <b>{t('deck.run_about', { value: pctText(pct) })}</b>
        {typeof left === 'number' && ` ${t('deck.run_remaining', { before: pctText(left), after: pctText(left - pct) })}`}
      </span>
    )
  })
}

/** @param {{ planned: { account: string | null, pct: number }[], spent: { account: string | null, pct: number }[], t: Function }} props */
export function SpentTokens({ planned, spent, t }) {
  const accounts = [...new Set([...planned, ...spent].map((entry) => entry.account))]
  const of = (list, account) => {
    const found = list.find((entry) => entry.account === account)
    return found ? pctText(found.pct) : '—'
  }
  return accounts.map((account) => (
    <span key={account ?? ''} className="deck-run-fact" data-testid="deck-run-tokens">
      {t('deck.run_tokens', { account: nameOf(account, t) })} <b>{of(spent, account)}</b> {t('deck.run_planned', { value: of(planned, account) })}
    </span>
  ))
}
