// @vitest-environment jsdom
//
// Every screen of Deck has the buttons of the zoom. The screens are read from the lists the code builds them from (the seats, the views of each seat, the kinds of page), so a screen that is added
// without a zoom is red here, and so is a seat whose views this test does not know.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, waitFor } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), fetchCalendar: vi.fn(), fetchViewPresets: vi.fn(), fetchRecord: vi.fn() }))
vi.mock('../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
vi.mock('../../../src/features/deck/pages/pageApi.js', () => ({ fetchTimeline: () => Promise.reject(new Error('no door yet')), fetchQuestionsOf: () => Promise.resolve([]) }))
vi.mock('../../../src/features/deck/yourTurnReader.js', () => ({ readYourTurn: () => Promise.resolve(false) }))
// FullCalendar's drawing is tried in a browser; the buttons stand over the grids.
vi.mock('../../../src/features/deck/WeekGrid.jsx', () => ({ default: () => <div /> }))
vi.mock('../../../src/features/deck/MonthGrid.jsx', () => ({ default: () => <div /> }))
// The widths are measured for real (0 under jsdom): a screen that measures an element that is not on the page yet is red here.

import DeckScreen from '../../../src/features/deck/DeckScreen.jsx'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../src/features/deck/deckState.js'
import { closePage, openPage } from '../../../src/features/deck/pages/pageState.js'
import { PANE_VIEWS } from '../../../src/features/deck/paneViews.js'
import { resetPick } from '../../../src/features/deck/run/pickState.js'
import { CALENDAR_VIEWS, TURN_VIEWS, choose, resetSeats } from '../../../src/features/deck/seatState.js'
import { closeSheet, openRowSheet } from '../../../src/features/deck/sheetState.js'
import { KINDS } from '../../../src/features/deck/table/viewShape.js'
import { CALENDAR_RESPONSE, OUTLOOK_RESPONSE, row } from './sampleBoard.js'
import { changed, response, started } from './run/runBoard.js'
import { useDeviceStorage } from './zoomAssert.js'

/** The views of each seat, as the choice of the seat (`seatState.js`) that opens each. */
const VIEWS_OF = {
  your_turn: TURN_VIEWS.map((turnView) => ({ turnView })),
  tasks: KINDS.map((taskView) => ({ taskView })),
  calendar: CALENDAR_VIEWS.map((calendarView) => ({ calendarView })),
}
/** A row of each kind that has a page. */
const PAGES = [['goal', 1], ['project', 10], ['milestone', 30]]

const ITEMS = [...changed({ 101: { run: started() } }), row(30, 'milestone', null, 1, 'Ship the rebuild')]

beforeEach(() => {
  api.fetchItems.mockResolvedValue(response(ITEMS))
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchCalendar.mockResolvedValue(CALENDAR_RESPONSE)
  api.fetchViewPresets.mockResolvedValue({ ok: true, available: false, presets: [], defaults: {} })
  api.fetchRecord.mockResolvedValue({ ok: true, events: [], work_log: [], notes: [] })
})

afterEach(() => {
  cleanup()
  act(() => { closeSheet(); closePage(); resetPick(); resetBoard(); resetDeck(); resetSeats() })
  vi.resetAllMocks()
})

async function showDeck(choice = {}) {
  render(<DeckScreen />)
  await act(async () => {
    applyBoardRead({ items: response(ITEMS), outlook: OUTLOOK_RESPONSE })
    choose(choice)
  })
}
const zoomsIn = (element) => [...element.querySelectorAll('[data-testid="deck-zoom"]')]
const view = () => document.querySelector('.deck-view')

describe('every screen of Deck has a zoom', () => {
  useDeviceStorage()

  it('knows the views of every seat', () => {
    expect(Object.keys(VIEWS_OF).sort()).toEqual(Object.keys(PANE_VIEWS).sort())
  })

  it.each(Object.entries(VIEWS_OF).flatMap(([pane, choices]) => choices.map((choice) => [`${pane} ${Object.values(choice)[0]}`, { pane, ...choice }])))('the seat and view "%s"', async (_name, choice) => {
    await showDeck(choice)
    await waitFor(() => expect(zoomsIn(view())).toHaveLength(1))
  })

  it.each(PAGES)('the page of a %s', async (kind, id) => {
    await showDeck()
    act(() => openPage({ kind, book: 'personal', id }))
    await screen.findByTestId('deck-page-rows')
    expect(zoomsIn(view()).map((zoom) => zoom.dataset.screen)).toContain('page')
  })

  it('the sheet of a row', async () => {
    await showDeck()
    act(() => openRowSheet('personal', 101))
    await waitFor(() => expect(document.querySelector('[data-testid="deck-zoom"][data-screen="sheet"]')).toBeTruthy())
  })

  it('the panel of picking rows to run', async () => {
    await showDeck({ pane: 'tasks' })
    fireEvent.click(await screen.findByTestId('deck-run-start'))
    expect(zoomsIn(await screen.findByTestId('deck-run-panel'))).toHaveLength(1)
  })
})
