// Shares of the 7-day window added up account by account: a row's head share goes to the account its tab runs on and its children's share to the account
// its children run on, and shares of two accounts are never added together. A row that does not say its accounts is counted apart (`account` null). Pure.

const ESTIMATE = ['estimate_head_pct', 'estimate_children_pct']
const ACTUAL = ['actual_head_pct', 'actual_children_pct']
const SIDES = ['head', 'child']

function sums(items, names) {
  const found = new Map()
  for (const item of items) {
    names.forEach((name, at) => {
      const value = item[name]
      if (value === null || value === undefined) return
      const account = item.accounts?.[SIDES[at]] ?? null
      found.set(account, (found.get(account) ?? 0) + value)
    })
  }
  // by name, the share of no known account last
  return [...found].map(([account, pct]) => ({ account, pct })).sort((a, b) => (a.account === null) - (b.account === null) || String(a.account).localeCompare(String(b.account)))
}

/** @returns {{ account: string | null, pct: number }[]} what the rows are estimated to cost */
export const estimatedByAccount = (items) => sums(items, ESTIMATE)

/** @returns {{ account: string | null, pct: number }[]} what the rows have cost so far */
export const spentByAccount = (items) => sums(items, ACTUAL)
