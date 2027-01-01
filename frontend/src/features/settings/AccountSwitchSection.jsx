// The top of the settings screen: one press switches every tab of an agent (or of all of them) to an account. A row for
// each agent the settings name, and one for all of them when there are two or more; on it how many tabs run on each
// account, and a button for each account with its 7-day usage. There is no save button and no confirmation; the button
// of the account the row is on cannot be pressed, except while the last switch has tabs that failed or stopped at their
// start, or while tabs bound to the row's agent are still on another account, so that the rest can be moved by another
// press. The tabs move after the answer: the pressed row shows how many
// have moved, what was left, and the tabs that failed or stopped at their start, each of which a press opens. Moves still
// under way when the screen is opened again show above the rows. Shows nothing while the settings name no agent.
import { useEffect, useRef, useState } from 'react'
import { isWindowCurrent } from '../../_common/usageWindow.js'
import { useT } from '../../i18n/t.js'
import { fetchSwitchProgress } from './settingsApi.js'

const ALL_KEY = '*'
// How often the progress of the moves is asked for while they are under way
const PROGRESS_EVERY_MS = 1500

/** → [the progress of the moves, follow(progress)]: `first` as it was read, or the one a switch answered with
 *  (`follow`), then asked for until they are done. `onSettled()` is called when they get done, so that the counts of
 *  the tabs are read again. */
function useProgress(first, onSettled) {
  const [progress, setProgress] = useState(first)
  const [read, setRead] = useState(first)
  if (read !== first) {
    setRead(first)
    setProgress(first)
  }
  const settled = useRef(onSettled)
  useEffect(() => {
    settled.current = onSettled
  }, [onSettled])
  const waiting = progress !== null && !progress.done
  useEffect(() => {
    if (!waiting) return undefined
    const controller = new AbortController()
    const timer = setInterval(async () => {
      try {
        const next = await fetchSwitchProgress(controller.signal)
        if (controller.signal.aborted) return
        setProgress(next)
        if (next === null || next.done) settled.current?.()
      } catch { /* the next look asks again */ }
    }, PROGRESS_EVERY_MS)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [waiting])
  return [progress, setProgress]
}

/** The row that stands for all the agents: their tabs added up, on an account only when each of them is on it. */
function rowOfAll(agents, name) {
  const tabs = {}
  for (const agent of agents) {
    for (const [account, count] of Object.entries(agent.tabs)) tabs[account] = (tabs[account] ?? 0) + count
  }
  const account = agents.every(agent => agent.account === agents[0].account) ? agents[0].account : null
  const boundLeft = agents.reduce((sum, agent) => sum + (agent.bound_left ?? 0), 0)
  return { key: ALL_KEY, name, ids: agents.map(agent => agent.id), account, tabs, boundLeft }
}

/** `view` = the answer of GET /settings, `nowSeconds` when it was read. onSwitch(agentIds, account) →
 *  { ok, answer } or { ok: false, reasons }; onSettled() reads the settings again; onOpenTab(id) shows a tab. */
export default function AccountSwitchSection({ view, nowSeconds, onSwitch, onSettled, onOpenTab }) {
  const t = useT()
  const [press, setPress] = useState(null)   // { key, saving, result } of the row pressed last
  const [progress, follow] = useProgress(view.account_switch?.progress ?? null, onSettled)
  const agents = view.account_switch?.agents ?? []
  if (agents.length === 0 || view.accounts.length < 2) return null
  const leftOver = press === null && progress !== null
    && (!progress.done || progress.failed.length > 0 || progress.stuck.length > 0)

  const unfinished = progress !== null && (progress.failed.length > 0 || progress.stuck.length > 0)

  const rows = agents.map(agent => ({
    key: agent.id, name: agent.display_name, ids: [agent.id], account: agent.account, tabs: agent.tabs,
    boundLeft: agent.bound_left ?? 0,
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
    if (result.ok) follow(result.answer.progress)
    setPress({ key: row.key, saving: false, result })
  }

  return (
    <section className="settings-section" data-testid="settings-switch">
      <h3>{t('settings.switch.title')}</h3>
      {leftOver && <div className="settings-card"><Moves progress={progress} onOpenTab={onOpenTab} /></div>}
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
                  disabled={(current && !unfinished && row.boundLeft === 0) || press?.saving === true} aria-pressed={current} onClick={() => switchRow(row, account.id)}
                  data-testid={`settings-switch-${row.key}-${account.id}`}>
                  <span>{nameOf(account)}</span>
                  <span className="settings-switch-usage">{sevenDayOf(account)}</span>
                </button>
              )
            })}
          </div>
          {press?.key === row.key && <Outcome press={press} progress={progress} onOpenTab={onOpenTab} />}
        </div>
      ))}
    </section>
  )
}

function Outcome({ press, progress, onOpenTab }) {
  const t = useT()
  if (press.saving) return <div className="settings-note" role="status">{t('settings.switch.working')}</div>
  const { result } = press
  if (!result.ok) return <div className="settings-error" role="alert">{result.reasons.join('\n')}</div>
  return (
    <div className="settings-block" role="status" data-testid="settings-switch-result">
      {progress && <Moves progress={progress} onOpenTab={onOpenTab} />}
      <div className="settings-note">{t('settings.switch.result', result.answer.applied)}</div>
      {result.answer.applied.asleep > 0 && (
        <div className="settings-note">{t('settings.switch.asleep', result.answer.applied)}</div>
      )}
      {result.answer.unchecked.map(name => (
        <div key={name} className="settings-note warn">{t(`settings.switch.unchecked_${name}`)}</div>
      ))}
    </div>
  )
}

function Moves({ progress, onOpenTab }) {
  const t = useT()
  const counts = { moved: progress.moved, total: progress.total, failed: progress.failed.length }
  return (
    <div className="settings-block" data-testid="settings-switch-moves">
      <div className={`settings-note${progress.done && counts.failed === 0 && progress.stuck.length === 0 ? ' ok' : ''}`}>
        {t('settings.switch.progress', counts)}
      </div>
      {!progress.done && <div className="settings-note">{t('settings.switch.moving')}</div>}
      {['stuck', 'failed'].map(kind => progress[kind].length > 0 && (
        <div key={kind} className="settings-block" data-testid={`settings-switch-${kind}`}>
          <div className="settings-note warn">{t(`settings.switch.${kind}`)}</div>
          {progress[kind].map(tab => (
            <button key={tab.id} type="button" className="modal-edit-btn settings-switch-tab" onClick={() => onOpenTab(tab.id)}>
              {tab.title}
            </button>
          ))}
        </div>
      ))}
    </div>
  )
}
