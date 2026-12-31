// The sends of this screen that have no answer yet: a message, an attachment or a key, from the press until the backend
// answered or the screen gave up. A reload meanwhile would lose them, so it waits for them (`main.jsx`). Written by
// `features/chat/useChatStream.js`.

import { createStore } from './_store.js'

const store = createStore({ count: 0 }, { name: 'pendingSends' })

export const hasPendingSends = () => store.getSnapshot().count > 0
export const subscribePendingSends = (listener) => store.subscribe(listener)

/** Counts one send until the function returned is called; a second call of it does nothing. */
export function holdPendingSend() {
  store.setState((prev) => ({ count: prev.count + 1 }))
  let isHeld = true
  return () => {
    if (!isHeld) return
    isHeld = false
    store.setState((prev) => ({ count: prev.count - 1 }))
  }
}
