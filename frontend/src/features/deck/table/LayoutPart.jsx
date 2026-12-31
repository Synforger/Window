// The part of a "Display ▾" face that says how the rows of its table are laid out: cards, as the width says, or columns. It is one choice for the task table, the rows of a page and "your turn"
// (displayState.js). Used by `ViewFace.jsx` and `turn/TurnFace.jsx`.

import { chooseDisplay } from '../displayState.js'
import { Radio } from './FaceInputs.jsx'
import { LAYOUTS } from './viewShape.js'

/** @param {{ layout: string, t: Function }} props */
export default function LayoutPart({ layout, t }) {
  return (
    <div className="deck-display-part" data-testid="deck-view-layout-part">
      <strong>{t('deck.view_layout')}</strong>
      {LAYOUTS.map((value) => <Radio key={value} name="deck-view-layout" value={value} checked={layout === value} onChange={(tableLayout) => chooseDisplay({ tableLayout })} testId={`deck-view-layout-${value}`}>{t(`deck.view_layout_${value}`)}</Radio>)}
      <span className="deck-display-note">{t('deck.view_layout_note')}</span>
    </div>
  )
}
