// @vitest-environment jsdom
//
// The table drawn as cards (a narrow screen): the cards are headed by theme when the face chose no heading, without changing what the face holds; the hand's order keeps its handle and draws no heading; the state and
// the day stand in a column at the right, a late row saying by how many days; the line under a title says its facts in one order with the counts alone, names every theme of a row in two as words, says the places of a column as
// words too, counts nothing a second time, and does not say again the row a heading over it has said.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, screen, act, within } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn() }))
vi.mock('../../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
const wide = vi.hoisted(() => ({ value: false }))
vi.mock('../../../../src/_common/useIsWide.js', () => ({ useIsWide: () => wide.value }))

import { resetBoard } from '../../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../../src/features/deck/deckState.js'
import { chooseDisplay, getSnapshot as getDisplay, resetDisplay } from '../../../../src/features/deck/displayState.js'
import { resetSeats } from '../../../../src/features/deck/seatState.js'
import { resetSort } from '../../../../src/features/deck/sortState.js'
import { resetSplit } from '../../../../src/features/deck/splitState.js'
import RowsView from '../../../../src/features/deck/table/RowsView.jsx'
import { useCurrentView } from '../../../../src/features/deck/table/useCurrentView.js'
import { OUTLOOK_RESPONSE, row } from '../sampleBoard.js'
import { BETA, DECK_TABLE, DOORS, KINDS_RESPONSE, WRITE_TABLE } from './kindsBoard.js'

// The sample book with one task marked late (its day is two days before the sample's today), a task and a PJ waiting, and a task that stands straight under a milestone.
const CHANGED = { [DOORS]: { marks: ['due_passed'] }, [WRITE_TABLE]: { state: 'waiting', waiting_on: 'a key' }, [DECK_TABLE]: { state: 'waiting', waiting_on: 'a reply' } }
const FILING = row(91, 'task', BETA, 9, 'A filing for Beta', { theme_ids: [], milestone_ids: [] })
const BOOK = { ...KINDS_RESPONSE.books[0], items: [...KINDS_RESPONSE.books[0].items.map((item) => ({ ...item, ...CHANGED[item.id] })), FILING] }

function Page({ scope }) {
  return <RowsView scope={scope} view={useCurrentView()} />
}

function makeLocalStorage() {
  let held = {}
  return { getItem: (key) => (key in held ? held[key] : null), setItem: (key, value) => { held[key] = String(value) }, removeItem: (key) => { delete held[key] } }
}

beforeEach(() => {
  vi.stubGlobal('localStorage', makeLocalStorage())
  api.fetchItems.mockResolvedValue({ ...KINDS_RESPONSE, books: [BOOK] })
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  wide.value = false
})

afterEach(() => {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetSeats(); resetSort(); resetDisplay(); resetSplit() })
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

const mount = async (choices = {}) => {
  act(() => chooseDisplay({ tableSort: [{ column: 'name', direction: 'asc' }], closedMode: 'flow', ...choices }))
  render(<Page scope={{ book: null, rootId: null }} />)
  await screen.findByTestId('deck-table')
}
const rowsOf = (title) => screen.getAllByTestId('deck-table-row').filter((node) => node.querySelector('[data-testid="deck-table-open"]').textContent === title)
const headings = () => screen.queryAllByTestId('deck-table-group').map((node) => node.querySelector('[data-testid="deck-table-group-title"]').textContent.replace(/^(Theme|Milestone|PJ)/, ''))
const sideOf = (title) => rowsOf(title)[0].querySelector('.deck-card-side')
const lineOf = (title) => rowsOf(title)[0].querySelector('[data-column="card-sub"]')
// what the line under a title says, in its order (a cell with no value says nothing)
const factsOf = (title) => [...lineOf(title).children].filter((node) => node.textContent !== '').map((node) => node.dataset.column ?? node.className)

describe('the headings of cards', () => {
  it('are the themes when the face chose none, and leave what the face holds as it was', async () => {
    await mount()
    expect(headings()).toEqual(['Enrich life', 'Platform', 'Upkeep'])
    expect(getDisplay().tableGroup).toEqual([])
    // the rows under no theme come after the themes, set apart from them
    cleanup()
    await mount({ rowKind: 'project' })
    expect(document.querySelector('.deck-card-apart [data-testid="deck-table-row"]').textContent).toContain('Lonely')
  })

  it('are not drawn in columns, where the table is the one the face chose', async () => {
    wide.value = true
    await mount()
    expect(headings()).toEqual([])
  })

  it('are not drawn while the order is the hand\'s, which keeps the handle the rows are moved by', async () => {
    await mount({ tableSort: [{ column: 'hand', direction: 'asc' }] })
    expect(headings()).toEqual([])
    expect(screen.getAllByTestId('deck-table-handle').length).toBeGreaterThan(0)
  })

  it('give way to the heading the face chose, and a card says its parent only when no heading over it has', async () => {
    await mount({ tableGroup: ['project'] })
    expect(headings()).toContain('Deck table')
    expect(rowsOf('Plain task')[0].querySelector('[data-testid="deck-card-parent"]')).toBeNull()
    cleanup()
    await mount({ tableGroup: [] })
    expect(within(rowsOf('Plain task')[0]).getByTestId('deck-card-parent').textContent).toBe('Deck table')
  })
})

describe('how a card says where its row stands', () => {
  it('puts the state and the day at the right: a late row by its days, a waiting one as waiting with what it waits for under the title', async () => {
    await mount()
    expect(sideOf('Doors for the presets').querySelector('[data-column="state"]').textContent).toBe('2 d late')
    expect(sideOf('Doors for the presets').querySelector('[data-column="due"]').textContent).toContain('10')
    // the word has said that the day is past, so the mark of it is not drawn again
    expect(rowsOf('Doors for the presets')[0].querySelector('[data-mark="due_passed"]')).toBeNull()
    expect(sideOf('Write the table').querySelector('[data-column="state"]').textContent).toBe('Waiting')
    expect(rowsOf('Write the table')[0].querySelector('[data-testid="deck-card-waiting"]').textContent).toContain('a key')
    expect(sideOf('Sign the app').querySelector('[data-column="state"]').textContent).toBe('✓ Done')
  })

  it('leaves out what the face took away', async () => {
    await mount({ columns: ['theme', 'due'] })
    expect(sideOf('Doors for the presets').querySelector('[data-column="state"]')).toBeNull()
    expect(sideOf('Doors for the presets').querySelector('[data-column="due"]')).not.toBeNull()
  })
})

describe('the line under the title of a card', () => {
  it('says the mark of several places, the kind, how far, who holds it and whom it waits for in that order, whatever order the columns are in, then the other columns', async () => {
    await mount({ rowKind: 'project', columns: ['estimate', 'assignee', 'progress', 'state', 'due'] })
    expect(factsOf('Deck table')).toEqual(['deck-places-mark', 'deck-card-kind', 'progress', 'assignee', 'deck-card-waiting', 'estimate'])
  })

  it('says how far a row has come by the counts alone for a PJ, and names what each count of a milestone counts', async () => {
    await mount({ rowKind: 'project' })
    expect(lineOf('Deck table').querySelector('[data-column="progress"]').textContent).toBe('0/3')
    cleanup()
    await mount({ rowKind: 'milestone' })
    expect(within(lineOf('Beta')).getByTestId('deck-table-progress').textContent).toBe('PJs 0/1')
    expect(within(lineOf('Beta')).getByTestId('deck-table-progress-tasks').textContent).toBe('Tasks 0/1')
  })

  it('names both themes of a row in two as words at its head, each pressed, and draws no boxes of them', async () => {
    await mount({ rowKind: 'project', tableSort: [{ column: 'hand', direction: 'asc' }] })
    expect(lineOf('Deck table').firstElementChild.textContent).toBe('Platform, Upkeep')
    expect(within(lineOf('Deck table')).getAllByTestId('deck-card-parent').map((node) => node.tagName)).toEqual(['BUTTON', 'BUTTON'])
    expect(lineOf('Deck table').querySelector('[data-column="theme"]')).toBeNull()
  })
})

describe('what a card does not say twice, and how it says places', () => {
  const cellOf = (title, column) => lineOf(title).querySelector(`[data-column="${column}"]`)

  it('leaves the column of a count out where the progress has counted it, and shows it when the progress is taken away', async () => {
    await mount({ rowKind: 'project', columns: ['task', 'progress'] })
    expect(cellOf('Deck table', 'task')).toBeNull()
    cleanup()
    await mount({ rowKind: 'project', columns: ['task'] })
    expect(cellOf('Deck table', 'task').textContent).toContain('3')
    cleanup()
    await mount({ rowKind: 'milestone', columns: ['project', 'task', 'progress'] })
    expect([cellOf('Beta', 'project'), cellOf('Beta', 'task')]).toEqual([null, null])
    cleanup()
    await mount({ rowKind: 'milestone', columns: ['project', 'task'] })
    expect([cellOf('Beta', 'project'), cellOf('Beta', 'task')].map((cell) => cell !== null)).toEqual([true, true])
  })

  it('says the places of a column of a kind above the row as words, each pressed, with no boxes', async () => {
    await mount({ tableSort: [{ column: 'hand', direction: 'asc' }] })
    // the task is a part of its PJ, so the themes of that PJ are a column and not the parent
    expect(cellOf('Plain task', 'theme').textContent).toBe('Platform, Upkeep')
    expect(within(cellOf('Plain task', 'theme')).getAllByTestId('deck-table-chip').map((node) => node.tagName)).toEqual(['BUTTON', 'BUTTON'])
    expect(rowsOf('Plain task')[0].querySelector('.deck-box')).toBeNull()
  })
})
