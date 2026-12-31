// The window "Display ▾" opens over a screen of Deck: it floats under the button on a wide screen and is a plate at the foot on a narrow one (an iPhone). It lies over the rows, so nothing under
// it moves. It is shut by its ✕, which stays at its head, by a press outside it, by Escape and by the button (`useDisplayMenu.js`); only what stands inside it slides. Used by
// table/ViewFace.jsx and turn/TurnFace.jsx.

import { useLayoutEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import './Display.css'

const WIDTH_PX = 780
const GAP_PX = 6
const EDGE_PX = 8
// A button low in a page leaves little room under it: the window then stands higher and covers the button.
const MIN_HEIGHT_PX = 320

/** Where the window stands on a wide screen, as the custom properties its stylesheet reads (a narrow screen's rules leave them aside). */
function placeUnder(button) {
  const { innerWidth, innerHeight } = window
  const rect = button?.getBoundingClientRect() ?? { left: 0, bottom: 0 }
  const width = Math.min(WIDTH_PX, innerWidth - 2 * EDGE_PX)
  const left = Math.max(EDGE_PX, Math.min(rect.left, innerWidth - width - EDGE_PX))
  const top = Math.max(EDGE_PX, Math.min(rect.bottom + GAP_PX, innerHeight - EDGE_PX - MIN_HEIGHT_PX))
  return { '--display-top': `${top}px`, '--display-left': `${left}px`, '--display-width': `${width}px`, '--display-height': `${innerHeight - top - EDGE_PX}px` }
}

/** @param {{ t: Function, anchorRef: import('react').RefObject<HTMLElement>, onClose: () => void, children: import('react').ReactNode }} props `anchorRef` is the button the window stands under */
export default function DisplayWindow({ t, anchorRef, onClose, children }) {
  const [place, setPlace] = useState(null)
  useLayoutEffect(() => {
    const follow = () => setPlace(placeUnder(anchorRef.current))
    follow()
    window.addEventListener('resize', follow)
    return () => window.removeEventListener('resize', follow)
  }, [anchorRef])
  // Where the sheet stands too: inside the Deck screen, whose styles reach it, and outside the view that scrolls.
  const home = document.querySelector('.deck-screen') ?? document.body
  return createPortal(
    <div className="deck-display-overlay" data-view-window="" onClick={(event) => event.target === event.currentTarget && onClose()} data-testid="deck-display-overlay">
      <div className="deck-display-window" style={place ?? undefined} role="dialog" aria-modal="true" aria-label={t('deck.display')} data-testid="deck-display-window">
        <header className="deck-display-window-head">
          <strong>{t('deck.display')}</strong>
          <button type="button" className="deck-display-window-close" onClick={onClose} aria-label={t('common.close')} data-testid="deck-display-close">✕</button>
        </header>
        <div className="deck-display-window-body">{children}</div>
      </div>
    </div>,
    home,
  )
}
