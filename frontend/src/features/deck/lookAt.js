// What the operator opens to see what a row is about (`look_at` of a row: a plan, a page), read into what the button needs. Each entry is `<title>: <path or URL>`, the
// form the backend keeps (`backend/deck/rules/look_at.py`). Pure. Used by `LookAt.jsx` through `yourTurnRow.js` and `ItemSheet.jsx`.

const ENTRY = /^(\S.*?)\s*[:：]\s*((?:~\/|\/|https?:\/\/)\S.*)$/

/** The tab of the row as Deck names it: a tab of another machine carries that machine's name before its id, and a row of another machine with no tab names the machine alone. */
function tabOf(item) {
  if (!item.counterpart_tab) return item.machine ? `${item.machine}:` : null
  return item.machine && !item.counterpart_tab.includes(':') ? `${item.machine}:${item.counterpart_tab}` : item.counterpart_tab
}

/**
 * @param {{ look_at?: string[], counterpart_tab?: string | null, machine?: string | null }} item a row as the backend sends it
 * @returns {{ entries: { title: string, target: string, isWeb: boolean }[], tabId: string | null }} `tabId` is the tab whose machine the paths are read on
 */
export function lookAtOf(item) {
  const found = (Array.isArray(item.look_at) ? item.look_at : []).map((entry) => ENTRY.exec(entry)).filter(Boolean)
  return { entries: found.map(([, title, target]) => ({ title, target, isWeb: /^https?:/.test(target) })), tabId: tabOf(item) }
}
