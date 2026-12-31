// @vitest-environment jsdom
//
// The open sheet of a row as it is read: the ✎ in its head (the form comes only after it), a done row saying when it was done, the way to the row as links, the rows under it, and at its foot "Talk ›" and the field
// whose words go to the tab that holds the row. The list's done row keeps its colours and has only its title in grey.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, waitFor, within } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchRecord: vi.fn(), postOpenRowConversation: vi.fn(), postRowMessage: vi.fn(), fetchQuestionsOf: vi.fn(), patchItem: vi.fn(), postState: vi.fn() }))
vi.mock('../../../src/transport/select.ts', () => ({ overviewSse: { subscribe: () => () => {} } }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/sheetSend.js', () => ({ postRowMessage: api.postRowMessage }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchQuestionsOf: api.fetchQuestionsOf, fetchTimeline: vi.fn() }))

import DeckSheet from '../../../src/features/deck/DeckSheet.jsx'
import RowsView from '../../../src/features/deck/table/RowsView.jsx'
import { useCurrentView } from '../../../src/features/deck/table/useCurrentView.js'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import { DeckApiError } from '../../../src/features/deck/deckApi.js'
import { chooseDisplay } from '../../../src/features/deck/displayState.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { closePage, getSnapshot as getPage } from '../../../src/features/deck/pages/pageState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { closeSheet, getSnapshot as getSheet, openRowSheet } from '../../../src/features/deck/sheetState.js'
import { getSnapshot as getPrefills } from '../../../src/state/inputPrefill.js'
import { getSnapshot as getSessions, setSessions } from '../../../src/state/sessions.js'
import { OUTLOOK_RESPONSE, TIER_DECK, TODAY, row } from './sampleBoard.js'

const ROWS = [
  row(1, 'goal', null, 1, 'Ship Deck'),
  row(2, 'project', 1, 1, 'Deck core', { owner: TIER_DECK }),
  row(3, 'task', 2, 1, 'Doors for the tabs', { state: 'doing', assignee: TIER_DECK }),
  row(4, 'task', 3, 1, 'Agree to the permission', { assignee: 'operator', due: '2026-12-13', needs_human: true }),
  row(5, 'task', 2, 2, 'Finished task', { state: 'done', done_at: '2026-12-28T12:01:00+09:00', done_evidence: 'It runs.\n\nclient #7 (abc1234) and `task check` and scripts/x.py', assignee: TIER_DECK }),
]
const read = () => act(async () => applyBoardRead({ items: { today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] }, outlook: OUTLOOK_RESPONSE }))
const open = async (id) => {
  render(<DeckSheet />)
  await read()
  act(() => openRowSheet('personal', id))
}

beforeEach(() => {
  api.fetchRecord.mockResolvedValue({ ok: true, events: [], work_log: [{ at: '2026-12-28T10:00:00+09:00', what: 'Opened client #8', decided: null, next: null, body: null }], notes: [] })
  api.fetchQuestionsOf.mockResolvedValue([])
  api.fetchItems.mockResolvedValue({ ok: true, today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] })
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
})
afterEach(() => {
  cleanup()
  act(() => { closeSheet(); closePage(); resetBoard(); resetDeck(); resetSeats(); setSessions([]) })
  vi.resetAllMocks()
})

describe('the head of an open sheet', () => {
  it('reads the row first, and writes it only after the ✎, which says "Editing" while the form is open', async () => {
    await open(3)
    expect(screen.queryByTestId('deck-sheet-edit')).toBeNull()
    fireEvent.click(screen.getByTestId('deck-sheet-edit-open'))
    expect(screen.getByTestId('deck-sheet-edit')).toBeTruthy()
    expect(screen.getByTestId('deck-sheet-editing').textContent).toBe('Editing')
    expect(screen.queryByTestId('deck-sheet-edit-open')).toBeNull()
    expect(screen.queryByTestId('deck-sheet-talk')).toBeNull()
  })

  it('says when a done row was done, in Japan\'s time', async () => {
    await open(5)
    expect(screen.getByTestId('deck-sheet-state').textContent).toBe('✓ Done 12-28 12:01')
  })

  it('does not say a health nobody derived, and says the situation Deck derives when the row has one', async () => {
    await open(3)
    expect(screen.getByTestId('deck-sheet-fields').querySelector('[data-field="health"]')).toBeNull()
    cleanup()
    ROWS[1].situation = { level: 'at_risk', why: ['a waiting row is past its day'] }
    await open(2)
    expect(screen.getByTestId('deck-sheet-fields').querySelector('[data-field="situation"]').textContent).toContain('At risk')
    delete ROWS[1].situation
  })
})

