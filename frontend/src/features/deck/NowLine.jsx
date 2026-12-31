// How a row stands now, in the one line under its title in your turn: the same line the top of its sheet says. Nothing for a row with none. Used by `YourTurnRow.jsx` and `DoRow.jsx`.

import RefLine from './RefLine.jsx'

/** @param {{ row: { nowLine: string, nowIsNext: boolean, nowAt: string | null }, t: Function }} props */
export default function NowLine({ row, t }) {
  if (!row.nowLine) return null
  return <span className="deck-turn-line" data-testid="deck-row-now"><RefLine text={t(row.nowIsNext ? 'deck.turn_next' : 'deck.turn_now', { text: row.nowLine })} writtenAt={row.nowAt} /></span>
}
