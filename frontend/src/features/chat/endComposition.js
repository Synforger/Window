// Ends a Japanese (or other IME) conversion that is still open in a field, before the screen replaces the field's
// text. Called by ChatInput when a message is sent; the watchers of the focus ask `isRefocusing`.
// WebKit keeps the conversion open in its own state when a script replaces the text under it, and from then on the
// keyboard of that page shows no candidates until the page is opened again. Taking the focus off the field ends the
// conversion the ordinary way; the focus is given back at once, inside the same tap, so the keyboard stays up.

// The field whose focus `endComposition` is giving back in this instant, or null.
let refocusingField = null

// Whether the focus `field` is getting is the one given back after ending its conversion. The watchers of the focus
// forget a conversion left behind when its field gets the focus anew, and this focus is not a new one: the conversion
// may still be open.
export function isRefocusing(field) {
  return refocusingField !== null && field === refocusingField
}

// Ends the open conversion in `field` and gives the focus back. Returns whether there was one to end.
export function endComposition(field, isComposing, doc = document) {
  if (!field || !isComposing || doc.activeElement !== field) return false
  field.blur()
  refocusingField = field
  try {
    field.focus({ preventScroll: true })
  } finally {
    refocusingField = null
  }
  return true
}
