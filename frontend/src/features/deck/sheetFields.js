// The fields of the sheet of a row, in the order they are read: every field the row has, an empty one too (the sheet says "none" for it, so that a
// field that is not written is told from one that is not shown). Words come from the caller's `t`. No screen, no request.

import { whoText } from './holderLabel.js'
import { SIDES, byAccount, sharesText } from './accountUse.js'
import { dayText, hoursText, pctText } from './listFormat.js'
import { timeText } from './recordLines.js'
import { dueKindText } from './dueKind.js'
import { originOf } from './originView.js'
import { hasEstimateBelow } from './sheetEdit.js'
import { startedByText } from './startedBy.js'
import { evidenceWrittenAt, rowWrittenAt } from './refs/writtenAt.js'
import { counterpartOf, tabName } from './yourTurnRow.js'

const SEPARATOR = ' › '

/** @typedef {{ key: string, lines: (string | { text: string, href: string })[], scroll?: boolean, writtenAt?: string | null }} SheetField `lines` are the lines of the value, none for a field with nothing in it; a line given as `{ text, href }` is a link (to a web address, or a conversation: `external: false` opens in the same window); `scroll` keeps a long value inside the field; `writtenAt` is when the lines were written (`refs/writtenAt.js`; none for a field of an event) */

const lines = (value) => (value === null || value === undefined || value === '' ? [] : [String(value)])

/** The titles of the rows above `item`, from the goal down, joined as the path of the row. */
export function pathText(item, byId) {
  const titles = []
  for (let above = byId.get(item.parent_id); above && titles.length < byId.size; above = byId.get(above.parent_id)) titles.unshift(above.title)
  return titles.join(SEPARATOR)
}

function amountText(head, children, hours, t) {
  const parts = []
  if (head !== null && head !== undefined) parts.push(t('deck.sheet_amount_head', { value: pctText(head) }))
  if (children !== null && children !== undefined) parts.push(t('deck.sheet_amount_children', { value: pctText(children) }))
  if (hours !== null && hours !== undefined) parts.push(hoursText(hours))
  return parts.join(' · ')
}

/**
 * The lines of the estimate or of the actual: each side with its account when the row says its accounts (`account_use`), one line while each side is of one
 * account and a line for each side once one is of more; the % fields as they are for a row that does not.
 */
function amountLines(item, prefix, kind, t) {
  const hours = item[`${prefix}_hours`]
  if (!item.account_use) return lines(amountText(item[`${prefix}_head_pct`], item[`${prefix}_children_pct`], hours, t))
  const sides = SIDES.map((side) => ({ side, shares: byAccount(item.account_use[kind].filter((share) => share.side === side)) })).filter(({ shares }) => shares.length > 0)
  const parts = sides.map(({ side, shares }) => t(`deck.sheet_amount_${side}`, { value: sharesText(shares, t) }))
  if (hours !== null && hours !== undefined) parts.push(hoursText(hours))
  return sides.some(({ shares }) => shares.length > 1) ? parts : lines(parts.join(' · '))
}

function dependencyLines(item, links, byId, t) {
  const titleOf = (id, outside) => (id === null ? outside : byId.get(id)?.title ?? `#${id}`)
  return links.flatMap((link) => {
    if (link.kind === 'depends' && link.item_id === item.id) return [t('deck.sheet_depends_on', { title: titleOf(link.other_id, link.external_db) })]
    if (link.kind === 'depends' && link.other_id === item.id) return [t('deck.sheet_depended_by', { title: titleOf(link.item_id, '') })]
    return []
  })
}

/** How a project or a milestone stands, as Deck derives it (`situation`: on track, at risk or late, and why): the word, then a line for each reason. Nothing is written by hand. */
function situationLines(item, t) {
  if (!item.situation) return []
  return [t(`deck.page_situation_${item.situation.level}`), ...(item.situation.why ?? [])]
}

/** What the row says of why it is made, as the sheet writes it: `purpose`, `origin` (a link when it is an address) and `for_whom`, each marked when it is the row above's, the operator named for a book of their own. */
function whyFields(item, t) {
  const why = item.why ?? {}
  const above = (name) => (why.from_above ?? []).includes(name)
  const mark = (name, text) => (text && above(name) ? `${text} ${t('deck.from_above')}` : text)
  const origin = originOf(why.origin ?? item.origin, t)
  const forWhom = why.for_whom ?? item.for_whom ?? (why.for_whom_is_operator ? t('deck.assignee_operator') : '')
  return {
    purpose: lines(mark('purpose', why.purpose ?? item.purpose)),
    origin: !origin ? [] : [origin.href ? { text: mark('origin', origin.text), href: origin.href, external: origin.external } : mark('origin', origin.text)],
    forWhom: lines(mark('for_whom', forWhom)),
  }
}

/** The name of the tab a row talks with, as "your turn" writes it: none for a tab that is not listed, one of another machine among them. */
function talkingTab(item, tabs) {
  return tabName(counterpartOf(item.counterpart_tab, item.machine ? null : tabs[item.counterpart_tab] ?? null))
}

