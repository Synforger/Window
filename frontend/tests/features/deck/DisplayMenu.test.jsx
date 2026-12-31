// @vitest-environment jsdom
//
// The "Display ▾" button of the bars of the task seat and the calendar seat: it opens a face under the bar and shuts it again, the checklist of what is
// open at first reaches the tree and the kanban (a fold pressed on a row comes first), and what was chosen stays on the device. The seat is put on the tree here.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), postReorder: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))

import TaskSeat from '../../../src/features/deck/TaskSeat.jsx'
import { resetBoard } from '../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { getSnapshot as getDisplay } from '../../../src/features/deck/displayState.js'
import { resetFolds } from '../../../src/features/deck/foldState.js'
import { choose as chooseSeat, resetSeats } from '../../../src/features/deck/seatState.js'
import { resetSort } from '../../../src/features/deck/sortState.js'
import { LS_DECK_DISPLAY } from '../../../src/_common/constants.js'
import { setSessions } from '../../../src/state/sessions.js'
import { ITEMS_RESPONSE, OUTLOOK_RESPONSE } from './sampleBoard.js'

// An in-memory stand-in for the device's storage, which jsdom does not give here.
function makeLocalStorage() {
  let held = {}
  return { getItem: (key) => (key in held ? held[key] : null), setItem: (key, value) => { held[key] = String(value) }, removeItem: (key) => { delete held[key] } }
}

beforeEach(() => {
  vi.stubGlobal('localStorage', makeLocalStorage())
  act(() => chooseSeat({ taskView: 'table' }))
  api.fetchItems.mockResolvedValue(ITEMS_RESPONSE)
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
})

afterEach(() => {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetFolds(); resetSeats(); resetSort(); setSessions([]) })
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

const FACE = 'deck-display-face'
const press = (testId) => fireEvent.click(screen.getByTestId(testId))
const openFace = () => press('deck-task-display')
// A press on a box of the checklist turns it over.
const turn = (kind) => fireEvent.click(screen.getByTestId(`deck-open-${kind}`))
const laneTitles = () => screen.queryAllByTestId('deck-kanban-lane-title').map((node) => node.textContent)

async function show(view = 'table') {
  render(<TaskSeat />)
  await screen.findByTestId('deck-table-section')
  if (view !== 'table') {
    press(`deck-task-view-${view}`)
    await screen.findByTestId({ kanban: 'deck-kanban', gantt: 'deck-gantt' }[view])
  }
}

describe('the button', () => {
  it('opens the face in a window over the rows, and the same button, a press outside the face or the Escape key shuts it', async () => {
    await show()
    expect(screen.queryByTestId(FACE)).toBeNull()
    const button = screen.getByTestId('deck-task-display')
    expect(button.getAttribute('aria-expanded')).toBe('false')
    openFace()
    expect(button.getAttribute('aria-expanded')).toBe('true')
    const bar = screen.getByTestId('deck-task-bar')
    expect(bar.contains(screen.getByTestId(FACE))).toBe(false)
    expect(screen.getByTestId('deck-display-window').contains(screen.getByTestId(FACE))).toBe(true)
    openFace()
    expect(screen.queryByTestId(FACE)).toBeNull()
    openFace()
    fireEvent.mouseDown(screen.getByTestId('deck-table-pane'))
    expect(screen.queryByTestId(FACE)).toBeNull()
    openFace()
    const heardByWindow = vi.fn()
    window.addEventListener('keydown', heardByWindow)
    fireEvent.keyDown(screen.getByTestId(FACE), { key: 'Escape' })
    window.removeEventListener('keydown', heardByWindow)
    expect(screen.queryByTestId(FACE)).toBeNull()
    // the Deck screen listens on window to close itself: the key that shuts the face does not reach it
    expect(heardByWindow).not.toHaveBeenCalled()
  })

  it('keeps the face open for a press inside it', async () => {
    await show()
    openFace()
    fireEvent.mouseDown(screen.getByTestId('deck-open-project'))
    fireEvent.mouseDown(screen.getByTestId(FACE))
    expect(screen.getByTestId(FACE)).toBeTruthy()
  })

  it('has the checks of what to show and the checklist of what is open at first, with the first values the views had, and the stack of the order for the table', async () => {
    await show()
    openFace()
    expect(['deck-task-provisional', 'deck-view-cancelled'].map((id) => screen.getByTestId(id).checked)).toEqual([false, false])
    expect(['hide', 'bottom', 'flow'].map((mode) => screen.getByTestId(`deck-view-closed-${mode}`).checked)).toEqual([true, false, false])
    expect(['goal', 'project'].map((kind) => screen.getByTestId(`deck-open-${kind}`).checked)).toEqual([true, true])
    expect(screen.queryByTestId('deck-open-standing')).toBeNull()
    expect(screen.queryByTestId('deck-task-order')).toBeNull()
    expect(screen.getByTestId('deck-view-sort')).toBeTruthy()
  })
})

