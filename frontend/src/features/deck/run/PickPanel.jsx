// The panel under the table while rows are picked: the head with the figures, and the picked rows in rails, the ones joined to nothing last in one. Its height
// is changed by dragging its upper edge, or with "Widen" to the whole view. On a phone (a screen worked by fingers whose panel is narrow, or whose window is
// short as of one held on its side) a strip stands there instead and opens the same rails over the whole view, with nothing to drag. A computer keeps the panel
// however small its window. The rails have a zoom (`ZoomPane.jsx`), the same one as "Running", with its buttons in the head; the strip has none. Used by `RunPanel.jsx`.

import { useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useT } from '../../../i18n/t.js'
import { useIsWide } from '../../../_common/useIsWide.js'
import { getSnapshot as getBoard, subscribe as subscribeBoard } from '../boardState.js'
import { useSeats } from '../seatState.js'
import { RUN } from '../table/viewShape.js'
import ZoomBody from '../ZoomBody.jsx'
import { useZoomPane } from '../ZoomContext.js'
import ZoomPane from '../ZoomPane.jsx'
import PickCard from './PickCard.jsx'
import PickHead from './PickHead.jsx'
import PickStrip from './PickStrip.jsx'
import { pickPlan } from './pickPlan.js'
import { setBig, setHeight, setRefused, stopPicking, usePick } from './pickState.js'
import { startRun } from './runActions.js'
import RunRail from './RunRail.jsx'
import RunRefused from './RunRefused.jsx'
import { spanText } from './runText.js'
import { useRunIndex } from './useRunIndex.js'
import './Run.css'

/** From this width of the panel it is laid for a wide screen; its rails ask for the same width after the zoom, and have their labels at the left from it. */
const SIDE_LABEL_PX = 640
/** The least height the panel is dragged to, and what is left of the view over it, px. */
const LEAST_PX = 120
const LEFT_OVER_PX = 100

/** Whether the screen answers to a media query, now and as that changes, in the two functions `useSyncExternalStore` takes. */
function screenQuery(query) {
  const list = () => window.matchMedia?.(query)
  return {
    subscribe(listener) {
      const found = list()
      found?.addEventListener('change', listener)
      return () => found?.removeEventListener('change', listener)
    },
    matches: () => list()?.matches === true,
  }
}
const FINGER_SCREEN = screenQuery('(pointer: coarse)')
/** Under this height of the window a phone is held on its side. */
const SHORT_SCREEN = screenQuery('(max-height: 499.98px)')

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

/** What stands under the head, drawn at the zoom of the frame round it. The empty line over it says the width there is (what is zoomed does not); the panel itself is not on the page yet when this asks. */
function PickedRails({ plan, failure, t }) {
  const widthRef = useRef(null)
  const { zoom } = useZoomPane().zoom
  const narrow = !useIsWide(widthRef, SIDE_LABEL_PX * zoom)
  const card = (key, style) => <PickCard key={key} card={plan.cards.get(key)} t={t} style={style} />
  const aloneStartAtOnce = plan.alone.every((key) => plan.cards.get(key).atOnce)
  return (
    <>
      <div ref={widthRef} />
      <ZoomBody className={narrow ? 'deck-run-rails-narrow' : ''} data-testid="deck-run-picked">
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
      </ZoomBody>
    </>
  )
}

export default function PickPanel() {
  const t = useT()
  const { picked, big, height, refused: notTaken } = usePick()
  const index = useRunIndex()
  const { outlook } = useSyncExternalStore(subscribeBoard, getBoard)
  const { choose } = useSeats()
  const plan = useMemo(() => pickPlan(index, picked), [index, picked])
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState(null)
  const panelRef = useRef(null)
  const drag = useRef(null)
  const narrow = !useIsWide(panelRef, SIDE_LABEL_PX)
  const fingers = useSyncExternalStore(FINGER_SCREEN.subscribe, FINGER_SCREEN.matches)
  const short = useSyncExternalStore(SHORT_SCREEN.subscribe, SHORT_SCREEN.matches)
  const onPhone = fingers && (narrow || short)
  const asStrip = onPhone && !big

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

  return (
    <section
      ref={panelRef}
      className={`deck-run-panel${big ? ' deck-run-panel-big' : ''}${narrow ? ' deck-run-narrow' : ''}${onPhone ? ' deck-run-phone' : ''}${asStrip ? ' deck-run-strip' : ''}`}
      style={!big && !asStrip && height ? { height } : undefined}
      aria-label={t('deck.run_panel')}
      data-testid="deck-run-panel"
    >
      {asStrip ? (
        <PickStrip summary={plan.summary} refusedCount={notTaken.length} failure={failure} busy={busy} t={t} onOpen={() => setBig(true)} onRun={run} />
      ) : (
        <>
          {!onPhone && <div className="deck-run-grip" role="separator" aria-orientation="horizontal" title={t('deck.run_grip')} onPointerDown={grab} onPointerMove={pull} onPointerUp={drop} onPointerCancel={drop} data-testid="deck-run-grip" />}
          <ZoomPane screen="run" className="deck-run-pick">
            <PickHead summary={plan.summary} outlook={outlook} big={big} busy={busy} t={t} onBig={() => setBig(!big)} onRun={run} />
            <div className="deck-run-body">
              <PickedRails plan={plan} failure={failure} t={t} />
            </div>
          </ZoomPane>
        </>
      )}
    </section>
  )
}
