// The box that ticks rows to run: empty, ticked, or "–" while only some of what it stands for is ticked. A press ticks them all, or unticks them all when they
// already are. It cannot be pressed when nothing it stands for can be picked. Used by `RunPickCell.jsx` and `RunHeadingPick.jsx`.

import { setPicked, usePick } from './pickState.js'
import './Run.css'

const MARKS = { none: '', all: '✓', some: '–' }
const CHECKED = { none: 'false', all: 'true', some: 'mixed' }

/** @param {{ keys: string[], title: string, t: Function }} props `keys` are the tasks the box stands for, `title` the row or heading it is on */
export default function RunPickBox({ keys, title, t }) {
  const { picked } = usePick()
  const ticked = keys.filter((key) => picked.includes(key)).length
  const state = ticked === 0 ? 'none' : ticked === keys.length ? 'all' : 'some'
  return (
    <button
      type="button"
      role="checkbox"
      className={`deck-run-box deck-run-box-${state}`}
      aria-checked={CHECKED[state]}
      aria-label={t('deck.run_pick_label', { title })}
      title={keys.length === 0 ? t('deck.run_pick_unavailable') : undefined}
      disabled={keys.length === 0}
      onClick={() => setPicked(keys, state !== 'all')}
      data-testid="deck-run-box"
    >
      {MARKS[state]}
    </button>
  )
}
