// Whether the status bar says the backend is there: only a loss that lasts is said, so that the seconds of a restart
// change nothing on the screen. What acts on a loss reads `useConnectionStatus`, which answers at once.
// Called by `StatusBar.jsx`.
import { useEffect, useState } from 'react'
import { LOST_SHOWN_AFTER_MS } from '../../_common/reconnectTiming.js'
import { useConnectionStatus } from '../../transport/connectionStatus.js'

export function useShownOnline() {
  const isOnline = useConnectionStatus()
  const [isLost, setIsLost] = useState(false)
  useEffect(() => {
    if (isOnline) return undefined
    const timer = setTimeout(() => setIsLost(true), LOST_SHOWN_AFTER_MS)
    return () => { clearTimeout(timer); setIsLost(false) }
  }, [isOnline])
  return !isLost
}
