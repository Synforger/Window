// @vitest-environment jsdom
//
// Running on the screen: the button of the bar puts boxes on the lines and headings of the table, the panel shows the ticked rows in rails and starts them,
// "Running" shows them with how each stands, stops them, shows the result of a done one and takes a done rail away once it is looked at.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, waitFor, within } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), postRun: vi.fn(), postRunStop: vi.fn(), postSeenChanges: vi.fn(), fetchRecord: vi.fn(), fetchViewPresets: vi.fn() }))
vi.mock('../../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
const asked = vi.hoisted(() => ({ widths: [] }))
vi.mock('../../../../src/_common/useIsWide.js', () => ({ useIsWide: (_ref, minWidth) => { asked.widths.push(minWidth); return true } }))

import { resetBoard } from '../../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../../src/features/deck/deckState.js'
import { DeckApiError } from '../../../../src/features/deck/deckApi.js'
import { chooseDisplay, resetDisplay } from '../../../../src/features/deck/displayState.js'
import { resetPick } from '../../../../src/features/deck/run/pickState.js'
import { getSnapshot as getSeats, resetSeats } from '../../../../src/features/deck/seatState.js'
import { closeSheet, getSnapshot as getSheet } from '../../../../src/features/deck/sheetState.js'
import { resetSplit } from '../../../../src/features/deck/splitState.js'
import TaskBar from '../../../../src/features/deck/TaskBar.jsx'
import RowsView from '../../../../src/features/deck/table/RowsView.jsx'
import { useCurrentView } from '../../../../src/features/deck/table/useCurrentView.js'
import { useT } from '../../../../src/i18n/t.js'
import { OUTLOOK_RESPONSE } from '../sampleBoard.js'
import { expectButtonsZoom, keep, kept, zoomOf } from '../zoomAssert.js'
import { changed, response, started } from './runBoard.js'

function Seat() {
  const t = useT()
  return (
    <>
      <TaskBar t={t} />
      <RowsView view={useCurrentView()} />
    </>
  )
}

function makeLocalStorage() {
  let held = {}
  return { getItem: (name) => (name in held ? held[name] : null), setItem: (name, value) => { held[name] = String(value) }, removeItem: (name) => { delete held[name] } }
}

beforeEach(() => {
  vi.stubGlobal('localStorage', makeLocalStorage())
  api.fetchItems.mockResolvedValue(response())
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchViewPresets.mockResolvedValue({ ok: true, available: false, presets: [], defaults: {} })
  api.fetchRecord.mockResolvedValue({ ok: true, events: [], work_log: [], notes: [] })
  api.postSeenChanges.mockResolvedValue({ ok: true })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  act(() => { resetBoard(); resetDeck(); resetSeats(); resetDisplay(); resetSplit(); resetPick(); closeSheet() })
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

const mount = async () => {
  act(() => chooseDisplay({ tableSort: [{ column: 'name', direction: 'asc' }], tableGroup: ['theme', 'project'], groupChosen: true }))
  render(<Seat />)
  await screen.findByTestId('deck-table')
}
const press = (testId) => fireEvent.click(screen.getByTestId(testId))
const box = (title) => screen.getByRole('checkbox', { name: `Pick “${title}”` })
const lineOf = (title) => screen.getAllByTestId('deck-table-row').find((node) => node.querySelector('[data-testid="deck-table-open"]').textContent === title)
const cardOf = (title) => screen.getAllByTestId('deck-run-card').find((node) => node.querySelector('b').textContent === title)

describe('picking rows in the table', () => {
  it('has no box until the button is pressed, and takes them away again', async () => {
    await mount()
    expect(screen.queryAllByTestId('deck-run-box')).toHaveLength(0)
    press('deck-run-start')
    expect(screen.getByTestId('deck-run-panel').textContent).toContain('Tick rows in the table above')
    expect(screen.getByTestId('deck-run-enter').disabled).toBe(true)
    press('deck-run-start')
    expect(screen.queryByTestId('deck-run-panel')).toBeNull()
    expect(screen.queryAllByTestId('deck-run-box')).toHaveLength(0)
  })

  it('ticks everything under a heading, says "some" after one is taken out, and has no box on a row being done', async () => {
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Order of dependencies'))
    expect(box('Order of dependencies').getAttribute('aria-checked')).toBe('true')
    expect(box('Make Deck easier').getAttribute('aria-checked')).toBe('mixed')
    fireEvent.click(box('Add the order'))
    expect(box('Order of dependencies').getAttribute('aria-checked')).toBe('mixed')
    expect(box('Order of dependencies').textContent).toBe('–')
    expect(screen.queryByRole('checkbox', { name: 'Pick “Look at the certificate”' })).toBeNull()
    expect(within(lineOf('Look at the certificate')).getByTestId('deck-run-started').textContent).toBe('working')
    expect(screen.getAllByTestId('deck-run-box').every((node) => !node.disabled)).toBe(true)
    expect(lineOf('Write the dependencies').className).toContain('deck-run-tinted')
    expect(api.postRun).not.toHaveBeenCalled()
  })

  it('says "running" once on a started row, puts nothing on a closed one, and no box on a heading with nothing to pick under it', async () => {
    api.fetchItems.mockResolvedValue(response(changed({
      101: { run: started() },
      201: { state: 'done' },
      202: { state: 'done' },
      203: { run: started() },
      205: { state: 'cancelled' },
    })))
    await mount()
    act(() => chooseDisplay({ closedMode: 'flow', showCancelled: true }))
    press('deck-run-start')
    const running = within(lineOf('Write the dependencies'))
    expect(running.getByTestId('deck-run-started').textContent).toBe('running')
    expect(running.queryByTestId('deck-run-word')).toBeNull()
    expect(within(lineOf('Look at the certificate')).getByTestId('deck-run-started').textContent).toBe('running')
    const closed = within(lineOf('Test the restore'))
    expect(closed.queryByTestId('deck-run-box')).toBeNull()
    expect(closed.queryByTestId('deck-run-started')).toBeNull()
    expect(screen.queryByRole('checkbox', { name: 'Pick “Checks”' })).toBeNull()
    expect(box('Order of dependencies').getAttribute('aria-checked')).toBe('false')
    press('deck-run-start')
    expect(within(lineOf('Write the dependencies')).getByTestId('deck-run-word').textContent).toBe('running')
  })

  it('says "Stopped" in place of "running" on a stuck row, with its box while rows are picked', async () => {
    api.fetchItems.mockResolvedValue(response(changed({ 101: { run: started({ stuck: true }), in_hand: false }, 203: { run: started(), in_hand: true } })))
    await mount()
    const wordOf = () => within(lineOf('Write the dependencies')).getByTestId('deck-run-word')
    expect(wordOf().textContent).toBe('Stopped')
    expect(wordOf().classList.contains('deck-run-word-stuck')).toBe(true)
    expect(within(lineOf('Look at the certificate')).getByTestId('deck-run-word').textContent).toBe('running')
    press('deck-run-start')
    expect(wordOf().textContent).toBe('Stopped')
    expect(within(lineOf('Write the dependencies')).getByTestId('deck-run-box')).toBeTruthy()
  })

  it('ticks a row set to someday and a provisional one, and says on the button that a row has to be ticked first', async () => {
    api.fetchItems.mockResolvedValue(response(changed({ 201: { state: 'someday' }, 202: { state: 'provisional' } })))
    await mount()
    act(() => chooseDisplay({ showProvisional: true }))
    press('deck-run-start')
    expect(screen.getByTestId('deck-run-enter').textContent).toBe('Tick a row first')
    fireEvent.click(box('Test the restore'))
    fireEvent.click(box('Swap the picture'))
    expect(screen.getByTestId('deck-run-pick-head').textContent).toContain('To run: 2')
    expect(screen.getByTestId('deck-run-enter').textContent).toBe('Start running')
    expect(screen.getByTestId('deck-run-enter').disabled).toBe(false)
  })

  it('shows the figures and the cards of what is ticked, and adds a prerequisite from its dashed card', async () => {
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Write the dependencies'))
    fireEvent.click(box('Draw the arrows'))
    expect(screen.getByTestId('deck-run-pick-head').textContent).toContain('To run: 2')
    expect(screen.getByTestId('deck-run-hours').textContent).toContain('about 1.5 h')
    expect(screen.getByTestId('deck-run-tokens').textContent).toContain('Tokens (Personal) about 0.60% (left of the 7-day window 62.00% · still planned to spend 0.75%)')
    // no figure on the screen is what is left with something taken off it
    expect(document.body.textContent).not.toMatch(/61\.[0-9]{2}%/)
    expect(screen.getByTestId('deck-run-warnings').textContent).toContain('1 will not start because what comes before is not picked')
    expect(cardOf('Draw the arrows').dataset.tone).toBe('blocked')
    expect(cardOf('Add the order').dataset.tone).toBe('ghost')
    fireEvent.click(within(cardOf('Add the order')).getByTestId('deck-run-add'))
    expect(screen.getByTestId('deck-run-hours').textContent).toContain('about 4.5 h')
    expect(screen.queryByTestId('deck-run-warnings')).toBeNull()
  })

  it('shows no time in the head when the ticked rows have no hours to add up', async () => {
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Swap the picture'))
    expect(screen.getByTestId('deck-run-pick-head').textContent).toContain('To run: 1')
    expect(screen.queryByTestId('deck-run-hours')).toBeNull()
    expect(screen.getByTestId('deck-run-warnings').textContent).toContain('1 ')
  })

  it('leaves picking when another view is chosen', async () => {
    await mount()
    press('deck-run-start')
    press('deck-task-view-kanban')
    press('deck-task-view-table')
    expect(screen.queryByTestId('deck-run-panel')).toBeNull()
  })
})

describe('starting', () => {
  it('starts the ticked rows, moves to "Running" and says in words what was not taken', async () => {
    api.postRun.mockResolvedValue({ ok: true, started: [{ book: 'personal', item: 101 }], refused: [{ book: 'personal', item: 201, code: 'not_runnable:someday' }] })
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Write the dependencies'))
    fireEvent.click(box('Test the restore'))
    api.fetchItems.mockResolvedValue(response(changed({ 101: { run: started() } })))
    await act(async () => { press('deck-run-enter') })
    expect(api.postRun).toHaveBeenCalledWith([{ book: 'personal', item: 101 }, { book: 'personal', item: 201 }])
    expect(getSeats().taskView).toBe('run')
    expect(screen.queryByTestId('deck-run-panel')).toBeNull()
    expect(screen.getByTestId('deck-run-head').textContent).toContain('Done 0 / 1')
    expect(screen.getByTestId('deck-run-refused').textContent).toContain('Test the restore: It cannot start as it is (')
  })

  it('stays on the panel when nothing was taken, and says a failure of the door', async () => {
    api.postRun.mockResolvedValueOnce({ ok: true, started: [], refused: [{ book: 'personal', item: 101, code: 'already_running' }] })
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Write the dependencies'))
    await act(async () => { press('deck-run-enter') })
    expect(getSeats().taskView).toBe('table')
    expect(screen.getByTestId('deck-run-refused').textContent).toContain('It is running already')
    api.postRun.mockRejectedValueOnce(new DeckApiError('network', '', 0))
    await act(async () => { press('deck-run-enter') })
    expect(screen.getByTestId('deck-run-failed').textContent).toContain('network')
  })
})

describe('"Running"', () => {
  const doneAt = '2026-12-12T10:00:00+09:00'
  const RUNNING = changed({
    101: { run: started({ done_event_id: 71 }), state: 'done', done_at: doneAt, done_evidence: 'The lines are written.\nThe table reads them.\n\nSecond paragraph.' },
    102: { run: started(), state: 'doing' },
    111: { run: started() },
    112: { run: started() },
    201: { run: started({ done_event_id: 72 }), state: 'done', done_at: doneAt },
    205: { run: started({ done_event_id: 73 }), state: 'done', done_at: doneAt },
  })
  const open = async (items = RUNNING) => {
    api.fetchItems.mockResolvedValue(response(items))
    await mount()
    await act(async () => { press('deck-task-view-run') })
  }

  it('says done of all and what needs eyes beside the name of the view, and marks the running lines of the table', async () => {
    api.fetchItems.mockResolvedValue(response(RUNNING))
    await mount()
    expect(screen.getByTestId('deck-run-tab').textContent).toBe('Running 3/6 · check 1')
    expect(within(lineOf('Add the order')).getByTestId('deck-run-word').textContent).toBe('running')
    expect(within(lineOf('Draw the arrows')).queryByTestId('deck-run-word')).toBeNull()
  })

  it('shows each card with how it stands, without the choices of the table in the bar', async () => {
    await open()
    expect(cardOf('Add the order').dataset.status).toBe('doing')
    expect(cardOf('Decide the order of questions').dataset.status).toBe('ask')
    expect(cardOf('Sort the questions').dataset.status).toBe('later')
    expect(screen.queryByTestId('deck-task-display')).toBeNull()
    expect(screen.queryByTestId('deck-run-start')).toBeNull()
    fireEvent.click(within(cardOf('Decide the order of questions')).getByTestId('deck-run-answer'))
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 111 })
  })

  it('says on a card why it was started, the whole of it in the tooltip, and nothing for a row of an older backend', async () => {
    const startedBy = { kind: 'talk', at: null, words: 'do all of it', item_id: null, title: null }
    await open(changed({ 102: { started_by: startedBy }, 111: { started_by: { ...startedBy, kind: 'unknown', words: null } } }, RUNNING))
    expect(within(cardOf('Add the order')).getByTestId('deck-run-card-start').textContent).toBe('Asked in a conversation: “do all of it”')
    expect(cardOf('Add the order').title).toContain('do all of it')
    expect(within(cardOf('Decide the order of questions')).getByTestId('deck-run-card-start').textContent).toBe('No record')
    expect(within(cardOf('Sort the questions')).queryByTestId('deck-run-card-start')).toBeNull()
  })

  it('names on a stuck card the row that holds it back, a long title cut on the card and whole in the tooltip', async () => {
    const title = 'Write down every dependency there is'
    await open(changed({ 101: { run: null, state: 'waiting', title }, 102: { run: started({ stuck: true, blocker: 101 }), in_hand: false }, 111: { run: started({ stuck: true }) } }, RUNNING))
    expect(cardOf('Add the order').textContent).toContain('! “Write down…”, needed first, has stopped')
    expect(cardOf('Add the order').title).toContain(`! “${title}”, needed first, has stopped`)
    expect(cardOf('Decide the order of questions').textContent).toContain('! Could go, but stopped')
  })

  it('says on a card that waits for a row that starts at a time which row and when, a long title cut on the card and whole in the tooltip', async () => {
    const title = 'Write down every dependency there is'
    const until = new Date(new Date().getFullYear(), 11, 31, 10, 0).toISOString()
    await open(changed({ 101: { run: started(), state: 'waiting', wait_until: until, title }, 102: { run: started() } }, RUNNING))
    expect(cardOf('Add the order').textContent).toContain('Waiting for “Write down…”, which starts at 12/31 10:00')
    expect(cardOf('Add the order').title).toContain(`Waiting for “${title}”, which starts at 12/31 10:00`)
  })

  it('says on a stuck card why the tab that holds the row cannot go on, in place of the row that holds it back', async () => {
    const stopped = (stop, extra = {}) => ({ run: started({ stuck: true, stop, ...extra }), in_hand: false })
    await open(changed({ 101: { run: null, state: 'waiting' }, 102: stopped('usage_limit', { blocker: 101 }), 111: stopped('login'), 112: stopped('bad_request') }, RUNNING))
    expect(cardOf('Add the order').textContent).toContain('! Stopped at a usage limit')
    expect(cardOf('Add the order').textContent).not.toContain('needed first')
    expect(cardOf('Decide the order of questions').textContent).toContain('! Stopped: signed out')
    expect(cardOf('Sort the questions').textContent).toContain('! Stopped by an error of the tab')
  })

  it('says on a stuck card what to do when no word can reach the tab on the other machine', async () => {
    await open(changed({ 102: { run: started({ stuck: true, stop: 'peer_account' }), in_hand: false } }, RUNNING))
    expect(cardOf('Add the order').textContent).toContain('! Not delivered: tell the other tab to start')
  })

  it('says on a card why it is held back, the whole of it in the tooltip, also on a row that is only waited for', async () => {
    const reason = 'The store review is not back yet'
    await open(changed({ 112: { run: started(), hold_reason: reason }, 101: { run: null, state: 'waiting', hold_reason: reason } }, RUNNING))
    for (const title of ['Sort the questions', 'Write the dependencies']) {
      expect(within(cardOf(title)).getByTestId('deck-run-card-hold').textContent).toBe(`Why: ${reason}`)
      expect(cardOf(title).title).toContain(`Why it is held: ${reason}`)
      expect(cardOf(title).className).toContain('deck-run-card-held')
    }
  })

  it('says on the card of a row that waits for a time until when it waits, in place of its state', async () => {
    const until = new Date(new Date().getFullYear(), 11, 31, 18, 0).toISOString()
    await open(changed({ 102: { state: 'waiting', wait_until: until, run: started(), in_hand: false } }, RUNNING))
    expect(cardOf('Add the order').textContent).toContain('Waiting until 12/31 18:00')
    expect(cardOf('Add the order').dataset.status).not.toBe('stuck')
  })

  it('draws the card of a row with neither field as it drew it before there were any', async () => {
    await open()
    const card = cardOf('Add the order')
    expect([...card.children].map((node) => node.tagName)).toEqual(['B', 'SPAN'])
    expect(card.querySelector('span').children).toHaveLength(0)
    expect(card.querySelector('span').textContent).toMatch(/^▶\uFE0E /)
    expect(card.className).toBe('deck-run-card deck-run-card-doing')
    expect(card.title.split('\n')).toHaveLength(2)
    expect(screen.queryByTestId('deck-run-card-hold')).toBeNull()
  })

  it('writes the reason under the title of a line of the table, and no line for a row without one', async () => {
    api.fetchItems.mockResolvedValue(response(changed({ 102: { state: 'waiting', hold_reason: 'The store review is not back yet' } })))
    await mount()
    expect(within(lineOf('Add the order')).getByTestId('deck-table-hold-reason').textContent).toBe('Why it is held: The store review is not back yet')
    expect(screen.getAllByTestId('deck-table-hold-reason')).toHaveLength(1)
    expect(within(lineOf('Write the dependencies')).queryByTestId('deck-table-hold-reason')).toBeNull()
    // cut to one line until it is pressed, as the next step is
    const line = screen.getByTestId('deck-table-hold-reason')
    expect(line.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(line)
    expect(line.getAttribute('aria-expanded')).toBe('true')
  })

  it('shows the first paragraph of the proof of a done card', async () => {
    await open()
    await act(async () => { fireEvent.click(cardOf('Write the dependencies')) })
    const result = screen.getByTestId('deck-run-result')
    expect(result.textContent).toContain('The table reads them.')
    expect(result.textContent).not.toContain('Second paragraph.')
    expect(api.fetchRecord).toHaveBeenCalledWith({ book: 'personal', id: 101 }, expect.anything())
    press('deck-run-result-close')
    expect(screen.queryByTestId('deck-run-result')).toBeNull()
  })

  it('stops one rail or everything, the done rows left out', async () => {
    api.postRunStop.mockResolvedValue({ ok: true, stopped: [] })
    await open()
    await act(async () => { fireEvent.click(screen.getByTestId('deck-run-stop-rail')) })
    expect(api.postRunStop).toHaveBeenLastCalledWith([102, 111, 112].map((item) => ({ book: 'personal', item })))
    await act(async () => { press('deck-run-stop') })
    expect(api.postRunStop).toHaveBeenLastCalledWith([102, 111, 112].map((item) => ({ book: 'personal', item })))
  })

  it('keeps the done rows under "Done" until they are looked at', async () => {
    await open()
    const finished = screen.getByTestId('deck-run-finished')
    expect(within(finished).getAllByTestId('deck-run-card')).toHaveLength(2)
    api.fetchItems.mockResolvedValue(response(changed({ 201: { run: started({ done_event_id: 72, seen: true }) }, 205: { run: started({ done_event_id: 73, seen: true }) } }, RUNNING)))
    await act(async () => { press('deck-run-seen') })
    expect(api.postSeenChanges).toHaveBeenCalledWith({ book: 'personal', eventIds: [72, 73] })
    await waitFor(() => expect(screen.queryByTestId('deck-run-finished')).toBeNull())
    // the two rows leave the rails and stay counted
    expect(screen.getByTestId('deck-run-head').textContent).toContain('Done 3 / 6Left 3')
    expect(screen.getByTestId('deck-run-tab').textContent).toBe('Running 3/6 · check 1')
  })

  it('says at the head when the rest is expected to be done, and how many rows the time leaves out', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(2026, 11, 12, 17, 0))
    const until = new Date(2026, 11, 12, 20, 40).toISOString()
    await open(changed({ 102: { run: started(), state: 'waiting', wait_until: until }, 111: { run: started() } }, RUNNING))
    const finish = screen.getByTestId('deck-run-finish').textContent
    // it starts at 20:40 and takes two hours, rounded up to the half hour
    expect(finish).toContain('Expected to finish tonight about 23:00')
    expect(finish).toContain('(not counting 2 that wait for you or are stopped)')
  })

  it('has no line of an end once every row is done', async () => {
    await open(changed({ 101: { run: started(), state: 'done', done_at: doneAt } }))
    expect(screen.getByTestId('deck-run-head').textContent).toContain('All done 1 / 1')
    expect(screen.queryByTestId('deck-run-finish')).toBeNull()
  })

  it('says nothing runs when nothing was started', async () => {
    await mount()
    await act(async () => { press('deck-task-view-run') })
    expect(screen.getByTestId('deck-run-empty').textContent).toContain('Nothing is running')
  })
})

