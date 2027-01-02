// Shows the last picture of Deck the moment the screen opens, and keeps what is read for the next opening. Put once on the Deck screen.
// What the screen already holds, and what is taken from the device, is marked stale until the reads the screen asks on opening come back;
// a press on it is judged by the backend as ever.

import { useEffect, useLayoutEffect } from 'react'
import { isOtherBoard, keptBoard, markBoardStale, restoreBoard, getSnapshot as getBoard, subscribe as subscribeBoard } from './boardState.js'
import { isOtherDeck, keptDeck, markDeckStale, restoreDeck, getSnapshot as getDeck, subscribe as subscribeDeck } from './deckState.js'
import { holdKeptItems } from './heldItems.js'
import { loadKept, saveKept } from './keptStore.js'

// A write is followed by several changes of the picture; they are kept in one save.
export const KEEP_DELAY_MS = 2_000

const PARTS = [
  { part: 'turn', read: getDeck, subscribe: subscribeDeck, kept: keptDeck, isOther: isOtherDeck, restore: restoreDeck },
  { part: 'board', read: getBoard, subscribe: subscribeBoard, kept: keptBoard, isOther: isOtherBoard, restore: restoreBoard },
]

const saved = new Map()    // by part: the picture last handed to the device
const timers = new Map()   // by part: the save that waits. It outlives the screen, so a screen shut at once is still kept.

function keepSoon({ part, read, kept, isOther }) {
  const picture = read()
  if (!picture.loaded || !isOther(saved.get(part), picture)) return
  clearTimeout(timers.get(part))
  timers.set(part, setTimeout(() => {
    const latest = read()
    if (!latest.loaded) return
    saved.set(part, latest)
    saveKept(part, kept(latest))
  }, KEEP_DELAY_MS))
}

export function useKeptPicture() {
  // before the reads of the views below are asked for, so that the first read of the rows can name what the device kept
  useLayoutEffect(() => {
    markDeckStale()
    markBoardStale()
    const loads = Object.fromEntries(PARTS.map(({ part, restore }) => [part, loadKept(part).then((kept) => {
      if (kept) restore(kept)
      return kept
    })]))
    holdKeptItems(loads.board)
  }, [])
  useEffect(() => {
    const stops = PARTS.map((part) => part.subscribe(() => keepSoon(part)))
    return () => stops.forEach((stop) => stop())
  }, [])
}
