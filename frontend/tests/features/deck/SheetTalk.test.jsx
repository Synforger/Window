// @vitest-environment jsdom
//
// The talk above the field of the open sheet of a task or a request: what the operator asked and what the tabs answered, read again only while a line waits, the line that
// a send adds, the refusals that keep the words in the field, and "Talk ›" when the tab of the row runs on the other machine.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, within, renderHook } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchRecord: vi.fn(), fetchRowTalks: vi.fn(), postRowMessage: vi.fn(), postOpenRowConversation: vi.fn(), openPreferringApp: vi.fn(), fetchQuestionsOf: vi.fn() }))
vi.mock('../../../src/transport/select.ts', () => ({ overviewSse: { subscribe: () => () => {} } }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/talkApi.js', () => ({ fetchRowTalks: api.fetchRowTalks, postChatTalk: vi.fn() }))
vi.mock('../../../src/features/deck/sheetSend.js', () => ({ postRowMessage: api.postRowMessage }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchQuestionsOf: api.fetchQuestionsOf, fetchTimeline: vi.fn() }))
vi.mock('../../../src/_common/appLink.js', () => ({ openPreferringApp: api.openPreferringApp }))

import DeckSheet from '../../../src/features/deck/DeckSheet.jsx'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import { DeckApiError } from '../../../src/features/deck/deckApi.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { closeSheet, openRowSheet } from '../../../src/features/deck/sheetState.js'
import { openRowTalk, useGoToConversation } from '../../../src/features/deck/useGoToConversation.js'
import { KEPT_SHARE_MAX, keptHeight } from '../../../src/features/deck/useKeptBody.js'
import { TALKS_POLL_MS } from '../../../src/features/deck/useRowTalks.js'
import { getSnapshot as getPrefills, takeHeadedRow, takePrefill } from '../../../src/state/inputPrefill.js'
import { getSnapshot as getSessions, setSessions } from '../../../src/state/sessions.js'
import { OUTLOOK_RESPONSE, TIER_DECK, TODAY, row } from './sampleBoard.js'

const ROWS = [
  row(1, 'goal', null, 1, 'Ship Deck'),
  row(2, 'project', 1, 1, 'Deck core', { owner: TIER_DECK }),
  row(3, 'task', 2, 1, 'Doors for the tabs', { state: 'doing', assignee: TIER_DECK }),
  row(4, 'subtask', 3, 1, 'Agree to the permission', { assignee: 'operator', due: '2026-12-13' }),
]
const line = (id, extra = {}) => ({
  id, words: `question ${id}`, sent_at: '2026-12-29T05:36:00+09:00', via: 'sheet', tab: 'tab-deck', tab_name: 'Deck tab', state: 'answered', reply: `answer ${id}`, replied_at: '2026-12-29T05:40:00+09:00', ...extra,
})
const open = async (id = 3) => {
  render(<DeckSheet />)
  await act(async () => applyBoardRead({ items: { today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] }, outlook: OUTLOOK_RESPONSE }))
  await act(async () => openRowSheet('personal', id))
}
const lines = () => screen.queryAllByTestId('deck-talk')
const field = () => screen.getByTestId('deck-sheet-talk-input')
const send = async (text) => {
  fireEvent.change(field(), { target: { value: text } })
  await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-talk-send')))
}

beforeEach(() => {
  api.fetchRecord.mockResolvedValue({ ok: true, events: [] })
  api.fetchQuestionsOf.mockResolvedValue([])
  api.fetchItems.mockResolvedValue({ ok: true, today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] })
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchRowTalks.mockResolvedValue({ talks: [] })
})
afterEach(() => {
  cleanup()
  act(() => { closeSheet(); resetBoard(); resetDeck(); setSessions([]) })
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.resetAllMocks()
})

