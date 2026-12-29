// Where the panel of picking stands: fixed at the foot of the view, beside the seats and under what scrolls, so it is put into the columns of the Deck screen
// (Run.css lays them out). Outside that screen it stands where this is. Used by `table/RowsView.jsx`.

import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import PickPanel from './PickPanel.jsx'
import { usePick } from './pickState.js'

export default function RunPanel() {
  const { picking } = usePick()
  const anchorRef = useRef(null)
  const [host, setHost] = useState(null)
  const [placed, setPlaced] = useState(false)
  useLayoutEffect(() => {
    setHost(anchorRef.current.closest('.deck-columns'))
    setPlaced(true)
  }, [])
  return (
    <>
      <span ref={anchorRef} hidden />
      {picking && placed && (host ? createPortal(<PickPanel />, host) : <PickPanel />)}
    </>
  )
}
