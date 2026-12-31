// The face the "Display ▾" button of "your turn" opens in a window over the rows (DisplayWindow.jsx): how the rows are laid out, the headings, the order and the columns of the table, and the presets of the screen (the views this machine keeps under a name, one of
// which the screen opens with). The split every screen shares stands in the bar over the rows.

import { useDisplay } from '../displayState.js'
import DisplayWindow from '../DisplayWindow.jsx'
import '../Display.css'
import LayoutPart from '../table/LayoutPart.jsx'
import PresetPart from '../table/PresetPart.jsx'
import { usePartCall } from '../table/usePartCall.js'
import { TurnColumnsPart, TurnGroupPart, TurnSortPart } from './TurnChoiceParts.jsx'
import { SCREEN_TURN } from './turnShape.js'
import { applyTurnPreset, saveTurnAs } from './useTurnPresets.js'

/** @param {{ t: Function, faceRef: import('react').RefObject<HTMLElement>, anchorRef: import('react').RefObject<HTMLElement>, onClose: () => void, part?: string | null }} props `anchorRef` is the button the window stands under, `part` the part of the face a tag of the band asked for: the face goes to it */
export default function TurnFace({ t, faceRef, anchorRef, onClose, part = null }) {
  const display = useDisplay()
  usePartCall(faceRef, part)
  return (
    <DisplayWindow t={t} anchorRef={anchorRef} onClose={onClose}>
      <section className="deck-display-face deck-view-face" ref={faceRef} aria-label={t('deck.display')} data-testid="deck-turn-face">
        <LayoutPart layout={display.tableLayout} t={t} />
        <TurnGroupPart display={display} t={t} />
        <TurnSortPart display={display} t={t} />
        <TurnColumnsPart display={display} t={t} />
        <PresetPart screen={SCREEN_TURN} t={t} apply={applyTurnPreset} save={saveTurnAs} />
      </section>
    </DisplayWindow>
  )
}
