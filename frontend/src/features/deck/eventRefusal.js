// The sentence for a write of an event that was refused: the words of the backend's code, with the name of the field for a value that was not taken. No screen, no request.
// Called by `EventForm.jsx` and `EventSheet.jsx`.

import { labelOr } from './labelOr.js'

/** @param {{ code: string, field?: string }} refusal @param {Function} t */
export function refusalText({ code, field }, t) {
  if (code === 'network') return t('deck.event_no_answer')
  const sentence = labelOr(t, `backend.${code}`, t('deck.event_refused', { code }))
  return sentence.replace('{field}', field ? labelOr(t, `deck.event_field_${field}`, field) : '?')
}
