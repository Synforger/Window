// What the operator has ticked to run, and how the panel under the table stands: held by the screen only, nothing is written until the run is started.
// `refused` keeps what the last start would not take, until it is closed.

import { useSyncExternalStore } from 'react'
import { createStore } from '../../../state/_store.js'

const INITIAL = Object.freeze({ picking: false, picked: Object.freeze([]), big: false, height: null, refused: Object.freeze([]) })

const store = createStore(INITIAL, { name: 'deck-run-pick' })

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)
const change = (values) => store.setState({ ...store.getSnapshot(), ...values })

export const startPicking = () => change({ picking: true, picked: [], big: false, refused: [] })

export function stopPicking() {
  if (store.getSnapshot().picking) change({ picking: false, picked: [], big: false })
}

/** Tick (`on`) or untick the rows of `keys`. */
export function setPicked(keys, on) {
  const picked = new Set(store.getSnapshot().picked)
  for (const key of keys) {
    if (on) picked.add(key)
    else picked.delete(key)
  }
  change({ picked: [...picked] })
}

export const setBig = (big) => change({ big })
export const setHeight = (height) => change({ height })

/** @param {{ book: string, item: number, code: string, title: string }[]} refused */
export const setRefused = (refused) => change({ refused })

export const resetPick = () => store.setState(INITIAL)

export const usePick = () => useSyncExternalStore(subscribe, getSnapshot)