describe('the height a long talk leaves to the row', () => {
  it('is down to the end of the next step, never more than its share of the sheet, and gives way on a low screen', () => {
    expect(keptHeight({ upTo: 200, sheet: 800, room: 500 })).toBe(208)
    expect(keptHeight({ upTo: 700, sheet: 800, room: 500 })).toBe(800 * KEPT_SHARE_MAX)
    expect(keptHeight({ upTo: 200, sheet: 500, room: 50 })).toBe(50)
    expect(keptHeight({ upTo: 200, sheet: 400, room: -20 })).toBe(0)
  })

  it('is held on the body only while the sheet has a talk', async () => {
    await open()
    expect(screen.getByTestId('deck-sheet-body').style.minHeight).toBe('')
    cleanup()
    act(() => closeSheet())
    api.fetchRowTalks.mockResolvedValue({ talks: [line(1)] })
    // jsdom lays nothing out, so the sheet is given a height
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(800)
    await open()
    expect(screen.getByTestId('deck-sheet-body').style.minHeight).not.toBe('')
  })
})

describe('the talk of an open sheet', () => {
  it('lines up what was asked and the answers in the order given, with the tab\'s name and the time, the answer as Markdown', async () => {
    api.fetchRowTalks.mockResolvedValue({ talks: [
      line(1, { reply: 'It is **done**.' }),
      line(2, { state: 'elsewhere', reply: null, replied_at: null }),
      line(3, { state: 'waiting', reply: null, replied_at: null, tab_name: null }),
    ] })
    await open()
    expect(api.fetchRowTalks).toHaveBeenCalledWith({ book: 'personal', id: 3 }, expect.anything())
    expect(screen.getByTestId('deck-sheet-talk').dataset.talks).toBe('3')
    // the talk stands right above the field to write in
    expect(screen.getByTestId('deck-talk-list').nextElementSibling.contains(field())).toBe(true)
    expect(screen.getAllByTestId('deck-talk-words').map((node) => node.textContent)).toEqual(['question 1', 'question 2', 'question 3'])
    const [first, second, third] = lines()
    expect(within(first).getByTestId('deck-talk-answer').textContent).toContain('Deck tab · 12-29 05:40')
    expect(within(first).getByTestId('deck-talk-answer').querySelector('strong').textContent).toBe('done')
    expect(within(second).getByTestId('deck-talk-elsewhere').textContent).toContain('The answer is in the conversation of the tab')
    expect(within(second).getByTestId('deck-talk-go').textContent).toBe('Talk ›')
    expect(within(third).getByTestId('deck-talk-waiting').textContent).toBe('Waiting for the answer')
    expect(within(third).getByTestId('deck-talk-answer').textContent).toContain('Tab')
  })

  it('has only the field for a row with no talk, and reads none for a row that is not a task or a request', async () => {
    await open(4)
    expect(api.fetchRowTalks).toHaveBeenCalledWith({ book: 'personal', id: 4 }, expect.anything())
    expect(screen.queryByTestId('deck-talk-list')).toBeNull()
    expect(screen.getByTestId('deck-sheet-talk').dataset.talks).toBeUndefined()
    cleanup()
    act(() => closeSheet())
    api.fetchRowTalks.mockClear()
    await open(1)
    expect(api.fetchRowTalks).not.toHaveBeenCalled()
  })

  it('says so when the talk cannot be read', async () => {
    api.fetchRowTalks.mockRejectedValue(new DeckApiError('network', '', 0))
    await open()
    expect(screen.getByTestId('deck-talk-unread').textContent).toBe('Could not read the talk so far')
  })

  it('reads again only while a line waits for its answer, and no more once the sheet is shut', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false })
    api.fetchRowTalks.mockResolvedValue({ talks: [line(1, { state: 'waiting', reply: null })] })
    await open()
    const reads = () => api.fetchRowTalks.mock.calls.length
    expect(reads()).toBe(1)
    await act(async () => vi.advanceTimersByTimeAsync(TALKS_POLL_MS))
    expect(reads()).toBe(2)
    api.fetchRowTalks.mockResolvedValue({ talks: [line(1)] })
    await act(async () => vi.advanceTimersByTimeAsync(TALKS_POLL_MS))
    expect(reads()).toBe(3)
    await act(async () => vi.advanceTimersByTimeAsync(TALKS_POLL_MS * 5))
    expect(reads()).toBe(3)
    cleanup()
    api.fetchRowTalks.mockResolvedValue({ talks: [line(2, { state: 'waiting', reply: null })] })
    await open()
    act(() => closeSheet())
    await act(async () => vi.advanceTimersByTimeAsync(TALKS_POLL_MS * 5))
    expect(reads()).toBe(4)
  })

  it('shows the words sent at once and says which tab they went to', async () => {
    api.postRowMessage.mockResolvedValue({ ok: true, tab: 'tab-deck', kept: false, talk: 7, tab_name: 'Deck tab' })
    await open()
    // the read after the send does not come back, so the line is the one the screen added
    api.fetchRowTalks.mockReturnValue(new Promise(() => {}))
    await send('what is this')
    expect(screen.getByTestId('deck-talk-words').textContent).toBe('what is this')
    expect(screen.getByTestId('deck-talk-waiting')).toBeTruthy()
    expect(screen.getByTestId('deck-sheet-talk-sent').textContent).toBe('Sent to “Deck tab”')
    expect(field().value).toBe('')
  })

  it.each([
    ['what the guard objects to, with the places it found', new DeckApiError('deck_refused', 'Deck に書けませんでした: a kept word', 403, [], {}, { reason: 'a kept word', hits: ['line 1'] }), 'Could not send: a kept word\nline 1'],
    ['that the other machine does not answer', new DeckApiError('deck_peer_no_answer', 'no answer', 502), 'The other machine does not answer'],
    ['that the machine of the tab cannot be reached', new DeckApiError('deck_tab_unreachable', 'x', 503, [], {}, { machine: 'other', sent: false }), 'The machine of the tab cannot be reached. Try again in a while'],
    ['that the words may have arrived when that machine fell silent after the call left', new DeckApiError('deck_tab_unreachable', 'x', 503, [], {}, { machine: 'other', sent: true }), 'The machine of the tab did not answer. The words may have arrived: look at the conversation before you send them again'],
    ['the sentence of a refusal the screen has no words for', new DeckApiError('deck_something', 'The book is shut', 409), 'Could not send: The book is shut'],
  ])('keeps the words in the field and says %s', async (_name, refusal, words) => {
    api.postRowMessage.mockRejectedValue(refusal)
    await open()
    await send('carry this over')
    expect(screen.getByTestId('deck-sheet-talk-failed').textContent).toBe(words)
    expect(field().value).toBe('carry this over')
    expect(lines()).toHaveLength(0)
  })
})

