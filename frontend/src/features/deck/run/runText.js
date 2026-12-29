// How running writes a span of time and a refusal of a start. No screen, no request. Used by the files of this folder that draw.

import { labelOr } from '../labelOr.js'

const MINUTES_PER_HOUR = 60

/** `45 min` under an hour, `1.5 h` from an hour. */
export function spanText(hours, t) {
  if (hours < 1) return t('deck.run_minutes', { count: Math.round(hours * MINUTES_PER_HOUR) })
  return t('deck.run_hours', { count: Number(hours.toFixed(1)) })
}

/** The words of the code a start was refused with (`already_running`, `not_runnable:<state>`, `not_runnable:other_book`, `not_found`, `book_unreachable`). */
export function refusalWords(code, t) {
  const [head, rest = ''] = code.split(':')
  if (code === 'not_runnable:other_book') return t('deck.run_refused_other_book')
  if (head === 'not_runnable') return t('deck.run_refused_not_runnable', { state: labelOr(t, `deck.state_${rest}`, rest) })
  return labelOr(t, `deck.run_refused_${head}`, t('deck.run_refused_other', { code }))
}
