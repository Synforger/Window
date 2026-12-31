// The buttons that open what a row is about (its plan, a page), each under its title, at the top of a row of "your turn" and of a sheet: one press shows the document over
// the screen, and closing it comes back to the row. Nothing is drawn for a row that has none. Used by `YourTurnRow.jsx`, `DoRow.jsx` and `ItemSheet.jsx`.

import { openInBrowser } from '../../_common/externalBrowser.js'
import { listedTabOf } from '../../_common/peerTab.js'
import { openLinkedPath } from '../file-preview/openPath.js'

/** @param {{ lookAt: ReturnType<import('./lookAt.js').lookAtOf>, t: Function }} props */
export default function LookAt({ lookAt, t }) {
  if (lookAt.entries.length === 0) return null
  const open = (event, { target, isWeb }) => {
    // The row it stands in opens on a press of its own
    event.stopPropagation()
    if (isWeb) openInBrowser(target)
    else openLinkedPath(target, { tabId: listedTabOf(lookAt.tabId) })
  }
  return (
    <span className="deck-look-at" role="group" aria-label={t('deck.look_at')} data-testid="deck-look-at">
      {lookAt.entries.map((entry) => (
        <button key={entry.target} type="button" className="deck-look-at-open" onClick={(event) => open(event, entry)} data-testid="deck-look-at-open">📄 {entry.title}</button>
      ))}
    </span>
  )
}