describe('the checklist of what is open at first', () => {
  it('shuts the band of a goal in the kanban when the goals are not ticked, and the lanes of its projects with it', async () => {
    await show('kanban')
    openFace()
    expect(laneTitles()).toContain('Deck core')
    expect(screen.queryAllByTestId('deck-kanban-title').map((node) => node.textContent)).toContain('Tables and rules')
    turn('goal')
    expect(laneTitles()).not.toContain('Deck core')
    turn('goal')
    turn('project')
    expect(laneTitles()).toContain('Deck core')
    expect(screen.queryAllByTestId('deck-kanban-title').map((node) => node.textContent)).not.toContain('Tables and rules')
  })
})

describe('what is chosen', () => {
  it('is kept on the device, and a screen loaded again starts from it', async () => {
    await show()
    openFace()
    turn('project')
    press('deck-view-closed-flow')
    expect(JSON.parse(localStorage.getItem(LS_DECK_DISPLAY))).toEqual({
      rowKind: 'task', closedMode: 'flow', showCancelled: false, showProvisional: false, labelSplit: true, showLoose: true, insideOrder: 'headings', placeOrder: { theme: 'name', milestone: 'day' }, labelOrder: 'name', doneOrder: 'newest', machineOrder: 'first', columns: null, tableSort: [{ column: 'depends', direction: 'asc' }], tableGroup: [], groupChosen: false, turnGroup: ['due'], turnSort: [{ column: 'due', direction: 'asc' }], turnColumns: null,
      openLevels: { goal: true, project: false }, tableLayout: 'auto',
    })
    vi.resetModules()
    const again = await import('../../../src/features/deck/displayState.js')
    expect(again.getSnapshot()).toEqual(getDisplay())
    expect(again.getSnapshot().openLevels.project).toBe(false)
  })

  it('starts from the first values when what the device holds is broken or of another shape', async () => {
    localStorage.setItem(LS_DECK_DISPLAY, JSON.stringify({ showClosed: 'yes', order: 'due', openLevels: { goal: false, project: 3 } }))
    vi.resetModules()
    const first = { rowKind: 'task', closedMode: 'hide', showCancelled: false, showProvisional: false, labelSplit: true, showLoose: true, insideOrder: 'headings', placeOrder: { theme: 'name', milestone: 'day' }, labelOrder: 'name', doneOrder: 'newest', machineOrder: 'first', columns: null, tableSort: [{ column: 'depends', direction: 'asc' }], tableGroup: [], groupChosen: false, turnGroup: ['due'], turnSort: [{ column: 'due', direction: 'asc' }], turnColumns: null, tableLayout: 'auto' }
    const again = await import('../../../src/features/deck/displayState.js')
    expect(again.getSnapshot()).toEqual({ ...first, openLevels: { goal: false, project: true } })
    localStorage.setItem(LS_DECK_DISPLAY, '{broken')
    vi.resetModules()
    expect((await import('../../../src/features/deck/displayState.js')).getSnapshot()).toEqual({ ...first, openLevels: { goal: true, project: true } })
  })

  it('opens in the order of dependencies on a device that holds the first order of the older form, and keeps an order that was chosen', async () => {
    const oldFirst = [{ column: 'state', direction: 'asc' }, { column: 'due', direction: 'asc' }]
    const opened = async (saved) => {
      localStorage.setItem(LS_DECK_DISPLAY, JSON.stringify(saved))
      vi.resetModules()
      return (await import('../../../src/features/deck/displayState.js')).getSnapshot().tableSort
    }
    expect(await opened({ showRequests: true, tableSort: oldFirst })).toEqual([{ column: 'depends', direction: 'asc' }])
    expect(await opened({ showRequests: true, tableSort: [{ column: 'due', direction: 'desc' }] })).toEqual([{ column: 'due', direction: 'desc' }])
    expect(await opened({ tableSort: oldFirst })).toEqual(oldFirst)
  })
})
