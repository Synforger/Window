// The line the backend adds to words the operator wrote on the screen of a Deck row, on a line of its own:
// `[Deck の行の画面から <book>#<number>]` (`backend/_common/typed_words.py` writes it, and a backend test holds the two equal).
// The record keeps it; the conversation shows the words as they were typed, with the row in a chip.

const ROW_LINE = /^[ \t]*\[Deck の行の画面から ([^\n]+#[0-9]+)\][ \t]*$/

/** `{ row, text }` (the row as `<book>#<number>`, and the words without the line) of a message written on a row's screen, else null. */
export function parseRowLine(text) {
  if (typeof text !== 'string') return null
  const lines = text.split('\n')
  const found = lines.map((line) => ROW_LINE.exec(line)).find(Boolean)
  return found ? { row: found[1], text: lines.filter((line) => !ROW_LINE.test(line)).join('\n').trim() } : null
}
