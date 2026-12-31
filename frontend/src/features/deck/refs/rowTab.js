// The tab of the row a sentence stands in, when the row is kept on another machine (`lookAtOf(row).tabId`): the paths the
// sentence names are files of that machine. Null for a row of this machine, whose paths open here. Given by the drawers of
// "your turn" (`RowDrawer.jsx`, `DoRow.jsx`), read by `RefPart.jsx`.
import { createContext } from 'react'

export const RowTabContext = createContext(null)

/** @param {{ machine: string | null, lookAt: { tabId: string | null } }} row a row of "your turn" (`yourTurnRow.js`) */
export const tabOfAnotherMachine = (row) => (row.machine ? row.lookAt.tabId : null)
