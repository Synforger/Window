// The opening and shutting of the "Display" menu of a bar: the button opens the face and shuts it again, and so does a press outside
// the face or the Escape key. A tag of the view's band (table/ViewBand.jsx) opens it at the part it stands for (`show`). Used by TaskBar.jsx and CalendarBar.jsx.

import { useCallback, useRef, useState } from 'react'
import { useEscape } from '../../_common/useEscape.js'
import { useOutsideClick } from '../../_common/useOutsideClick.js'

// A press on these is not "outside": the tags of the band, and the window a face stands in (`DisplayWindow.jsx`), which shuts itself when its backdrop is pressed (on the click, so that
// the press does not reach the row under it).
const OWN_SELECTOR = '[data-view-band], [data-view-window]'

/** @returns {{ open: boolean, part: string | null, close: () => void, toggle: () => void, show: (part: string) => void, buttonRef: import('react').RefObject<HTMLElement>, faceRef: import('react').RefObject<HTMLElement> }} `part` is the part of the face the last `show` named */
export function useDisplayMenu() {
  const [open, setOpen] = useState(false)
  const [part, setPart] = useState(null)
  const buttonRef = useRef(null)
  const faceRef = useRef(null)
  const close = useCallback(() => setOpen(false), [])
  // The button and the tags of the band are outside the face but open it themselves, so a press on them is not "outside".
  const isButton = useCallback((target) => !!buttonRef.current?.contains(target) || !!target.closest?.(OWN_SELECTOR), [])
  useOutsideClick(faceRef, close, { enabled: open, ignore: isButton })
  // Escape shuts the face only: it is heard on `document`, before `window` where the Deck screen listens to close itself, and stopped there.
  useEscape((event) => { event.stopPropagation(); close() }, { enabled: open, target: document })
  const toggle = useCallback(() => { setPart(null); setOpen((was) => !was) }, [])
  const show = useCallback((name) => { setPart(name); setOpen(true) }, [])
  return { open, part, close, toggle, show, buttonRef, faceRef }
}
