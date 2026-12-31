// Keeps the sound of a microphone that opened before anyone could listen to it: loading the detection of speech takes
// seconds on a phone (its parts are some 16 MB), and what the person says meanwhile must not be lost. The pieces wait
// here in order and are handed over, all at once, to the first listener. Used by voiceInput.js.

// About a minute of pieces of 32 ms (4 MB). Past it the oldest are dropped.
export const HELD_PIECES_MAX = 1875

// Gives:
//   push(piece)                        a piece from the microphone
//   pieces(listener) -> unsubscribe    what is held, then each piece as it comes; the shape conversation.js takes
export function createSoundHold() {
  const held = []
  let listener = null
  let isOver = false
  return {
    push(piece) {
      if (listener) { listener(piece); return }
      if (isOver) return
      held.push(piece)
      if (held.length > HELD_PIECES_MAX) held.shift()
    },
    pieces(next) {
      listener = next
      for (const piece of held.splice(0)) next(piece)
      return () => {
        listener = null
        isOver = true
      }
    },
  }
}
