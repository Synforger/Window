// The top of the settings screen: one press switches every tab of an agent (or of all of them) to an account. A row for
// each agent the settings name, and one for all of them when there are two or more; on it how many tabs run on each
// account, and a button for each account with its 7-day usage. There is no save button and no confirmation; the button
// of the account the row is on cannot be pressed. What the press did shows on the pressed row. Shows nothing while the
// settings name no agent.
import { useState } from 'react'
import { isWindowCurrent } from '../../_common/usageWindow.js'
import { useT } from '../../i18n/t.js'

const ALL_KEY = '*'

/** The row that stands for all the agents: their tabs added up, on an account only when each of them is on it. */
function rowOfAll(agents, name) {
  const tabs = {}
  for (const agent of agents) {
    for (const [account, count] of Object.entries(agent.tabs)) tabs[account] = (tabs[account] ?? 0) + count
  }
  const account = agents.every(agent => agent.account === agents[0].account) ? agents[0].account : null
  return { key: ALL_KEY, name, ids: agents.map(agent => agent.id), account, tabs }
}

/** `view` = the answer of GET /settings, `nowSeconds` when it was read. onSwitch(agentIds, account) →
 *  { ok, answer } or { ok: false, reasons }. */
export default function AccountSwitchSection({ view, nowSeconds, onSwitch }) {
  const t = useT()
  const [press, setPress] = useState(null)   // { key, saving, result } of the row pressed last
  const agents = view.account_switch?.agents ?? []
  if (agents.length === 0 || view.accounts.length < 2) return null

  const rows = agents.map(agent => ({
    key: agent.id, name: agent.display_name, ids: [agent.id], account: agent.account, tabs: agent.tabs,
  }))
  if (agents.length > 1) {
    rows.push(rowOfAll(agents, t(agents.length === 2 ? 'settings.switch.both' : 'settings.switch.all')))
  }
  const nameOf = account => account.display_name || account.id
  const sevenDayOf = ({ usage }) => isWindowCurrent(usage?.seven_day_pct, usage?.seven_day_resets_at, nowSeconds)
    ? t('settings.switch.seven_day', { pct: Math.round(usage.seven_day_pct) })
    : t('settings.switch.seven_day_none')

  const switchRow = async (row, account) => {
    setPress({ key: row.key, saving: true, result: null })
    let result
    try {
      result = await onSwitch(row.ids, account)
    } catch (e) {
      result = { ok: false, reasons: [String(e?.message || e)] }
    }
    setPress({ key: row.key, saving: false, result })
  }

  return (
    <section className="settings-section" data-testid="settings-switch">
      <h3>{t('settings.switch.title')}</h3>
      {rows.map(row => (
        <div key={row.key} className="settings-card" data-testid={`settings-switch-${row.key}`}>
          <header className="settings-card-head">
            <span className="settings-card-name">{row.name}</span>
          </header>
          <div className="settings-note" data-testid="settings-switch-counts">
            {view.accounts.map(account => t('settings.switch.count', { account: nameOf(account), count: row.tabs[account.id] ?? 0 }))
              .join(' ・ ')}
          </div>
          <div className="settings-switch-buttons">
            {view.accounts.map(account => {
              const current = row.account === account.id
              return (
                <button key={account.id} type="button" className={`modal-edit-btn settings-switch-button${current ? ' current' : ''}`}
                  disabled={current || press?.saving === true} aria-pressed={current} onClick={() => switchRow(row, account.id)}
                  data-testid={`settings-switch-${row.key}-${account.id}`}>
                  <span>{nameOf(account)}</span>
                  <span className="settings-switch-usage">{sevenDayOf(account)}</span>
                </button>
              )
            })}
          </div>
          {press?.key === row.key && <Outcome press={press} />}
        </div>
      ))}
    </section>
  )
}

function Outcome({ press }) {
  const t = useT()
  if (press.saving) return <div className="settings-note" role="status">{t('settings.switch.working')}</div>
  const { result } = press
  if (!result.ok) return <div className="settings-error" role="alert">{result.reasons.join('\n')}</div>
  return (
    <div role="status" data-testid="settings-switch-result">
      <div className="settings-note ok">{t('settings.switch.result', result.answer.applied)}</div>
      {result.answer.unchecked.map(name => (
        <div key={name} className="settings-note warn">{t(`settings.switch.unchecked_${name}`)}</div>
      ))}
    </div>
  )
}
