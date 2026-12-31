// The rows for a screen: reads them when the screen opens and again whenever a revision of a book changes. Several parts of one screen
// use this hook at once (the view, the split bar, the split scope), so what it asks for by itself is shared: one read for all of them.

import { useEffect, useSyncExternalStore } from 'react'
import { getSnapshot as getBoardSnapshot, holdBoardRead, subscribe as subscribeBoard } from './boardState.js'
import { getSnapshot as getDeckSnapshot, subscribe as subscribeDeck } from './deckState.js'
import { readBoard } from './boardReader.js'
import { usePeerPoll } from './usePeerPoll.js'

// A read of its own, for the retry button and the clock: one function for every part of the screen, so they share one clock.
const readAnew = () => { readBoard() }

export function useBoard() {
  const board = useSyncExternalStore(subscribeBoard, getBoardSnapshot)
  const { revisions } = useSyncExternalStore(subscribeDeck, getDeckSnapshot)
  // A change of the numbers is the only thing that asks for a read: a new object each frame would read in a loop.
  const revisionKey = JSON.stringify(revisions)
  useEffect(() => holdBoardRead(revisionKey, readBoard), [revisionKey])
  usePeerPoll(board.peers.machines.length > 0, readAnew)
  return { ...board, reload: readAnew }
}
