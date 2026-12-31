// The way of a row of "your turn" to its conversation. A row of the operator's has one door, `POST /deck/operator/items/{book}/{item}/conversation`: no fork is made,
// the door answers with the tab that asked the question (the tab of the tier that holds the row when that tab is gone), which is started in the background when it sleeps.
// A proposal has one door too, `POST /deck/operator/proposals/{book}/{proposal}/conversation`, and a card of a change has none of its
// own: they go to the tab that put it forward, a tab that sleeps being opened first (`POST /deck/operator/tabs/{tab}/open`). The cards
// show the button only while that tab is alive (the backend's `tab_alive` and `writer_alive`), so a gone tab is never gone to. Each door answers with the tab at once, and the screen moves to it without waiting for its claude, which starts in
// the background (the tab says `waking` in the overview, and `TabWakingNote` says so in the conversation). The sentence for the field of the conversation
// (`talkPrefill.js`) is written before the screen moves. A failure (no tab holds the row, or it cannot be reached) keeps the screen where it is and gives the
// sentence for the row. When the tab of a row runs on the other machine, the door opens no tab and answers `{machine, url}`: that page is opened instead, as "Talk ›" of a row of
// that machine is, and the screen stays.
// The news of a row done goes to the tab that closed the row while it is there, and by the row's door when it is gone (`NewsRow.jsx`).
// Used by the rows of the screen.

import { useCallback, useState } from 'react'
import { tRaw } from '../../i18n/t.js'
import { proposalPrefill, questionPrefill } from './talkPrefill.js'
import { openPreferringApp } from '../../_common/appLink.js'
import { setPrefill } from '../../state/inputPrefill.js'
import { getSnapshot as getSessionsSnapshot, selectTab } from '../../state/sessions.js'
import { refetchFromBackend } from '../session-drawer/useSessions.js'
import { setOverlay } from '../../state/ui.js'
import { DeckApiError, postOpenProposalConversation, postOpenRowConversation, postOpenTab } from './deckApi.js'
import { needsOpening } from './yourTurnRow.js'

/** Whether the screen's list has the tab (a conversation the screen has no row for cannot be shown). */
const listHas = (sid) => getSessionsSnapshot().sessions.some((session) => session.id === sid)

/** Move to the conversation of a tab and leave the Deck screen (the answer is given there, in the usual talk screen). */
export function moveToConversation(sid) {
  selectTab(sid)
  setOverlay('deck', false)
}

/**
 * Go to the conversation of a row, as the "Talk ›" of the row does, without the row on this screen: the page `?deck=talk&book=&id=&title=` of a client is what another machine's
 * screen opens for a row kept here. The door chooses the tab (the one that asked, woken when asleep, else the tab of the tier that holds the row), the screen moves to it, and the
 * field of the conversation says what the talk is about (`title` is optional). A failure leaves the screen where it is and is returned.
 * @param {{ book: string, id: number, title?: string }} row
 * @returns {Promise<DeckApiError | null>} null when the screen moved
 */
export async function openRowTalk({ book, id, title = '' }) {
  try {
    const opened = await postOpenRowConversation({ book, id })
    // no press stands behind this page's load, so a new window would be blocked: the page itself moves
    if (opened.url) {
      window.location.assign(opened.url)
      return null
    }
    if (!listHas(opened.tab)) await refetchFromBackend()
    setPrefill(opened.tab, title ? questionPrefill({ title }, tRaw) : '', { book, id })
    moveToConversation(opened.tab)
    return null
  } catch (caught) {
    return caught instanceof DeckApiError ? caught : new DeckApiError('network', '', 0)
  }
}

/**
 * The same for a proposal (`?deck=talk&book=&proposal=`): the tab that put it forward, else the tab of its tier; the field of the conversation says what the talk is about when the page carries `summary`.
 * @param {{ book: string, proposal: number, summary?: string }} bundle
 * @returns {Promise<DeckApiError | null>} null when the screen moved
 */
export async function openProposalTalk({ book, proposal, summary = '' }) {
  try {
    const opened = await postOpenProposalConversation({ book, proposal })
    if (opened.url) {
      window.location.assign(opened.url)
      return null
    }
    if (!listHas(opened.tab)) await refetchFromBackend()
    setPrefill(opened.tab, summary ? proposalPrefill({ summary }, '', tRaw) : '')
    moveToConversation(opened.tab)
    return null
  } catch (caught) {
    return caught instanceof DeckApiError ? caught : new DeckApiError('network', '', 0)
  }
}

/**
 * @param {{ id: string, kind: string, asleep: boolean } | null} counterpart the tab of the row (see `counterpartOf`)
 * @param {{ book: string, id: number } | null} [row] the row, for a row of the operator's: its way to a conversation is the row's door
 * @param {{ book: string, id: number } | null} [proposal] the proposal, for a card of one: its way to a conversation is the proposal's door
 * @param {string} [prefill] the sentence written in the input field of the conversation the screen moves to (`talkPrefill.js`), which the operator sends;
 *   `About the question '<title>': ` for a question, as for an answered row
 * @param {{ keptInTalk?: boolean, talkRow?: { book: string, id: number } | null }} [options] `keptInTalk` false for a sentence that names no one row (the changes of a card), so what is sent with it
 *   is not kept in a talk; `talkRow` the row the sentence is about when the screen goes to a tab without the row's door (the news of a row done), else `row`
 * @returns {{ go: (() => Promise<void>) | null, opening: boolean, error: Error | null }} `go` is null for a card with no tab to go to
 */
export function useGoToConversation(counterpart, row = null, proposal = null, prefill = '', { keptInTalk = true, talkRow = row } = {}) {
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState(null)
  const id = counterpart?.id
  const opens = counterpart ? needsOpening(counterpart) : false
  const book = row?.book
  const rowId = row?.id
  const viaRow = !!row
  const talkBook = talkRow?.book
  const talkId = talkRow?.id
  const proposalBook = proposal?.book
  const proposalId = proposal?.id
  const viaProposal = !!proposal

  const go = useCallback(async () => {
    setError(null)
    let target = id
    if (viaRow || viaProposal || opens) {
      setOpening(true)
      try {
        if (viaProposal || viaRow) {
          const opened = viaProposal
            ? await postOpenProposalConversation({ book: proposalBook, proposal: proposalId })
            : await postOpenRowConversation({ book, id: rowId })
          if (opened.url) {
            setOpening(false)
            // the press is over once the door has answered, and iOS blocks a new window then
            openPreferringApp(opened.url, window, { outsidePress: true })
            return
          }
          target = opened.tab
        } else {
          await postOpenTab(id)
        }
        // a tab the screen's list lacks (one made on another device) is asked for before the screen moves, or the list would put the screen back
        if (!listHas(target)) await refetchFromBackend()
      } catch (caught) {
        setError(caught instanceof DeckApiError ? caught : new DeckApiError('network', '', 0))
        setOpening(false)
        return
      }
      setOpening(false)
    }
    // written before the screen moves, so that the field of the conversation has it when it appears
    setPrefill(target, prefill, keptInTalk && talkId !== undefined ? { book: talkBook, id: talkId } : null)
    moveToConversation(target)
  }, [id, opens, viaRow, book, rowId, viaProposal, proposalBook, proposalId, prefill, keptInTalk, talkBook, talkId])

  return { go: id || viaRow || viaProposal ? go : null, opening, error }
}
