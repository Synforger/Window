// Where the system cards stand in a conversation, and which of them say why a turn started (called by
// processStreamEvent and MessageList). Pure.
//
// Claude Code writes two rows for a notice that waited: one as it was queued and one as it started a turn
// (`startsTurn`). The card stands at the second, right above the reply. A notice taken in the middle of a turn has no
// second row, and its card stays at the first.

// The same words a later turn was started by (a watch that says them twice) get `<key>@<ts>`.
function isSameNotice(message, card) {
  return message.role === 'system' && message.kind === card.kind
    && (message.uuid === card.uuid || !!message.uuid?.startsWith(`${card.uuid}@`))
}

/** `messages` with `card` taken in; the same list when the card is already where it belongs. */
export function placeCard(messages, card) {
  if (!card.uuid) return [...messages, card]
  if (!card.startsTurn) return messages.some(m => isSameNotice(m, card)) ? messages : [...messages, card]
  if (messages.some(m => isSameNotice(m, card) && m.startsTurn && m.ts === card.ts)) return messages
  const queued = messages.find(m => isSameNotice(m, card) && !m.startsTurn)
  // the card keeps its id, so one that is open stays open where it moves to
  if (queued) return [...messages.filter(m => m !== queued), { ...card, id: queued.id, uuid: queued.uuid }]
  const again = messages.some(m => isSameNotice(m, card))
  return [...messages, again ? { ...card, uuid: `${card.uuid}@${card.ts}` } : card]
}

/**
 * The ids of the cards whose turn has a reply, from the messages in the order shown. The next message that is no card
 * says it: a reply, or somebody's words when nothing took the notice up (a Claude started again writes the notice of
 * a command it lost and waits).
 */
export function answeredNotices(messages) {
  const answered = new Set()
  let waiting = []
  for (const message of messages) {
    if (message.role === 'system') {
      if (message.kind === 'session_end') waiting = []
      else if (message.startsTurn) waiting.push(message.id)
      continue
    }
    if (message.role === 'agent') for (const id of waiting) answered.add(id)
    waiting = []
  }
  return answered
}
