// @vitest-environment jsdom
//
// The buttons of a row are the same wherever the row is opened: one table of the places (the row of "your turn", the sheet of a row) by what the row asks (a question, a thing to do)
// says which buttons stand there, and each one that stands is pressed. Which of the two a row is comes from the backend (`turn_kind` on a row of a book); a row that says nothing has
// "Talk ›" and the line to the tab alone. The question on a milestone has a button for each candidate with what it asks about above them, and no line to the tab. The sheet is opened from the drawer of the row, stays open after a press that writes, and the row leaves "your turn" with it.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, waitFor } from '@testing-library/react'

const api = vi.hoisted(() => ({
  fetchYourTurn: vi.fn(), fetchChanges: vi.fn(), fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchRecord: vi.fn(), fetchRowTalks: vi.fn(), fetchQuestionsOf: vi.fn(),
  postAnswer: vi.fn(), postState: vi.fn(), postRowMessage: vi.fn(), postOpenRowConversation: vi.fn(),
}))
vi.mock('../../../src/transport/select.ts', () => ({ overviewSse: { subscribe: () => () => {} } }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/talkApi.js', () => ({ fetchRowTalks: api.fetchRowTalks, postChatTalk: vi.fn() }))
vi.mock('../../../src/features/deck/sheetSend.js', () => ({ postRowMessage: api.postRowMessage, postRowResend: vi.fn() }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchQuestionsOf: api.fetchQuestionsOf, fetchTimeline: vi.fn() }))

import YourTurn from '../../../src/features/deck/YourTurn.jsx'
import DeckSheet from '../../../src/features/deck/DeckSheet.jsx'
import { DeckApiError } from '../../../src/features/deck/deckApi.js'
import { applyDeckFrame, getSnapshot as getDeck, resetDeck } from '../../../src/features/deck/deckState.js'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import { resetRowWrites } from '../../../src/features/deck/rowWrites.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { resetSort } from '../../../src/features/deck/sortState.js'
import { chooseDisplay, resetDisplay } from '../../../src/features/deck/displayState.js'
import { closeSheet, openRowSheet } from '../../../src/features/deck/sheetState.js'
import { setActiveId, setSessions } from '../../../src/state/sessions.js'
import { setOverlay } from '../../../src/state/ui.js'
import { OUTLOOK_RESPONSE, TIER_DECK, row } from './sampleBoard.js'
import { SAMPLE_RESPONSE } from './sampleYourTurn.js'

const TODAY = '2026-12-13'
const WAY = [{ id: 1, level: 'goal', title: 'Ship Deck' }, { id: 2, level: 'project', title: 'Deck core' }]

const QUESTION = row(3, 'task', 2, 1, 'Where do the books live?', {
  state: 'waiting', assignee: TIER_DECK, counterpart_tab: 'tab-deck', waiting_on: 'operator', wait_condition: 'Under which folder?', recommendation: 'Under the boundary', candidates: ['Under the boundary', 'In the state folder'],
  turn_kind: 'question',
})
const DO = row(4, 'task', 2, 2, 'Make the key again', {
  state: 'todo', assignee: 'operator', counterpart_tab: 'tab-deck', done_condition: 'The new key works', next_step: 'Open the key page', turn_kind: 'do', why: { origin: '', purpose: 'So the phone can sign in', for_whom: 'The team', from_above: [] },
})
const MILESTONE = row(5, 'milestone', 1, 3, 'The release', {
  state: 'todo', done_condition: 'It is out', done_evidence: 'It went out on Friday', candidates: ['Close it', 'More work'], turn_kind: 'question',
})
const ABOVE = [row(1, 'goal', null, 1, 'Ship Deck'), row(2, 'project', 1, 1, 'Deck core', { owner: TIER_DECK })]

// What the backend holds; a write changes it, and every read after it answers with the change.
let held
const entryOf = (item) => ({ kind: item.turn_kind, item: { ...item, book: 'personal' }, path: WAY, order_key: [0, 1, item.id, TODAY, 'personal', item.id] })
const write = (id, changes) => {
  held = held.map((one) => (one.id === id ? { ...one, ...changes, turn_kind: null } : one))
  return { ok: true, item: { ...held.find((one) => one.id === id), book: 'personal' } }
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-13T10:00:00'))
  held = [...ABOVE, QUESTION, DO]
  api.fetchYourTurn.mockImplementation(async () => ({ ...SAMPLE_RESPONSE, open: held.filter((one) => one.turn_kind).map(entryOf), answered: [], proposals: [], news: [], unsent: [], count: 2 }))
  api.fetchItems.mockImplementation(async () => ({ ok: true, today: TODAY, books: [{ name: 'personal', items: held.map((one) => ({ ...one, book: 'personal' })), links: [], health_advice: {} }] }))
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  api.fetchRecord.mockResolvedValue({ ok: true, events: [] })
  api.fetchQuestionsOf.mockResolvedValue([])
  api.fetchRowTalks.mockResolvedValue({ talks: [] })
  api.postRowMessage.mockResolvedValue({ ok: true, kept: false, tab: 'tab-deck', tab_name: 'Deck tab' })
  api.postOpenRowConversation.mockResolvedValue({ ok: true, tab: 'tab-deck', title: 'Deck tab', was: 'running', opened: false, fork: false, taken_over: false })
  api.postAnswer.mockImplementation(async ({ id }) => write(id, { state: 'doing', waiting_on: null, answer: 'Under the boundary' }))
  api.postState.mockImplementation(async ({ id }) => write(id, { state: 'done', done_at: '2026-12-13T10:00:00+09:00' }))
  setSessions([{ id: 'tab-deck', title: 'Deck tab', created_at: 1 }, { id: 'tab-other', title: 'Other', created_at: 2 }])
  setActiveId('tab-other')
  act(() => applyDeckFrame({ revisions: { personal: 1 }, your_turn: 2 }))
  act(() => chooseDisplay({ turnGroup: [] }))
})