describe('"Talk ›" when the tab of the row runs on the other machine', () => {
  const THERE = { machine: 'company', url: 'https://company.example/?deck=talk&book=personal&id=3' }

  it('opens that machine\'s page as the rows of that machine do, and moves to no tab', async () => {
    api.postOpenRowConversation.mockResolvedValue(THERE)
    api.fetchRowTalks.mockResolvedValue({ talks: [line(1, { state: 'elsewhere', reply: null })] })
    await open()
    await act(async () => fireEvent.click(screen.getByTestId('deck-talk-go')))
    expect(api.openPreferringApp).toHaveBeenCalledWith(THERE.url, window, { outsidePress: true })
    expect(getSessions().activeId ?? null).toBeNull()
    expect(Object.keys(getPrefills())).toEqual([])
    expect(screen.getByTestId('deck-sheet-talk-go').disabled).toBe(false)
  })

  it('moves the page itself when it was a link that asked', async () => {
    const assign = vi.fn()
    const real = window
    vi.stubGlobal('window', new Proxy(real, { get: (target, name) => (name === 'location' ? { assign } : Reflect.get(target, name)) }))
    api.postOpenRowConversation.mockResolvedValue(THERE)
    expect(await openRowTalk({ book: 'personal', id: 3, title: 'Doors' })).toBeNull()
    expect(assign).toHaveBeenCalledWith(THERE.url)
  })

  it.each([
    ['a sentence that names a row', undefined, { book: 'personal', id: 3 }],
    ['the sentence of the changes of a card', { keptInTalk: false }, null],
  ])('pairs %s with what the talk is to keep', async (name, options, expected) => {
    const tab = `tab-${name}`
    setSessions([{ id: tab, name }])
    api.postOpenRowConversation.mockResolvedValue({ ok: true, tab })
    const { result } = renderHook(() => useGoToConversation(null, { book: 'personal', id: 3 }, null, `${name}: `, options))
    await act(async () => result.current.go())
    expect(takePrefill(tab)).toBe(`${name}: `)
    expect(takeHeadedRow(tab, `${name}: and more`)).toEqual(expected)
  })
})
