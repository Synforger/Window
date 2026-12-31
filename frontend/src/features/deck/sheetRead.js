// The fields of the open sheet of a row as it is read: only those that hold something, in the order a reader wants them (what it is done by and how far it is, then who and when, then why, then the rest), each
// kept as `sheetFields.js` wrote it. The fields not named here follow in the order they came. A field the story above has told (`rowStory.js`) is left out. No
// screen, no request. Used by `ItemSheet.jsx`.

const READ_ORDER = [
  'done_evidence', 'done_condition', 'deliverable', 'next_step', 'wait', 'hold_reason', 'next_check', 'situation',
  'assignee', 'owner', 'due', 'due_kind', 'deadline', 'start_planned', 'start_actual', 'estimate', 'actual', 'dependency',
  'overview', 'description', 'purpose', 'origin', 'for_whom', 'started_by', 'asked_words', 'request_text', 'conclusion', 'recommendation', 'candidates', 'answer',
]

/** `field` without what the story has told of it, null when nothing is left to read. Of `wait` only the condition is told: who is waited for stays. */
function untold(field, told) {
  if (field.key === 'wait' && told.includes('wait_condition')) return { ...field, lines: field.lines.slice(0, -1) } // the condition is the last line
  return told.includes(field.key) ? null : field
}

/**
 * @param {import('./sheetFields.js').SheetField[]} fields every field of the row, as `sheetFields` gives them
 * @param {string[]} [told] the keys the story of the row has told (`storyOf`)
 */
export function readFields(fields, told = []) {
  const rank = (key) => {
    const at = READ_ORDER.indexOf(key)
    return at === -1 ? READ_ORDER.length : at
  }
  return fields.map((field) => untold(field, told)).filter((field) => field && field.lines.length > 0).map((field, at) => ({ field, at })).sort((a, b) => rank(a.field.key) - rank(b.field.key) || a.at - b.at).map(({ field }) => field)
}