afterEach(() => {
  cleanup()
  act(() => { closeSheet(); resetDeck(); resetBoard(); resetRowWrites(); resetSeats(); resetSort(); resetDisplay(); setOverlay('deck', false); setSessions([]) })
  vi.resetAllMocks()
  vi.useRealTimers()
})

const readRows = async () => act(async () => applyBoardRead({ items: await api.fetchItems(), outlook: OUTLOOK_RESPONSE }))
const unsaid = (item) => Object.fromEntries(Object.entries(item).filter(([name]) => name !== 'turn_kind'))
const inside = (place, testid) => place.querySelector(`[data-testid="${testid}"]`)
const press = async (node) => act(async () => { fireEvent.click(node) })

// Where a row is opened, by place: how it is brought to the screen and where its buttons are.
const PLACES = {
  'the row of your turn': {
    async open(item) {
      render(<YourTurn />)
      await waitFor(() => expect(screen.getByTestId('deck-switch-count-dos').textContent).toBe('1'))
      if (item.turn_kind === 'do') await press(screen.getByTestId('deck-switch-dos'))
      return screen.getByTestId(item.turn_kind === 'do' ? 'deck-do-row' : 'deck-row')
    },
    ids: (item) => ({ go: item.turn_kind === 'do' ? 'deck-do-go' : 'deck-row-go', send: 'deck-row-send' }),
  },
  'the sheet of the row': {
    async open(item) {
      render(<DeckSheet />)
      await readRows()
      await act(async () => openRowSheet('personal', item.id))
      await waitFor(() => expect(screen.getByTestId('deck-sheet-talk')).not.toBeNull())
      return screen.getByTestId('deck-sheet-talk')
    },
    ids: () => ({ go: 'deck-sheet-talk-go', send: 'deck-sheet-talk' }),
  },
}

// Which buttons stand for a row, by what it asks. The same in every place.
const TABLE = [
  { asks: 'a question', item: QUESTION, decide: true, did: false },
  { asks: 'a thing to do', item: DO, decide: false, did: true },
]

describe.each(Object.entries(PLACES))('%s', (_name, place) => {
  it.each(TABLE)('has "Talk ›", the line to the tab and the button of $asks, and each one works', async ({ item, decide, did }) => {
    const where = await place.open(item)
    const ids = place.ids(item)
    expect([!!inside(where, ids.go), !!inside(where, 'deck-decide'), !!inside(where, 'deck-do-did'), !!inside(where, `${ids.send}-input`)]).toEqual([true, decide, did, true])

    fireEvent.change(inside(where, `${ids.send}-input`), { target: { value: 'one question first' } })
    await press(inside(where, `${ids.send}-send`))
    expect(api.postRowMessage).toHaveBeenCalledWith({ book: 'personal', id: item.id, text: 'one question first' })

    await press(inside(where, ids.go))
    await waitFor(() => expect(api.postOpenRowConversation).toHaveBeenCalled())

    if (decide) {
      await press(inside(where, 'deck-decide'))
      expect(api.postAnswer).toHaveBeenCalledWith({ book: 'personal', id: item.id, recommend: true })
    } else {
      fireEvent.change(inside(where, 'deck-proposal-note-input'), { target: { value: 'at home' } })
      await press(inside(where, 'deck-do-did'))
      expect(api.postState).toHaveBeenCalledWith({ book: 'personal', id: item.id, to: 'done', evidence: 'at home' })
    }
  })
})

