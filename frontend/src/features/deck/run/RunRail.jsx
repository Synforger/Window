// One rail: its label at the left (above on a narrow screen) and its cards, placed by column and line with a line from each row waited for to the row that
// waits. The rows joined to nothing have no places: their cards stand side by side. A rail wider than the screen moves sideways inside itself. Used by
// `PickPanel.jsx` and `RunView.jsx`.

/** The size of a card and the room between cards, px. A card's height and the lines it stands on do not change with the width. */
const WIDE = { width: 182, gap: 32 }
const NARROW = { width: 164, gap: 30 }
const CARD_HEIGHT = 70
// The room between two lines of cards, px.
const LINE_GAP = 10
const HEAD_LENGTH = 7

/** The lines between the cards: out of the row waited for, down or up beside the row that waits, and into it. */
function Lines({ rail, size, isLit, cardHeight }) {
  const step = size.width + size.gap
  const middle = (key) => rail.lines.get(key) * (cardHeight + LINE_GAP) + cardHeight / 2
  return rail.edges.map(([from, to]) => {
    const out = rail.columns.get(from) * step + size.width
    const into = rail.columns.get(to) * step
    return (
      <g key={`${from}>${to}`} className={`deck-run-line${isLit?.(from) ? ' deck-run-line-lit' : ''}`}>
        <path className="deck-run-line-way" d={`M${out} ${middle(from)}H${into - size.gap / 2}V${middle(to)}H${into - HEAD_LENGTH}`} />
        <path className="deck-run-line-head" d={`M${into} ${middle(to)}l-8 -5v10z`} />
      </g>
    )
  })
}

/**
 * @param {{ rail: import('./railLayout.js').Rail | null, keys: string[], label: import('react').ReactNode, renderCard: (key: string, style: object | undefined) => import('react').ReactNode,
 *   narrow: boolean, isLit?: (key: string) => boolean, isLongest?: boolean, cardHeight?: number }} props `rail` is null for the rows joined to nothing; `cardHeight` is
 *   the height the style sheet gives the cards of the caller
 */
export default function RunRail({ rail, keys, label, renderCard, narrow, isLit, isLongest = false, cardHeight = CARD_HEIGHT }) {
  const size = narrow ? NARROW : WIDE
  const step = size.width + size.gap
  const width = rail && rail.steps * step - size.gap
  const lineHeight = cardHeight + LINE_GAP
  const height = rail && (rail.lineCount - 1) * lineHeight + cardHeight
  return (
    <div className="deck-run-rail-frame">
      <div className={`deck-run-rail${isLongest ? ' deck-run-rail-longest' : ''}`} data-testid="deck-run-rail">
        <div className="deck-run-rail-label">{label}</div>
        {rail ? (
          <div className="deck-run-net" style={{ width, height }}>
            <svg width={width} height={height} aria-hidden="true"><Lines rail={rail} size={size} isLit={isLit} cardHeight={cardHeight} /></svg>
            {keys.map((key) => renderCard(key, { width: size.width, left: rail.columns.get(key) * step, top: rail.lines.get(key) * lineHeight }))}
          </div>
        ) : (
          <div className="deck-run-alone">{keys.map((key) => renderCard(key, undefined))}</div>
        )}
      </div>
    </div>
  )
}
