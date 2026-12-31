// The small word that says what the open seat shows is from before and is being read again.

import { useSyncExternalStore } from 'react'
import { getSnapshot as getBoard, subscribe as subscribeBoard } from './boardState.js'
import { getSnapshot as getDeck, subscribe as subscribeDeck } from './deckState.js'

/** @param {{ pane: string, t: Function }} props `pane` is the open seat: "your turn" shows its own read, the others show the rows. */
export default function Refreshing({ pane, t }) {
  const deck = useSyncExternalStore(subscribeDeck, getDeck)
  const board = useSyncExternalStore(subscribeBoard, getBoard)
  const { loaded, stale, readFailure } = pane === 'your_turn' ? deck : board
  if (!loaded || !stale || readFailure) return null
  return <div className="deck-refreshing dim" role="status" data-testid="deck-refreshing">{t('deck.refreshing')}</div>
}
