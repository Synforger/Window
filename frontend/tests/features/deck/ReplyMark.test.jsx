// @vitest-environment jsdom
//
// "A reply came": an answer to words sent from a row is marked on the row until the sheet shows it. A press of the mark opens the sheet of the row; a row of "your turn" that has no
// other place stands as a line among the news; the sheet says it showed the reply once it is looked at, and not while its tab is hidden.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, renderHook, cleanup, fireEvent, screen, act, waitFor } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchYourTurn: vi.fn(), fetchChanges: vi.fn(), fetchItems: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
const talk = vi.hoisted(() => ({ fetchRowTalks: vi.fn(), postTalksSeen: vi.fn() }))
vi.mock('../../../src/features/deck/talkApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...talk }))

import ReplyMark from '../../../src/features/deck/ReplyMark.jsx'
import YourTurn from '../../../src/features/deck/YourTurn.jsx'
import { useRowTalks } from '../../../src/features/deck/useRowTalks.js'
import { timeText } from '../../../src/features/deck/recordLines.js'
import { applyDeckFrame, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetBoard } from '../../../src/features/deck/boardState.js'
import { choose, resetSeats, TURN_WATCH } from '../../../src/features/deck/seatState.js'
import { closeSheet, getSnapshot as getSheet } from '../../../src/features/deck/sheetState.js'
import { SAMPLE_RESPONSE } from './sampleYourTurn.js'

const REPLY = { item: { ...SAMPLE_RESPONSE.open[0].item, id: 71, title: 'Fix the table', state: 'todo', unseen_reply: true }, talk: 5, at: '2026-12-13T00:00:00+00:00', writer_id: 'tab-deck' }
let visibility

beforeEach(() => {
  visibility = 'visible'
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility)
  api.fetchYourTurn.mockResolvedValue({ ...SAMPLE_RESPONSE, open: [], answered: [], proposals: [], news: [], replies: [REPLY] })
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  api.fetchItems.mockResolvedValue({ ok: true, today: '2026-12-13', books: [], machines: [], peer_machines: [], peer_unreachable: [], peer_down: {} })
  talk.postTalksSeen.mockResolvedValue({ ok: true })
})

afterEach(() => {
  cleanup()
  act(() => { resetDeck(); resetBoard(); resetSeats(); closeSheet() })
  vi.restoreAllMocks()
  vi.resetAllMocks()
})

describe('the mark of a reply', () => {
  it('opens the sheet of its row, and a row of another machine has none', () => {
    const under = vi.fn()
    render(<div onClick={under}><ReplyMark row={{ book: 'personal', id: 71 }} /></div>)
    fireEvent.click(screen.getByTestId('deck-reply-mark'))
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 71 })
    expect(under).not.toHaveBeenCalled()
    cleanup()
    render(<ReplyMark row={{ book: 'personal', id: 71, machine: 'home' }} />)
    expect(screen.queryByTestId('deck-reply-mark')).toBeNull()
  })

  it('stands among the news of your turn as a line of its own with the way to the sheet and nothing to mark seen, and is counted there', async () => {
    act(() => { applyDeckFrame({ revisions: { personal: 1 }, your_turn: 0 }); choose({ turnView: TURN_WATCH }) })
    render(<YourTurn />)
    const line = await screen.findByTestId('deck-news-row')
    expect(line.textContent).toContain('Fix the table')
    // the time of the reply is the machine's own, as the talk in the sheet writes it (the book keeps UTC)
    expect(line.textContent).toContain(timeText(REPLY.at))
    expect(line.querySelector('[data-testid="deck-news-seen"]')).toBeNull()
    expect(screen.getByTestId('deck-watch').textContent).toContain('Replies, and done as you asked (1)')
    fireEvent.click(line.querySelector('[data-testid="deck-reply-mark"]'))
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 71 })
  })

  it('is said to be seen once the talk that holds the reply is looked at, and not while the tab is hidden', async () => {
    visibility = 'hidden'
    talk.fetchRowTalks.mockResolvedValue({ talks: [{ id: 4, state: 'answered', unseen: false }, { id: 5, state: 'answered', unseen: true }] })
    const { result } = renderHook(() => useRowTalks({ book: 'personal', id: 71 }))
    await waitFor(() => expect(result.current.talks).toHaveLength(2))
    expect(talk.postTalksSeen).not.toHaveBeenCalled()
    visibility = 'visible'
    act(() => { document.dispatchEvent(new Event('visibilitychange')) })
    expect(talk.postTalksSeen).toHaveBeenCalledTimes(1)
    expect(talk.postTalksSeen).toHaveBeenCalledWith({ book: 'personal', id: 71, talks: [5] })
  })
})
