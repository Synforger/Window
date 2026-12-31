// What the operator chose in the "Display" face of the task seat and of the calendar seat, and what the table of the task seat reads: how the done rows show (`closedMode`: hidden,
// together at the foot of their parent, or in the flow of the order), whether the cancelled rows and the provisional rows (one value for both seats) show,
// the kind of row the table lists (`rowKind`), the columns it shows (`columns`, null for the ones the row kind and the headings leave), the order of its columns (any number, `tableSort`), the headings it puts its rows under
// (`tableGroup`, any number; "your turn" has its own three: `turnGroup`, `turnSort`, `turnColumns`), whether a PJ's tasks are cut by label (`labelSplit`, read by the kanban and the gantt too), and which kinds of row
// are open at first (`openLevels`, see boardData.js), and how the rows of a table are laid out (`tableLayout`, one for every screen: a page's own copy does not hold it). Unlike the choices of seatState.js these are kept on this device, so a reload starts from what was chosen. The view a preset keeps
// (table/presetState.js) is a copy of these. Read by the views, the calendar seat and the bars.

import { useSyncExternalStore } from 'react'
import { LS_DECK_DISPLAY } from '../../_common/constants.js'
import { lsGet, lsRemove, lsSet } from '../../_common/storage.js'
import { createStore } from '../../state/_store.js'
import { layered } from './viewLayer.js'
import { DEFAULT_OPEN_LEVELS } from './boardData.js'
import { DEFAULT_TABLE_VIEW, LAYOUTS, LAYOUT_AUTO, isOldFirstOrder, readTableView } from './table/viewShape.js'
import { DEFAULT_TURN_VIEW, readTurnView } from './turn/turnShape.js'

const INITIAL = { ...DEFAULT_TABLE_VIEW, ...DEFAULT_TURN_VIEW, openLevels: DEFAULT_OPEN_LEVELS, tableLayout: LAYOUT_AUTO }

/**
 * Whether a memory holds the order the table used to begin with (the state, then the due day) and nobody chose it: a memory of that time names `showRequests`, which no memory written since does.
 * It is read as the order the table begins with now; the same order chosen today is kept.
 */
const hasOldFirstOrder = (saved) => 'showRequests' in saved && isOldFirstOrder(saved.tableSort)

/** What the device remembers, each value taken only when it has the right shape (a broken or older value starts from the first one). */
function remembered() {
  const saved = lsGet(LS_DECK_DISPLAY, null)
  if (!saved || typeof saved !== 'object') return INITIAL
  const openLevels = Object.fromEntries(Object.entries(DEFAULT_OPEN_LEVELS).map(([kind, open]) => [kind, typeof saved.openLevels?.[kind] === 'boolean' ? saved.openLevels[kind] : open]))
  const table = readTableView(saved)
  const tableLayout = LAYOUTS.includes(saved.tableLayout) ? saved.tableLayout : LAYOUT_AUTO
  return { ...table, ...readTurnView(saved), ...(hasOldFirstOrder(saved) ? { tableSort: DEFAULT_TABLE_VIEW.tableSort } : {}), openLevels, tableLayout }
}

// the layout stays out of the layer a page stands over the choices, so that every screen reads the same one
const store = layered(createStore(remembered(), { name: 'deck-display' }), Object.keys(INITIAL).filter((key) => key !== 'tableLayout'))

export const getSnapshot = () => store.getSnapshot()
export const subscribe = (listener) => store.subscribe(listener)

/** Put `values` among the choices and keep them on the device. */
export function chooseDisplay(values) {
  // choosing the headings is what ends the first form of the gantt (viewForKind in table/viewShape.js)
  const next = { ...store.getSnapshot(), ...values, ...(values.tableGroup && values.groupChosen === undefined ? { groupChosen: true } : {}) }
  store.setState(next)
  if (!store.isLayered()) lsSet(LS_DECK_DISPLAY, next)
  else if (values.tableLayout) lsSet(LS_DECK_DISPLAY, store.baseSnapshot())
}

/** Open (or fold) one kind of row at first: `kind` is a key of `openLevels`. */
export const chooseOpen = (kind, open) => chooseDisplay({ openLevels: { ...store.getSnapshot().openLevels, [kind]: open } })

/** Forget what was chosen, on the device too (a test starts from the same place). */
export function resetDisplay() {
  lsRemove(LS_DECK_DISPLAY)
  store.setState(INITIAL)
}

/** → the choices of the face, `choose` and `chooseOpen`. `showDone` is true when done rows show at all (`closedMode` is not `hide`); cancelled rows follow `showCancelled` alone, so each is asked for on its own. */
export function useDisplay() {
  const display = useSyncExternalStore(subscribe, getSnapshot)
  return { ...display, showDone: display.closedMode !== 'hide', choose: chooseDisplay, chooseOpen }
}
