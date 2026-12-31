// @vitest-environment jsdom
//
// The names on the screen: the table, the sheet of a row, the page of a project and the kanban say "You" and a tier's name, and none of them writes
// the word the books keep for the operator or a tier's id.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, screen, act, within } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchRecord: vi.fn(), fetchViewPresets: vi.fn(), fetchTimeline: vi.fn(), fetchQuestionsOf: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchTimeline: api.fetchTimeline, fetchQuestionsOf: api.fetchQuestionsOf }))
vi.mock('../../../src/_common/useIsWide.js', () => ({ useIsWide: () => true }))

import DeckSheet from '../../../src/features/deck/DeckSheet.jsx'
import KanbanView from '../../../src/features/deck/KanbanView.jsx'
import PageHost from '../../../src/features/deck/pages/PageHost.jsx'
import RowsView from '../../../src/features/deck/table/RowsView.jsx'
import { useCurrentView } from '../../../src/features/deck/table/useCurrentView.js'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { chooseDisplay, resetDisplay } from '../../../src/features/deck/displayState.js'
import { closePage, openPage } from '../../../src/features/deck/pages/pageState.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { closeSheet, openRowSheet } from '../../../src/features/deck/sheetState.js'
import { OUTLOOK_RESPONSE, TIER_CLIENT, TIER_DECK, TODAY, row } from './sampleBoard.js'

const ROWS = [
  row(1, 'goal', null, 1, 'Ship Deck'),
  row(2, 'project', 1, 1, 'Deck core', { owner: TIER_DECK }),
  row(3, 'task', 2, 1, 'Waits for my answer', { state: 'waiting', assignee: TIER_DECK, waiting_on: ' Operator' }),
  row(4, 'task', 2, 2, 'Waits for the other tier', { state: 'waiting', assignee: 'operator', waiting_on: TIER_CLIENT }),
  row(5, 'task', 4, 1, 'A step under it', { assignee: TIER_CLIENT }),
  row(6, 'task', 4, 2, 'Another step', { assignee: 'operator' }),
]
const RECORD = [
  { id: 1, at: '2026-12-10T09:00:00+09:00', writer_kind: 'tab', writer_id: TIER_DECK, kind: 'assignee_changed', payload: { assignee: { from: TIER_DECK, to: 'operator' } } },
  { id: 2, at: '2026-12-11T09:00:00+09:00', writer_kind: 'tab', writer_id: TIER_DECK, kind: 'fields_changed', payload: { waiting_on: { from: 'operator', to: TIER_CLIENT } } },
  { id: 3, at: '2026-12-11T10:00:00+09:00', writer_kind: 'tab', writer_id: TIER_DECK, kind: 'fields_changed', payload: { owner: { from: null, to: TIER_DECK } } },
]
const BOARD = { today: TODAY, books: [{ name: 'personal', items: ROWS, links: [], health_advice: {} }] }
// what the books write and the screen must not: the word for the operator and the id of a tier
const AS_KEPT = /operator|agent_a:/i

function Rows() {
  return <RowsView view={useCurrentView()} />
}

/** Every word the screen writes, those of the tooltips with them. */
const words = () => [document.body.textContent, ...[...document.querySelectorAll('[title]')].map((node) => node.getAttribute('title'))].join('\n')
const show = async (screenOf) => {
  render(screenOf)
  await act(async () => applyBoardRead({ items: BOARD, outlook: OUTLOOK_RESPONSE }))
}
const lineOf = (title) => screen.getAllByTestId('deck-table-row').find((node) => node.querySelector('[data-testid="deck-table-open"]').textContent === title)

beforeEach(() => {
  api.fetchItems.mockResolvedValue(BOARD)
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchRecord.mockResolvedValue({ ok: true, events: RECORD })
  api.fetchViewPresets.mockResolvedValue({ ok: true, available: false, presets: [], defaults: {} })
  api.fetchTimeline.mockResolvedValue([])
  api.fetchQuestionsOf.mockResolvedValue([])
})

afterEach(() => {
  cleanup()
  act(() => { closeSheet(); closePage(); resetBoard(); resetDeck(); resetSeats(); resetDisplay() })
  vi.resetAllMocks()
})

describe('the names on the screen', () => {
  it('in the table: who holds a row and whom it waits for', async () => {
    act(() => chooseDisplay({ tableGroup: [], groupChosen: true }))
    await show(<Rows />)
    expect(lineOf('Waits for my answer').textContent).toContain('Waiting: You')
    expect(lineOf('Waits for the other tier').textContent).toContain('Waiting: AP / Client')
    expect(words()).not.toMatch(AS_KEPT)
  })

  it('in the sheet of a row: its fields, the rows under it and the lines of its record', async () => {
    await show(<DeckSheet />)
    await act(async () => openRowSheet('personal', 4))
    const sheet = screen.getByTestId('deck-sheet')
    const fieldOf = (name) => sheet.querySelector(`[data-field="${name}"]`).textContent
    expect(fieldOf('wait')).toContain('AP / Client')
    expect(fieldOf('assignee')).toContain('You')
    const below = within(sheet).getByTestId('deck-sheet-below').textContent
    expect(below).toContain('AP / Client')
    expect(below).toContain('You')
    expect(sheet.textContent).toContain('AP / Deck → You')
    expect(sheet.textContent).toContain('You → AP / Client')
    expect(words()).not.toMatch(AS_KEPT)
  })

  it('on the page of a project: its owner, those it waits for and the rows under it', async () => {
    await show(<PageHost />)
    await act(async () => openPage({ kind: 'project', book: 'personal', id: 2 }))
    const now = screen.getByTestId('deck-page-now-waiting').textContent
    expect(now).toContain('waits for You')
    expect(now).toContain('waits for AP / Client')
    expect(words()).toContain('AP / Deck')
    expect(words()).not.toMatch(AS_KEPT)
  })

  it('on the kanban: the tags of the cards and the lines that say what a card waits for', async () => {
    await show(<KanbanView />)
    const blockers = screen.getAllByTestId('deck-list-blocker').map((node) => node.textContent)
    expect(blockers).toContain('Waiting: You')
    expect(blockers).toContain('Waiting: AP / Client')
    expect(words()).not.toMatch(AS_KEPT)
  })
})
