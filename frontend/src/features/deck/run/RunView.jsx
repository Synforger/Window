// "Running", the view beside the table, the kanban and the gantt: every started row in one place, in rails. A rail can be stopped, a done card shows its
// result, and a rail whose rows are all done goes down to "Done", where it is marked looked at and leaves. Used by `table/RowsView.jsx`.

import { useEffect, useMemo, useRef, useState } from 'react'
import { useT } from '../../../i18n/t.js'
import { useIsWide } from '../../../_common/useIsWide.js'
import { flatBooks } from '../splitScope.js'
import { hasSeveralAgents } from '../tierId.js'
import { useBoard } from '../useBoard.js'
import { seeResults, stopRows } from './runActions.js'
import RunningCard from './RunningCard.jsx'
import { runningPlan } from './runningPlan.js'
import RunningHead from './RunningHead.jsx'
import RunRail from './RunRail.jsx'
import RunRefused from './RunRefused.jsx'
import RunResult from './RunResult.jsx'
import { indexRows } from './runRows.js'
import './Run.css'

// The height `Run.css` gives a card of "Running", px: one line more than a card of the picking, for why the row was started.
const RUNNING_CARD_HEIGHT = 100

/** From this width of the view a rail's label stands at its left. */
const SIDE_LABEL_PX = 640
/** How often the times on the screen are worked out again. */
const CLOCK_MS = 60_000

function useClock() {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), CLOCK_MS)
    return () => clearInterval(timer)
  }, [])
  return now
}

export default function RunView() {
  const t = useT()
  const { loaded, books, machines, readFailure, reload } = useBoard()
  const index = useMemo(() => indexRows(books), [books])
  const withAgent = useMemo(() => hasSeveralAgents(flatBooks({ books, machines })), [books, machines])
  const now = useClock()
  const plan = useMemo(() => runningPlan(index, now), [index, now])
  const [selected, setSelected] = useState(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const ref = useRef(null)
  const narrow = !useIsWide(ref, SIDE_LABEL_PX)

  const act = async (words, action) => {
    setBusy(true)
    setFailure(null)
    try {
      await action()
    } catch (error) {
      setFailure(t(words, { code: error?.code || 'unknown' }))
    } finally {
      setBusy(false)
    }
  }
  const rowsOf = (keys) => keys.map((key) => index.get(key))
  const openOf = (lane) => lane.members.filter((key) => plan.cards.get(key).status !== 'done')
  const stop = (keys) => act('deck.run_stop_failed', () => stopRows(rowsOf(keys)))
  const see = (lanes) => act('deck.run_seen_failed', () => seeResults(rowsOf(lanes.flatMap((lane) => lane.members))))

  const card = (key, style) => (
    <RunningCard key={key} card={plan.cards.get(key)} t={t} now={now} withAgent={withAgent} style={style} isOpen={selected === key} onResult={(picked) => setSelected((was) => (was === picked ? null : picked))} />
  )
  const railOf = (lane, button) => {
    const statuses = lane.members.map((key) => plan.cards.get(key).status)
    const done = statuses.filter((status) => status === 'done').length
    const word = statuses.includes('stuck') ? 'deck.run_lane_stuck' : statuses.includes('ask') ? 'deck.run_lane_ask' : lane.solo ? 'deck.run_alone' : lane.done ? 'deck.run_lane_over' : 'deck.run_lane_going'
    return (
      <div key={lane.id}>
        <RunRail
          rail={lane.rail}
          keys={lane.keys}
          narrow={narrow}
          renderCard={card}
          cardHeight={RUNNING_CARD_HEIGHT}
          isLit={(key) => plan.cards.get(key).status === 'done'}
          label={<><b>{t('deck.run_lane_done', { done, total: lane.members.length })}</b><span>{t(word)}</span>{button}</>}
        />
        {lane.keys.includes(selected) && plan.cards.get(selected).status === 'done' && <RunResult item={index.get(selected).item} t={t} onClose={() => setSelected(null)} />}
      </div>
    )
  }

  return (
    <div className={`deck-run-view${narrow ? ' deck-run-narrow' : ''}`} ref={ref} data-testid="deck-run-view">
      {readFailure && (
        <div className="deck-read-failure" role="alert" data-testid="deck-read-failure">
          <span>{t('deck.read_failed')}</span>
          <button type="button" className="deck-choice" onClick={reload} data-testid="deck-retry">{t('deck.retry')}</button>
        </div>
      )}
      {!loaded && !readFailure && <span className="dim" data-testid="deck-loading">{t('deck.loading')}</span>}
      {failure && <p className="deck-run-failure" role="alert" data-testid="deck-run-failed">{failure}</p>}
      <RunRefused t={t} />
      {loaded && plan.counts.total === 0 && <p className="deck-run-empty" data-testid="deck-run-empty">{t('deck.run_empty')}</p>}
      {plan.counts.total > 0 && <RunningHead plan={plan} now={now} busy={busy} t={t} onStop={() => stop(plan.lanes.flatMap(openOf))} />}
      {plan.lanes.map((lane) => railOf(lane, (
        <button type="button" className="deck-choice deck-run-small deck-run-stop" disabled={busy} onClick={() => stop(openOf(lane))} data-testid="deck-run-stop-rail">{t('deck.run_stop')}</button>
      )))}
      {plan.finished.length > 0 && (
        <section className="deck-run-finished" data-testid="deck-run-finished">
          <div className="deck-run-finished-head">
            <h3>{t('deck.run_finished')}</h3>
            <button type="button" className="deck-choice deck-run-small" disabled={busy} onClick={() => see(plan.finished)} data-testid="deck-run-seen-all">{t('deck.run_seen_all')}</button>
          </div>
          {plan.finished.map((lane) => railOf(lane, (
            <button type="button" className="deck-choice deck-run-small" disabled={busy} onClick={() => see([lane])} data-testid="deck-run-seen">{t('deck.run_seen')}</button>
          )))}
        </section>
      )}
    </div>
  )
}