describe('the way to a row and the rows under it', () => {
  it('goes to the page of the goal and the project from the way, shutting the sheet, and opens a row of the way in the same sheet', async () => {
    await open(4)
    const links = screen.getAllByTestId('deck-sheet-path-link')
    expect(links.map((node) => node.textContent)).toEqual(['Ship Deck', 'Deck core', 'Doors for the tabs'])
    fireEvent.click(links[1])
    expect(getPage().page).toEqual({ kind: 'project', book: 'personal', id: 2 })
    expect(getSheet().target).toBeNull()
    await open(4)
    fireEvent.click(screen.getAllByTestId('deck-sheet-path-link')[2])
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 3 })
  })

  it('lists the rows under a task with who holds each, and opens one in its own sheet', async () => {
    await open(3)
    const below = screen.getByTestId('deck-sheet-below-row')
    expect(below.textContent).toBe('Agree to the permission')
    expect(within(screen.getByTestId('deck-sheet-below')).getByRole('list').textContent).toContain('You')
    fireEvent.click(below)
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 4 })
  })
})

describe('the foot of an open sheet', () => {
  it('goes to the conversation of the tab that holds the row with the sentence that names the row in its field', async () => {
    setSessions([{ id: 'tab-deck', name: 'deck' }])
    api.postOpenRowConversation.mockResolvedValue({ ok: true, tab: 'tab-deck', title: 'd', was: 'running', opened: false, taken_over: false })
    await open(3)
    await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-talk-go')))
    expect(api.postOpenRowConversation).toHaveBeenCalledWith({ book: 'personal', id: 3 })
    await waitFor(() => expect(getSessions().activeId).toBe('tab-deck'))
    expect(getPrefills()['tab-deck']).toBe("About the row 'Doors for the tabs': ")
  })

  it('sends the words written to the tab that holds the row, empties the field and says it went; nothing is sent while it is blank', async () => {
    api.postRowMessage.mockResolvedValue({ ok: true, tab: 'tab-deck', kept: false })
    await open(3)
    expect(screen.getByTestId('deck-sheet-talk-send').disabled).toBe(true)
    fireEvent.change(screen.getByTestId('deck-sheet-talk-input'), { target: { value: 'look at this first' } })
    await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-talk-send')))
    expect(api.postRowMessage).toHaveBeenCalledWith({ book: 'personal', id: 3, text: 'look at this first' })
    expect(screen.getByTestId('deck-sheet-talk-input').value).toBe('')
    expect(screen.getByTestId('deck-sheet-talk-sent').textContent).toBe('Sent')
  })

  it('says it was kept when the tab cannot run yet, and keeps the words with the reason when the door refuses', async () => {
    api.postRowMessage.mockResolvedValueOnce({ ok: true, tab: 'tab-deck', kept: true })
    await open(3)
    fireEvent.change(screen.getByTestId('deck-sheet-talk-input'), { target: { value: 'one' } })
    await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-talk-send')))
    expect(screen.getByTestId('deck-sheet-talk-sent').textContent).toContain('Kept')
    api.postRowMessage.mockRejectedValueOnce(new DeckApiError('deck_no_conversation', 'nobody', 409))
    fireEvent.change(screen.getByTestId('deck-sheet-talk-input'), { target: { value: 'two' } })
    await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-talk-send')))
    expect(screen.getByTestId('deck-sheet-talk-failed').textContent).toBe('No tab on this machine can hold this row')
    expect(screen.getByTestId('deck-sheet-talk-input').value).toBe('two')
  })
})

function Rows() {
  return <RowsView view={useCurrentView()} />
}

describe('a done row of the table', () => {
  it('keeps the tag of its level, is marked done so that only its title is grey, and says the day it was done', async () => {
    act(() => chooseDisplay({ closedMode: 'flow' }))
    render(<Rows />)
    await act(async () => applyBoardRead({ items: { today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] }, outlook: OUTLOOK_RESPONSE }))
    const finished = screen.getAllByTestId('deck-table-row').find((node) => node.dataset.rowId === '5')
    expect(finished.className).toContain('deck-table-closed')
    expect(within(finished).getByTestId('deck-list-level').textContent).toBe('Task')
    // drawn as a card (no width to measure here): the state at the right says done and the day it was done stands under it
    expect(within(finished).getByTestId('deck-table-state').textContent).toContain('Done')
    expect(within(finished).getByTestId('deck-table-due').textContent).toContain('12/28')
    const running = screen.getAllByTestId('deck-table-row').find((node) => node.dataset.rowId === '3')
    expect(running.className).not.toContain('deck-table-closed')
  })
})