describe('the sheet opened from the drawer of a row of your turn', () => {
  async function both(kind) {
    render(<><YourTurn /><DeckSheet /></>)
    await waitFor(() => expect(screen.getByTestId('deck-switch-count-dos').textContent).toBe('1'))
    if (kind === 'do') await press(screen.getByTestId('deck-switch-dos'))
    const found = screen.getByTestId(kind === 'do' ? 'deck-do-row' : 'deck-row')
    await press(inside(found, 'deck-row-toggle'))
    await press(inside(found, 'deck-row-open-sheet'))
    await waitFor(() => expect(screen.getByTestId('deck-sheet-actions')).not.toBeNull())
    return screen.getByTestId('deck-sheet')
  }

  it('shows the recommendation above the button that decides by it, stays open with the new state after it, and the row leaves the questions', async () => {
    const sheet = await both('question')
    expect(inside(inside(sheet, 'deck-sheet-talk'), 'deck-row-recommend').textContent).toBe('Recommended: Under the boundary')
    await press(inside(sheet, 'deck-decide'))
    await waitFor(() => expect(inside(sheet, 'deck-decide')).toBeNull())
    expect(screen.getByTestId('deck-sheet-state').dataset.state).toBe('doing')
    expect(inside(sheet, 'deck-row-recommend')).toBeNull()
    expect(screen.getByTestId('deck-switch-count-questions').textContent).toBe('0')
    expect(getDeck().turn.open.map((entry) => entry.item.id)).toEqual([4])
  })

  it('stays open with the done state after "Did it", and the row leaves the dos', async () => {
    const sheet = await both('do')
    expect(inside(sheet, 'deck-row-recommend')).toBeNull()
    await press(inside(inside(sheet, 'deck-sheet-actions'), 'deck-do-did'))
    await waitFor(() => expect(inside(sheet, 'deck-do-did')).toBeNull())
    expect(screen.getByTestId('deck-sheet-state').dataset.state).toBe('done')
    expect(screen.getByTestId('deck-switch-count-dos').textContent).toBe('0')
  })

  it.each([['question', 'deck-decide', 'doing'], ['do', 'deck-do-did', 'done']])(
    'says the new state with the answer of the press alone, while the list is still unread: %s', async (kind, button, state) => {
      const sheet = await both(kind)
      api.fetchItems.mockImplementation(() => new Promise(() => {}))
      await press(inside(inside(sheet, 'deck-sheet-actions'), button))
      expect(screen.getByTestId('deck-sheet-state').dataset.state).toBe(state)
      expect(inside(sheet, button)).toBeNull()
    })

  it('gives the buttons back with a refusal, while the list it then reads is still unread', async () => {
    api.postState.mockRejectedValue(new DeckApiError('deck_refused', 'The row cannot be closed', 409, ['not_found']))
    const sheet = await both('do')
    api.fetchItems.mockClear()
    api.fetchItems.mockImplementation(() => new Promise(() => {}))
    await press(inside(inside(sheet, 'deck-sheet-actions'), 'deck-do-did'))
    expect(inside(inside(sheet, 'deck-sheet-actions'), 'deck-do-did').disabled).toBe(false)
    expect(api.fetchItems).toHaveBeenCalledTimes(1)
  })

  it('says a refusal under the buttons and keeps them', async () => {
    api.postState.mockRejectedValue(new DeckApiError('deck_refused', 'The row cannot be closed', 409, ['not_found']))
    const sheet = await both('do')
    await press(inside(inside(sheet, 'deck-sheet-actions'), 'deck-do-did'))
    await waitFor(() => expect(inside(inside(sheet, 'deck-sheet-talk'), 'deck-row-error').textContent).toBe('The row cannot be closed'))
    expect(inside(inside(sheet, 'deck-sheet-actions'), 'deck-do-did').disabled).toBe(false)
  })
})

describe.each(Object.entries(PLACES))('the question on a milestone, on %s', (_name, place) => {
  beforeEach(() => { held = [...ABOVE, MILESTONE, DO] })

  it.each(MILESTONE.candidates)('says what it asks about above a button for each candidate, has no line to the tab, and answers with "%s"', async (candidate) => {
    const where = await place.open(MILESTONE)
    const ids = place.ids(MILESTONE)
    const proof = inside(where, 'deck-milestone-proof')
    expect(proof.textContent).toMatch(/Is there work that is not raised yet/)
    expect(proof.textContent).toContain('It is out')
    expect(proof.textContent).toContain('It went out on Friday')
    expect([...where.querySelectorAll('[data-testid="deck-milestone-answer"]')].map((button) => button.textContent)).toEqual(MILESTONE.candidates)
    expect([!!inside(where, ids.go), !!inside(where, 'deck-decide'), !!inside(where, `${ids.send}-input`), !!inside(where, 'deck-sheet-talk-note')]).toEqual([true, false, false, false])

    await press([...where.querySelectorAll('[data-testid="deck-milestone-answer"]')].find((button) => button.textContent === candidate))
    expect(api.postAnswer).toHaveBeenCalledWith({ book: 'personal', id: MILESTONE.id, text: candidate })
  })
})

describe('a row that asks nothing', () => {
  it.each([
    ['a backend that says nothing of what it asks', unsaid(QUESTION)],
    ['an answered row', { ...QUESTION, state: 'doing', turn_kind: null }],
    ['a done row', { ...DO, state: 'done', turn_kind: null }],
  ])('has "Talk ›" and the line to the tab alone on the sheet: %s', async (_case, item) => {
    held = [...ABOVE, item]
    render(<DeckSheet />)
    await readRows()
    await act(async () => openRowSheet('personal', item.id))
    const foot = screen.getByTestId('deck-sheet-talk')
    expect(['deck-sheet-talk-go', 'deck-decide', 'deck-do-did', 'deck-sheet-talk-input', 'deck-row-recommend'].map((id) => !!inside(foot, id))).toEqual([true, false, false, true, false])
  })
})