/** When the words of the field `key` were written: the proof as `refs/writtenAt.js` says, what a row above wrote when that row was made. */
function writtenAtOf(item, key, byId) {
  if (key === 'done_evidence') return evidenceWrittenAt(item)
  if (!(item.why?.from_above ?? []).includes(key)) return rowWrittenAt(item)
  let above = byId.get(item.parent_id)
  for (let steps = 1; above && !above[key] && steps < byId.size; steps += 1) above = byId.get(above.parent_id)
  return rowWrittenAt(above)
}

/**
 * Every field of a row, as the sheet writes them.
 * @param {import('./boardData.js').Item} item
 * @param {{ t: Function, today: string | null, byId: Map<number, import('./boardData.js').Item>, links: object[], withAgent: boolean, tabs?: Record<string, object> }} context
 *   `today` is the day on the backend's machine (the list's way of writing a day), `byId` are the rows of the row's book (for the path and the titles of what it depends on), `links` the lines between them, `tabs` the tabs of the list by id
 * @returns {SheetField[]}
 */
export function sheetFields(item, { t, today, byId, links, withAgent, tabs = {} }) {
  const words = { t, withAgent, machine: item.machine || null }
  const why = whyFields(item, t)
  const fields = [
    { key: 'path', lines: lines(pathText(item, byId)) },
    ...(item.level === 'goal' ? [{ key: 'overview', lines: lines(item.overview) }] : []),
    { key: 'description', lines: lines(item.description) },
    { key: 'purpose', lines: why.purpose },
    { key: 'origin', lines: why.origin },
    { key: 'for_whom', lines: why.forWhom },
    { key: 'done_condition', lines: lines(item.done_condition) },
    { key: 'deliverable', lines: lines(item.deliverable) },
    { key: 'done_evidence', lines: lines(item.done_evidence) },
    { key: 'wait', lines: [...lines(whoText(item.waiting_on, words)), ...lines(item.wait_condition)] },
    ...(item.hold_reason ? [{ key: 'hold_reason', lines: lines(item.hold_reason) }] : []),
    { key: 'next_check', lines: lines(dayText(item.next_check, today)) },
    { key: 'next_step', lines: lines(item.next_step) },
    { key: 'conclusion', lines: lines(item.conclusion) },
    { key: 'recommendation', lines: lines(item.recommendation) },
    { key: 'candidates', lines: item.candidates ?? [] },
    { key: 'answer', lines: lines(item.answer) },
    { key: 'estimate', lines: [...amountLines(item, 'estimate', 'estimate', t), ...(hasEstimateBelow(item, [...byId.values()]) ? [t('deck.sheet_estimate_summed')] : [])] },
    { key: 'actual', lines: amountLines(item, 'actual', 'spent', t) },
    { key: 'start_planned', lines: lines(dayText(item.start_planned, today)) },
    { key: 'start_actual', lines: lines(dayText(item.start_actual, today)) },
    { key: 'due', lines: lines(dayText(item.due, today)) },
    { key: 'due_kind', lines: lines(dueKindText(item, t)) },
    { key: 'deadline', lines: item.deadline ? [item.deadline_with ? t('deck.sheet_deadline_with', { date: dayText(item.deadline, today), who: item.deadline_with }) : dayText(item.deadline, today)] : [] },
    { key: 'dependency', lines: dependencyLines(item, links, byId, t) },
    { key: 'labels', lines: (item.labels ?? []).map((label) => `#${label}`) },
    { key: 'owner', lines: lines(whoText(item.owner, words)) },
    { key: 'assignee', lines: lines(whoText(item.assignee, words)) },
    { key: 'counterpart_tab', lines: lines(talkingTab(item, tabs)) },
    { key: 'situation', lines: situationLines(item, t) },
    { key: 'cancel_reason', lines: lines(item.cancel_reason) },
    { key: 'started_by', lines: lines(startedByText(item.started_by, t)) },
    { key: 'asked_words', lines: lines(item.asked_words) },
    { key: 'request_text', lines: lines(item.request_text) },
    { key: 'work_path', lines: lines(item.work_path) },
    { key: 'question_due', lines: lines(dayText(item.question_due, today)) },
    { key: 'state_at', lines: lines(item.state_at && timeText(item.state_at)) },
    { key: 'marks', lines: (item.marks ?? []).map((mark) => t(`deck.mark_${mark}`)) },
    { key: 'done_at', lines: lines(item.done_at && timeText(item.done_at)) },
    { key: 'created_at', lines: lines(item.created_at && timeText(item.created_at)) },
    { key: 'updated_at', lines: lines(item.updated_at && timeText(item.updated_at)) },
    { key: 'where', lines: lines(`${item.book} #${item.id}`) },
  ]
  return fields.map((field) => ({ ...field, writtenAt: writtenAtOf(item, field.key, byId) }))
}
