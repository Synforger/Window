// The panel under the table while rows are picked: the head with the figures, and the picked rows in rails, the ones joined to nothing last in one. Its height
// is changed by dragging its upper edge, or with "Widen" to the whole view. Used by `RunPanel.jsx`.

import { useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useT } from '../../../i18n/t.js'
import { useIsWide } from '../../../_common/useIsWide.js'
import { getSnapshot as getBoard, subscribe as subscribeBoard } from '../boardState.js'
import { useSeats } from '../seatState.js'
import { RUN } from '../table/viewShape.js'
import PickCard from './PickCard.jsx'
import PickHead from './PickHead.jsx'
import { pickPlan } from './pickPlan.js'
import { setBig, setHeight, setRefused, stopPicking, usePick } from './pickState.js'
import { startRun } from './runActions.js'
import RunRail from './RunRail.jsx'
import RunRefused from './RunRefused.jsx'
import { spanText } from './runText.js'
import { useRunIndex } from './useRunIndex.js'
import './Run.css'

/** From this width of the panel a rail's label stands at its left. */
const SIDE_LABEL_PX = 640
/** The least height the panel is dragged to, and what is left of the view over it, px. */
const LEAST_PX = 120
const LEFT_OVER_PX = 100

function railLabel(rail, isLongest, t) {
  const time = rail.hours > 0 ? t('deck.run_about', { value: spanText(rail.hours, t) }) : rail.allStopped ? t('deck.run_rail_blocked') : t('deck.run_rail_unestimated')
  return (
    <>
      <b>{time}</b>
      <span>{t('deck.run_rail_size', { count: rail.picked.length, steps: rail.steps })}</span>
      {isLongest && <em>{t('deck.run_rail_longest')}</em>}
    </>
  )
}

export default function PickPanel() {
  const t = useT()
  const { picked, big, height } = usePick()
  const index = useRunIndex()
  const { outlook } = useSyncExternalStore(subscribeBoard, getBoard)
  const { choose } = useSeats()
  const plan = useMemo(() => pickPlan(index, picked), [index, picked])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const panelRef = useRef(null)
  const drag = useRef(null)
  const narrow = !useIsWide(panelRef, SIDE_LABEL_PX)

  const run = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const { started, refused } = await startRun(plan.picked.map((key) => index.get(key)))
      setRefused(refused)
      if (started > 0) {
        stopPicking()
        choose({ taskView: RUN })
      }
    } catch (error) {
      setFailure(error?.code || 'unknown')
    } finally {
      setBusy(false)
    }
  }
  const grab = (event) => {
    drag.current = { y: event.clientY, height: panelRef.current.offsetHeight }
    event.currentTarget.setPointerCapture?.(event.pointerId)
  }
  const pull = (event) => {
    if (!drag.current) return
    const most = (panelRef.current.parentElement?.clientHeight || window.innerHeight) - LEFT_OVER_PX
    setHeight(Math.max(LEAST_PX, Math.min(most, drag.current.height + drag.current.y - event.clientY)))
  }
  const drop = () => { drag.current = null }

  const card = (key, style) => <PickCard key={key} card={plan.cards.get(key)} t={t} style={style} />
  const aloneStartAtOnce = plan.alone.every((key) => plan.cards.get(key).atOnce)
  return (
    <section
      ref={panelRef}
      className={`deck-run-panel${big ? ' deck-run-panel-big' : ''}${narrow ? ' deck-run-narrow' : ''}`}
      style={!big && height ? { height } : undefined}
      aria-label={t('deck.run_panel')}
      data-testid="deck-run-panel"
    >
      <div className="deck-run-grip" role="separator" aria-orientation="horizontal" title={t('deck.run_grip')} onPointerDown={grab} onPointerMove={pull} onPointerUp={drop} onPointerCancel={drop} data-testid="deck-run-grip" />
      <PickHead summary={plan.summary} outlook={outlook} big={big} busy={busy} t={t} onBig={() => setBig(!big)} onRun={run} />
      <div className="deck-run-body">
        {failure && <p className="deck-run-failure" role="alert" data-testid="deck-run-failed">{t('deck.run_failed', { code: failure })}</p>}
        <RunRefused t={t} />
        {plan.picked.length === 0 && <p className="deck-run-empty">{t('deck.run_empty_pick')}</p>}
        {plan.rails.map((rail, at) => (
          <RunRail key={rail.keys.join('|')} rail={rail} keys={rail.keys} narrow={narrow} renderCard={card} isLongest={at === 0 && rail.hours > 0} label={railLabel(rail, at === 0 && rail.hours > 0, t)} />
        ))}
        {plan.alone.length > 0 && (
          <RunRail
            rail={null}
            keys={plan.alone}
            narrow={narrow}
            renderCard={card}
            label={<><b>{t('deck.run_count', { count: plan.alone.length })}</b><span>{t('deck.run_alone')}</span>{aloneStartAtOnce && <span>{t('deck.run_alone_at_once')}</span>}</>}
          />
        )}
      </div>
    </section>
  )
}
