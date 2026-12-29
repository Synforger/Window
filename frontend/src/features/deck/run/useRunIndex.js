// The rows of this machine's board as running reads them (`indexRows`), worked out again only when the board changes. The split is not applied: what runs is one.

import { useMemo, useSyncExternalStore } from 'react'
import { getSnapshot, subscribe } from '../boardState.js'
import { indexRows } from './runRows.js'

export function useRunIndex() {
  const { books } = useSyncExternalStore(subscribe, getSnapshot)
  return useMemo(() => indexRows(books), [books])
}
