// The small word that says what the open seat shows is not all read yet: the other machine's rows are still to come, or everything is
// from before and is being read again.

import { useSyncExternalStore } from 'react'
import { machineLabel } from './agentNames.js'
import { getSnapshot as getBoard, subscribe as subscribeBoard } from './boardState.js'
import { getSnapshot as getDeck, subscribe as subscribeDeck } from './deckState.js'

/** @param {{ pane: string, t: Function }} props `pane` is the open seat: "your turn" shows its own read, the others show the rows. */
export default function Refreshing({ pane, t }) {
  const deck = useSyncExternalStore(subscribeDeck, getDeck)
  const board = useSyncExternalStore(subscribeBoard, getBoard)
  const { loaded, stale, waitingFor, readFailure } = pane === 'your_turn' ? deck : board
  if (!loaded || readFailure || (!stale && waitingFor.length === 0)) return null
  const word = waitingFor.length > 0 ? t('deck.reading_machine', { machine: waitingFor.map(machineLabel).join('・') }) : t('deck.refreshing')
  return <div className="deck-refreshing dim" role="status" data-testid="deck-refreshing">{word}</div>
}
