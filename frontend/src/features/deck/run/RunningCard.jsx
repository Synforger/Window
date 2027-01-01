// A card of "Running": a started row with how it stands (one that waits for a time says until when; a stuck one says why its tab cannot go on, or names the row that holds it back), why it was started (`startedBy.js`) and why it is held back when it says so. A done card is
// pressed to show its result; a card at the operator's turn has a button that opens the row, where it is answered or marked done. A dashed card is a row that
// is waited for and does not run. Used by `RunView.jsx`.

import { holderText } from '../holderLabel.js'
import ReplyMark from '../ReplyMark.jsx'
import { timeText } from '../recordLines.js'
import { openRow } from '../sheetState.js'
import { startedByText } from '../startedBy.js'
import { hasQuestion } from './runRows.js'
import { spanText } from './runText.js'

const MS_PER_HOUR = 3_600_000
// The most characters of the title of the row that holds a card back that its two lines of status have room for, between the words around it.
const HELD_UP_TITLE_CHARS = 10

/** The name a card has room for: the innermost name of a tier, else the words of the holder. The whole name is in the card's tooltip. */
function shortName(holder, words) {
  return holder?.kind === 'tier' && holder.tier.names.length > 0 ? holder.tier.names.at(-1) : words
}

/** What a card says whose row another row holds back, with `title` of that row (null when it was not read). */
function heldUpText(title, t) {
  return title ? t('deck.run_card_held_up', { title }) : t('deck.run_card_held_up_other')
}

/** What a card says whose row waits for one that starts by itself at a time. */
const startAheadText = ({ title, at }, t) => t('deck.run_card_later_until', { time: timeText(at), title })

function shortTitle(title) {
  const chars = [...(title ?? '')]
  return chars.length > HELD_UP_TITLE_CHARS ? `${chars.slice(0, HELD_UP_TITLE_CHARS).join('')}…` : title
}

/** What a row being worked on says: who, for how long and the estimate ("45 min / 1.5 h"), as they are (no time left is guessed). */
function doingLine({ item }, who, now, t) {
  const since = item.state_at ? Math.max(0, now - Date.parse(item.state_at)) / MS_PER_HOUR : null
  const words = [
    since === null ? null : spanText(since, t),
    item.estimate_hours === null || item.estimate_hours === undefined ? null : spanText(item.estimate_hours, t),
  ].filter(Boolean)
  return [t('deck.run_card_doing', { who }), words.join(' / ')].filter(Boolean).join(t('deck.run_join'))
}

// What a stuck card says when the tab that holds the row cannot go on (`run.stop`), by the kind of the stop; the others share one line.
const STOP_WORDS = {
  usage_limit: 'deck.run_card_stop_limit',
  hold_line: 'deck.run_card_stop_hold',
  login: 'deck.run_card_stop_login',
  permission: 'deck.run_card_stop_permission',
  peer_account: 'deck.run_card_stop_peer',
}

function stuckText(card, t) {
  const { stop } = card.row.item.run
  if (stop) return t(STOP_WORDS[stop] ?? 'deck.run_card_stop_other')
  return card.heldUp ? heldUpText(shortTitle(card.heldUp.title), t) : t('deck.run_card_stuck')
}

function lineOf(card, who, now, t) {
  if (card.status === 'done') return t('deck.run_card_done', { who })
  const { state, wait_until: until } = card.row.item
  if (state === 'waiting' && until) return t('deck.run_card_until', { time: timeText(until) })
  if (card.status === 'later') return card.startAhead ? startAheadText({ ...card.startAhead, title: shortTitle(card.startAhead.title) }, t) : t('deck.run_card_later')
  if (card.status === 'ask') return t('deck.run_card_ask')
  if (card.status === 'stuck') return stuckText(card, t)
  if (card.status === 'doing') return doingLine(card.row, who, now, t)
  return t(`deck.state_${card.row.item.state}`)
}

/** Why a row is held back, on one line cut with "…" (the whole of it is in the card's tooltip); nothing for a row that says none. */
function HoldLine({ reason, t }) {
  return reason ? <span className="deck-run-card-hold" data-testid="deck-run-card-hold">{t('deck.run_card_hold', { text: reason })}</span> : null
}

/** The tooltip of a card, a line each: its title, who holds it, why it was started (a card cuts it at two lines), the whole reason it is held back and
 * the row it waits for, by its whole title (`waitsFor`). */
function tooltipOf(item, holderWords, t, waitsFor = null) {
  return [item.title, holderWords, startedByText(item.started_by, t), item.hold_reason && t('deck.hold_reason', { text: item.hold_reason }), waitsFor].filter(Boolean).join('\n')
}

/** @param {{ card: object, t: Function, now: number, withAgent: boolean, style?: object, isOpen: boolean, onResult: (key: string) => void }} props */
export default function RunningCard({ card, t, now, withAgent, style, isOpen, onResult }) {
  if (card.kind !== 'run') {
    const title = card.row ? card.row.item.title : card.need.book
    const reason = card.row?.item.hold_reason
    return (
      <div className={`deck-run-card deck-run-card-ghost${reason ? ' deck-run-card-held' : ''}`} title={card.row ? tooltipOf(card.row.item, '', t) : title} style={style} data-testid="deck-run-card" data-status={card.kind}>
        <b>{title}</b>
        <span>{card.kind === 'going' ? t('deck.state_doing') : t('deck.run_card_stops_here')}</span>
        <HoldLine reason={reason} t={t} />
      </div>
    )
  }
  const { item, holder } = card.row
  const whole = holder ? holderText(holder, { t, withAgent }) : ''
  const words = lineOf(card, shortName(holder, whole), now, t)
  const startedBy = startedByText(item.started_by, t)
  const waitsFor = card.heldUp ? heldUpText(card.heldUp.title, t) : card.startAhead && startAheadText(card.startAhead, t)
  // what says why a card cannot go takes two lines, the title of the card one
  const saysWhy = !!waitsFor || (card.status === 'stuck' && !!item.run.stop)
  const marks = `${item.hold_reason ? ' deck-run-card-held' : ''}${saysWhy ? ' deck-run-card-held-up' : ''}${item.unseen_reply ? ' deck-run-card-replied' : ''}`
  const shared = { className: `deck-run-card deck-run-card-${card.status}${marks}`, title: tooltipOf(item, whole, t, waitsFor), style, 'data-testid': 'deck-run-card', 'data-status': card.status }
  const body = (
    <>
      <b>{item.title}</b>
      <span className={saysWhy ? 'deck-run-card-why' : undefined}>{words}</span>
      {startedBy && <span className="deck-run-card-start" data-testid="deck-run-card-start">{startedBy}</span>}
      <HoldLine reason={item.hold_reason} t={t} />
    </>
  )
  if (card.status === 'done' && !item.unseen_reply) {
    return (
      <button type="button" {...shared} aria-expanded={isOpen} onClick={() => onResult(card.key)}>
        {body}
      </button>
    )
  }
  return (
    <div {...shared}>
      {body}
      {card.status === 'ask' && (
        <button type="button" className="deck-run-answer" onClick={() => openRow(item)} data-testid="deck-run-answer">{hasQuestion(item) ? t('deck.run_answer') : t('deck.run_open')}</button>
      )}
      {/* a button holds no button: a done card with a mark is pressed through a clear button laid over it, under the mark */}
      {card.status === 'done' && <button type="button" className="deck-run-card-cover" aria-label={item.title} aria-expanded={isOpen} onClick={() => onResult(card.key)} data-testid="deck-run-card-cover" />}
      {item.unseen_reply && <ReplyMark row={item} />}
    </div>
  )
}
