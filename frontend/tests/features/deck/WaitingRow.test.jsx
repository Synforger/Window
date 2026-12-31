// @vitest-environment jsdom
//
// A row that names the operator and asks no open question stands in the table of the questions as waiting: what it waits for, no recommendation, no button to decide,
// and it is not counted among the questions. What an answered question offered is read in the history of the row's sheet.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, screen, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchYourTurn: vi.fn(), fetchChanges: vi.fn(), fetchItems: vi.fn(), fetchQuestionsOf: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchQuestionsOf: api.fetchQuestionsOf, fetchTimeline: vi.fn() }))
vi.mock('../../../src/_common/useIsWide.js', () => ({ useIsWide: () => false }))

import SheetQuestions from '../../../src/features/deck/SheetQuestions.jsx'
import YourTurn from '../../../src/features/deck/YourTurn.jsx'
import { applyDeckFrame, resetDeck } from '../../../src/features/deck/deckState.js'
import { resetBoard } from '../../../src/features/deck/boardState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { chooseDisplay, resetDisplay } from '../../../src/features/deck/displayState.js'
import { rowOf } from '../../../src/features/deck/yourTurnRow.js'
import { SAMPLE_RESPONSE, TASK_QUESTION } from './sampleYourTurn.js'

const WAITING_ROW = {
  ...TASK_QUESTION,
  kind: 'wait',
  item: { ...TASK_QUESTION.item, wait_condition: 'the key to be made', recommendation: null, conclusion: null, candidates: [], question_due: null, answer: 'Yes' },
}

beforeEach(() => {
  api.fetchYourTurn.mockResolvedValue({ ...SAMPLE_RESPONSE, open: [WAITING_ROW], answered: [], count: 0 })
  api.fetchChanges.mockResolvedValue({ ok: true, changes: [] })
  api.fetchItems.mockResolvedValue({ ok: true, today: '2026-12-13', books: [], machines: [], peer_machines: [], peer_unreachable: [], peer_down: {} })
  act(() => applyDeckFrame({ revisions: { personal: 1 }, your_turn: 0 }))
  act(() => chooseDisplay({ turnGroup: [] }))
})

afterEach(() => {
  cleanup()
  act(() => { resetDeck(); resetBoard(); resetSeats(); resetDisplay() })
  vi.resetAllMocks()
})

describe('a row that waits with nothing asked', () => {
  it('says what it waits for and asks nothing', () => {
    expect(rowOf(WAITING_ROW)).toMatchObject({ kind: 'wait', question: '', waiting: 'the key to be made', recommendation: '' })
  })

  it('has no button to decide by, and is not counted among the questions', async () => {
    render(<YourTurn />)
    await act(async () => {})
    expect(screen.getByTestId('deck-row-waiting').textContent).toContain('the key to be made')
    expect(screen.queryByTestId('deck-decide')).toBeNull()
    expect(screen.queryByTestId('deck-row-question')).toBeNull()
  })
})

describe('the history of the questions', () => {
  it('shows what an answered question offered, and nothing of it for one that waits', async () => {
    const asked = { item_id: 4, candidates: ['Now', 'Later'], recommendation: 'Now', conclusion: 'It is cheap', needs_human: false }
    api.fetchQuestionsOf.mockResolvedValue([
      { ...asked, id: 2, title: 'Still open?', answer: null, answered_at: null, asked_at: '2026-12-21T10:00:00+09:00' },
      { ...asked, id: 1, title: 'Write it?', answer: 'Later', answered_at: '2026-12-20T22:29:00+09:00', asked_at: '2026-12-20T20:00:00+09:00' },
    ])
    const item = { id: 4, book: 'personal', level: 'task', parent_id: null, answer: 'Later' }
    render(<SheetQuestions item={item} book={{ items: [item] }} t={(key) => key} />)
    await act(async () => {})
    const shown = screen.getAllByTestId('deck-sheet-question-asked')
    expect(shown).toHaveLength(1)
    expect(shown[0].textContent).toContain('Now / Later')
    expect(shown[0].textContent).toContain('It is cheap')
  })
})