describe('the fields of the open sheet', () => {
  it('are those the row holds only, the done condition and the proof of a done row before who holds it and when, and the why after', async () => {
    await open(5)
    const keys = [...screen.getByTestId('deck-sheet-fields').querySelectorAll('[data-field]')].map((node) => node.dataset.field)
    expect(keys).toEqual(expect.arrayContaining(['done_evidence', 'assignee']))
    expect(keys.indexOf('done_evidence')).toBeLessThan(keys.indexOf('assignee'))
    expect(keys).not.toContain('deliverable')
    expect(screen.getByTestId('deck-sheet-fields').querySelector('[data-empty]')).toBeNull()
  })
})

describe('the form of the open sheet', () => {
  it('puts the fields a reader changes most first, two to a line where they go together, and folds the others', async () => {
    await open(3)
    fireEvent.click(screen.getByTestId('deck-sheet-edit-open'))
    const pairs = screen.getAllByTestId('deck-sheet-edit-pair').map((node) => [...node.querySelectorAll('[data-field]')].map((field) => field.dataset.field))
    expect(pairs).toEqual([['assignee', 'state'], ['due', 'due_kind'], ['waiting_on', 'next_check'], ['estimate_head_pct', 'estimate_children_pct']])
    const others = screen.getByTestId('deck-sheet-edit-others')
    expect(others.open).toBe(false)
    expect([...others.querySelectorAll('[data-field]')].map((field) => field.dataset.field)).toEqual(expect.arrayContaining(['deadline', 'description', 'purpose']))
    expect(screen.getByTestId('deck-sheet-edit-note').textContent).toContain('proof of done')
  })

  it('does not offer what a tab or the clock writes, and still asks for the proof when the state is set to done', async () => {
    await open(3)
    fireEvent.click(screen.getByTestId('deck-sheet-edit-open'))
    for (const key of ['done_evidence', 'actual_hours', 'actual_head_pct', 'actual_children_pct']) expect(screen.getByTestId('deck-sheet-edit').querySelector(`[data-field="${key}"]`)).toBeNull()
    expect(screen.queryByTestId('deck-sheet-edit-evidence')).toBeNull()
    fireEvent.change(screen.getByTestId('deck-sheet-edit-state'), { target: { value: 'done' } })
    expect(screen.getByTestId('deck-sheet-edit-evidence')).toBeTruthy()
  })

  it('writes the due day, how sure it is and the next day to look through the door of changes', async () => {
    api.patchItem.mockResolvedValue({ ok: true })
    await open(3)
    fireEvent.click(screen.getByTestId('deck-sheet-edit-open'))
    fireEvent.change(screen.getByTestId('deck-sheet-edit-due'), { target: { value: '2026-12-30' } })
    fireEvent.change(screen.getByTestId('deck-sheet-edit-due_kind'), { target: { value: 'estimate' } })
    fireEvent.change(screen.getByTestId('deck-sheet-edit-next_check'), { target: { value: '2026-12-25' } })
    await act(async () => fireEvent.click(screen.getByTestId('deck-sheet-edit-save')))
    expect(api.patchItem).toHaveBeenCalledWith({ book: 'personal', id: 3, changes: { due: '2026-12-30', due_kind: 'estimate', next_check: '2026-12-25' } })
  })
})

describe('what a task waits for', () => {
  it('writes none for a task that does not wait, whatever stands under it', async () => {
    await open(3)
    expect(screen.getByTestId('deck-sheet-fields').querySelector('[data-field="wait"]')).toBeNull()
  })
})

