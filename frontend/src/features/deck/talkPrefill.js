// The sentence written in the input field of the conversation the operator is sent to by "Talk ›", so that the talk starts with what it is about. The
// operator sends it themselves (it is only written, `state/inputPrefill.js`). A question is named by its title, as an answered row is. A bundle of the
// proposals is named by its sentence (an old bundle that has none, by the heading the card shows), an answered row by its title. Pure over the cards and the words. Used by `ProposalCard.jsx`, `ChangedCard.jsx`, `YourTurnRow.jsx`, `AnsweredRow.jsx`, `DoRow.jsx`, `NewsRow.jsx`, `SheetTalk.jsx`, `UnsentWords.jsx` and `useGoToConversation.js`.
//
// The head holds a name a tab wrote, and the backend takes the head off the operator's words up to its first closing
// (`backend/_common/typed_words.py`), so a name is written with no line break and no such closing.

const inHead = (name) => String(name ?? '')
  .replace(/\s*[\r\n]+\s*/g, ' ')
  .replace(/』(?=(の答え)?について:)/g, '』 ')
  .replace(/'(?=:)/g, "' ")

/** `About the row '<title>': `. */
export function rowPrefill(row, t) {
  return t('deck.talk_prefill_row', { title: inHead(row.title) })
}

/** `About the proposal '<summary>': ` (the heading of the card when the bundle has no sentence). */
export function proposalPrefill(bundle, heading, t) {
  return t('deck.talk_prefill_proposal', { text: inHead(bundle.summary || heading) })
}

/** `About the answer to '<title of the question>': `. */
export function answeredPrefill(row, t) {
  return t('deck.talk_prefill_answered', { title: inHead(row.title) })
}

/** `About the question '<title of the question>': `. */
export function questionPrefill(row, t) {
  return t('deck.talk_prefill_question', { title: inHead(row.title) })
}

/** `About the changes '<day>, <n> rows': ` (the name the card of the changes of a tab and a day is told to the tab by). */
export function changedPrefill(label, t) {
  return t('deck.talk_prefill_changed', { text: inHead(label) })
}

/** `About the thing I do '<title>': ` (a do of the operator's). */
export function doPrefill(row, t) {
  return t('deck.talk_prefill_do', { title: inHead(row.title) })
}

/** `About the thing that was done '<title>': ` (news that a row the operator asked for is done). */
export function newsPrefill(row, t) {
  return t('deck.talk_prefill_news', { title: inHead(row.title) })
}
