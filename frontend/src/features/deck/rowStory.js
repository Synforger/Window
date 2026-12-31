// The story of a row, as the top of its sheet tells it, in the order it is read: what the work is for, why the row was made, what has happened and been decided
// (newest first), how it stands now, and what the operator is asked or has to do. Everything comes from what the books keep; a part the row holds nothing for
// is left out. It also names the fields it has told in full, which the fields under it then leave out. Pure over the row, its lines, the work written on it and
// the words (`t`). Used by `ItemSheet.jsx`, `RowStory.jsx` and `sheetRead.js`.

import { originOf } from './originView.js'
import { timeText } from './recordLines.js'

/** How many of the entries of the work are open; the rest are folded. */
export const STORY_ENTRIES_SHOWN = 3

const clean = (text) => (typeof text === 'string' ? text.trim() : '')

/** The title of the row that needs `item` (the one it was made for), empty when none does. */
function neededBy(item, links, byId) {
  const line = links.find((link) => link.kind === 'depends' && link.other_id === item.id && byId.has(link.item_id))
  return line ? byId.get(line.item_id).title : ''
}

/** Why the row was made: the words it was asked in, else the row it was made for, else where it came from. `field` is the field those words are of, when one is. */
function madeFor(item, { links, byId, t }) {
  if (clean(item.asked_words)) return { text: t('deck.story_asked', { text: clean(item.asked_words) }), field: 'asked_words' }
  const needing = neededBy(item, links, byId)
  if (needing) return { text: t('deck.story_needed_by', { title: needing }) }
  const origin = originOf(item.why?.origin ?? item.origin, t)
  return origin ? { text: origin.text, href: origin.href, external: origin.external, field: 'origin' } : null
}

/** What happened and what was decided, one line for each, newest first. `entries` are the work written on the row (`{ at, what, decided }`). */
function happened(entries, t) {
  return [...entries]
    .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))
    .flatMap((entry) => [
      clean(entry.decided) && { at: timeText(entry.at), writtenAt: entry.at, text: t('deck.story_decided', { text: clean(entry.decided) }) },
      clean(entry.what) && { at: timeText(entry.at), writtenAt: entry.at, text: clean(entry.what) },
    ].filter(Boolean))
}

/** What the operator is asked, or what they have to do; null for a row that asks neither. */
function wanted(item, t) {
  if (item.turn_kind === 'question') {
    const lines = [clean(item.wait_condition) || item.title, clean(item.recommendation) && t('deck.turn_sum_recommendation', { text: clean(item.recommendation) })]
    return { kind: 'question', lines: lines.filter(Boolean) }
  }
  if (item.turn_kind === 'do') {
    const lines = [item.title, clean(item.done_condition) && t('deck.do_done_when', { text: clean(item.done_condition) })]
    return { kind: 'do', lines: lines.filter(Boolean) }
  }
  return null
}

/**
 * The fields whose whole text the story shows, by the key `sheetFields.js` gives them. A line of how the row stands that is only the first paragraph of its
 * field has not told the field.
 */
function toldFields(item, { purpose, made, now, asked }) {
  const words = clean(item.asked_words)
  return [
    purpose && 'purpose',
    made?.field,
    made?.field === 'asked_words' && clean(item.request_text) === words && 'request_text',
    now && clean(item[now.kind]) === now.text && now.kind,
    asked?.kind === 'question' && clean(item.wait_condition) && 'wait_condition',
    asked?.kind === 'question' && clean(item.recommendation) && 'recommendation',
    asked?.kind === 'do' && clean(item.done_condition) && 'done_condition',
  ].filter(Boolean)
}

/**
 * @param {import('./boardData.js').Item} item
 * @param {{ entries: { at: string, what?: string | null, decided?: string | null }[], links: object[], byId: Map<number, object>, t: Function }} context
 * @returns {{ purpose: string, madeFor: { text: string, href?: string, external?: boolean } | null, happened: { at: string, writtenAt: string, text: string }[],
 *   now: { kind: string, text: string } | null, wanted: { kind: 'question' | 'do', lines: string[] } | null, told: string[] }}
 */
export function storyOf(item, { entries, links, byId, t }) {
  const purpose = clean(item.why?.purpose ?? item.purpose)
  const made = madeFor(item, { links, byId, t })
  const now = item.now_line ?? null
  const asked = wanted(item, t)
  return { purpose, madeFor: made, happened: happened(entries, t), now, wanted: asked, told: toldFields(item, { purpose, made, now, asked }) }
}