describe('the questions and the deliverables of the open sheet', () => {
  it('says the questions asked on the row and under it with their answers, read for the rows that show a question', async () => {
    api.fetchQuestionsOf.mockResolvedValue([{ id: 1, item_id: 4, title: 'Write it to Google?', answer: 'Yes, measure first', answered_at: '2026-12-20T22:29:00+09:00', asked_at: '2026-12-20T20:00:00+09:00', needs_human: false }])
    await open(3)
    await act(async () => {})
    const question = screen.getByTestId('deck-sheet-question')
    expect(question.textContent).toContain('Answered 12-20 22:29')
    expect(question.textContent).toContain('Yes, measure first')
    expect(api.fetchQuestionsOf.mock.calls[0][0]).toEqual([{ book: 'personal', id: 4 }])
  })

  it('shows what an answered question offered, and nothing of it for one that waits', async () => {
    const asked = { item_id: 4, candidates: ['Now', 'Later'], recommendation: 'Now', conclusion: 'It is cheap', needs_human: false }
    api.fetchQuestionsOf.mockResolvedValue([
      { ...asked, id: 2, title: 'Still open?', answer: null, answered_at: null, asked_at: '2026-12-21T10:00:00+09:00' },
      { ...asked, id: 1, title: 'Write it?', answer: 'Later', answered_at: '2026-12-20T22:29:00+09:00', asked_at: '2026-12-20T20:00:00+09:00' },
    ])
    await open(3)
    await act(async () => {})
    const shown = screen.getAllByTestId('deck-sheet-question-asked')
    expect(shown).toHaveLength(1)
    expect(shown[0].textContent).toContain('Now / Later')
    expect(shown[0].textContent).toContain('It is cheap')
  })

  it('has no section for a row that was never asked', async () => {
    await open(3)
    await act(async () => {})
    expect(screen.queryByTestId('deck-sheet-questions')).toBeNull()
  })

  it('lists what the work made once each, from the proof of done and the work done: a pull request, a commit, a command and a path', async () => {
    await open(5)
    // The last one comes from the work done, which is read after the row.
    await waitFor(() => expect(screen.getAllByTestId('deck-sheet-artifact').at(-1).textContent).toBe('Window #8'))
    const found = screen.getAllByTestId('deck-sheet-artifact').map((node) => [node.dataset.kind, node.textContent])
    expect(found.map(([kind]) => kind)).toEqual(['pr', 'commit', 'command', 'path', 'pr'])
    expect(found[0][1]).toBe('Window #7')
    expect(found.at(-1)[1]).toBe('Window #8')
  })

  it('has no section for a row that made nothing', async () => {
    await open(3)
    expect(screen.queryByTestId('deck-sheet-artifacts')).toBeNull()
  })
})

describe('the fields under the story', () => {
  const ASKED = row(6, 'task', 2, 3, 'Choose a key', {
    state: 'waiting', assignee: TIER_DECK, turn_kind: 'question', waiting_on: 'operator', wait_condition: 'Which key?', recommendation: 'A new one',
    why: { purpose: 'So the notices arrive', origin: 'https://example.test/thread' }, hold_reason: 'The old key expired',
    now_line: { kind: 'hold_reason', text: 'The old key expired' }, next_step: 'Make the key', done_condition: 'A notice arrives',
  })
  const THEIRS = row(7, 'task', 2, 4, 'Press the button', {
    assignee: 'operator', turn_kind: 'do', done_condition: 'The key works', asked_words: 'make the key', next_step: 'Press it', now_line: { kind: 'next_step', text: 'Press it' },
  })
  const closed = (id, evidence) => row(id, 'task', 2, id, `Closed ${id}`, { state: 'done', done_evidence: evidence, now_line: { kind: 'done_evidence', text: 'It runs.' } })
  const rows = [...ROWS.slice(0, 2), ASKED, THEIRS, closed(8, 'It runs.'), closed(9, 'It runs.\n\nSeen on the phone.')]
  const fields = () => [...screen.getByTestId('deck-sheet-fields').querySelectorAll('[data-field]')].map((node) => node.dataset.field)
  const openOf = async (id) => {
    render(<DeckSheet />)
    await act(async () => applyBoardRead({ items: { today: TODAY, books: [{ name: 'personal', items: rows, links: [], health_advice: {} }] }, outlook: OUTLOOK_RESPONSE }))
    act(() => openRowSheet('personal', id))
  }

  it('leaves out what the story of a question has said, and who is waited for and what it has not said stay', async () => {
    await openOf(6)
    for (const name of ['purpose', 'origin', 'hold_reason', 'recommendation']) expect(fields()).not.toContain(name)
    for (const name of ['wait', 'next_step', 'done_condition']) expect(fields()).toContain(name)
    const wait = screen.getByTestId('deck-sheet-fields').querySelector('[data-field="wait"] dd')
    expect(wait.querySelectorAll('p')).toHaveLength(1)
    expect(wait.textContent).not.toContain('Which key?')
  })

  it('leaves out the done condition, the asked words and the next step of a thing the operator does', async () => {
    await openOf(7)
    for (const name of ['done_condition', 'asked_words', 'next_step']) expect(fields()).not.toContain(name)
    expect(fields()).toContain('assignee')
  })

  it('leaves out the proof of a done row only when the story shows the whole of it', async () => {
    await openOf(8)
    expect(fields()).not.toContain('done_evidence')
    cleanup()
    act(() => closeSheet())
    await openOf(9)
    expect(fields()).toContain('done_evidence')
  })
})