describe('the zoom', () => {
  it('draws the rails of "Running" larger and smaller, kept apart from the table', async () => {
    api.fetchItems.mockResolvedValue(response(changed({ 101: { run: started() } })))
    keep({ table: 0.5 })
    await mount()
    press('deck-task-view-run')
    expect((await screen.findByTestId('deck-run-view')).className).toContain('deck-zoom-body')
    await expectButtonsZoom('run')
    expect(kept()).toEqual({ table: 0.5 })
  })

  it('draws the picked rows at the zoom of "Running", the head and its buttons as large as ever', async () => {
    keep({ run: 0.5 })
    await mount()
    press('deck-run-start')
    fireEvent.click(box('Write the dependencies'))
    expect(zoomOf('run')).toBe(0.5)
    const zoomed = screen.getByTestId('deck-run-picked')
    expect(zoomed.className).toContain('deck-zoom-body')
    expect(zoomed.contains(cardOf('Write the dependencies'))).toBe(true)
    expect(zoomed.contains(screen.getByTestId('deck-run-enter'))).toBe(false)
  })

  it('lays the rails for the width they have after the zoom', async () => {
    api.fetchItems.mockResolvedValue(response(changed({ 101: { run: started() } })))
    keep({ run: 0.5 })
    await mount()
    asked.widths.length = 0
    press('deck-task-view-run')
    await screen.findByTestId('deck-run-view')
    expect(asked.widths).toContain(320)
  })
})
