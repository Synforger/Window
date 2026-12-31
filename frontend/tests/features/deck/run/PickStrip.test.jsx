// @vitest-environment jsdom
//
// Picking rows to run on a phone: a strip with the figures and the start button stands in place of the panel, and pressing it opens the rails over the whole view.
// A computer keeps the panel however small its window.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, cleanup, fireEvent, screen, act, within } from '@testing-library/react'

const api = vi.hoisted(() => ({ fetchItems: vi.fn(), fetchOutlook: vi.fn(), postRun: vi.fn(), fetchViewPresets: vi.fn() }))
vi.mock('../../../../src/features/deck/deckApi.js', async (importOriginal) => ({ ...(await importOriginal()), ...api }))
const panel = vi.hoisted(() => ({ isWide: false }))
vi.mock('../../../../src/_common/useIsWide.js', () => ({ useIsWide: () => panel.isWide }))

import { resetBoard } from '../../../../src/features/deck/boardState.js'
import { resetDeck } from '../../../../src/features/deck/deckState.js'
import { DeckApiError } from '../../../../src/features/deck/deckApi.js'
import { chooseDisplay, resetDisplay } from '../../../../src/features/deck/displayState.js'
import { resetPick, setHeight } from '../../../../src/features/deck/run/pickState.js'
import { resetSeats } from '../../../../src/features/deck/seatState.js'
import { resetSplit } from '../../../../src/features/deck/splitState.js'
import TaskBar from '../../../../src/features/deck/TaskBar.jsx'
import RowsView from '../../../../src/features/deck/table/RowsView.jsx'
import { useCurrentView } from '../../../../src/features/deck/table/useCurrentView.js'
import { useT } from '../../../../src/i18n/t.js'
import { OUTLOOK_RESPONSE } from '../sampleBoard.js'
import { response } from './runBoard.js'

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

/** The screen the media queries answer for: worked by fingers or not, its window short or not. */
const stubScreen = ({ fingers = false, short = false }) => vi.stubGlobal('matchMedia', (query) => ({
  matches: (query === '(pointer: coarse)' && fingers) || (query.includes('max-height') && short),
  addEventListener() {},
  removeEventListener() {},
}))

beforeEach(() => {
  panel.isWide = false
  stubScreen({ fingers: true })
  vi.stubGlobal('localStorage', makeLocalStorage())
  api.fetchItems.mockResolvedValue(response())
  api.fetchOutlook.mockResolvedValue(OUTLOOK_RESPONSE)
  api.fetchViewPresets.mockResolvedValue({ ok: true, available: false, presets: [], defaults: {} })
})

afterEach(() => {
  cleanup()
  act(() => { resetBoard(); resetDeck(); resetSeats(); resetDisplay(); resetSplit(); resetPick() })
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

const mount = async () => {
  act(() => chooseDisplay({ tableSort: [{ column: 'name', direction: 'asc' }], tableGroup: ['theme', 'project'], groupChosen: true }))
  render(<Seat />)
  await screen.findByTestId('deck-table')
  press('deck-run-start')
}
const press = (testId) => fireEvent.click(screen.getByTestId(testId))
const box = (title) => screen.getByRole('checkbox', { name: `Pick “${title}”` })
const cardOf = (title) => screen.getAllByTestId('deck-run-card').find((node) => node.querySelector('b').textContent === title)
const strip = () => screen.getByTestId('deck-run-panel')
const figures = () => screen.getByTestId('deck-run-strip-figures').textContent

describe('the strip of a phone', () => {
  it('is only the button, which cannot be pressed, while nothing is picked', async () => {
    await mount()
    expect(strip().className).toContain('deck-run-strip')
    expect(screen.getByTestId('deck-run-enter').textContent).toBe('Tick a row first')
    expect(screen.getByTestId('deck-run-enter').disabled).toBe(true)
    expect(screen.queryByTestId('deck-run-strip-open')).toBeNull()
    expect(screen.queryByTestId('deck-run-pick-head')).toBeNull()
    expect(screen.queryByTestId('deck-run-grip')).toBeNull()
  })

  it('says the count, the time and the tokens, and a second line only for what will not start', async () => {
    await mount()
    fireEvent.click(box('Write the dependencies'))
    expect(figures()).toBe('1 picked · about 1.5 h · Tokens about 0.60%')
    expect(screen.queryByTestId('deck-run-strip-notes')).toBeNull()
    fireEvent.click(box('Draw the arrows'))
    expect(screen.getByTestId('deck-run-strip-notes').textContent).toBe('! 1 will not start')
    expect(screen.getByTestId('deck-run-enter').textContent).toBe('Start running')
    expect(strip().textContent).not.toContain('→')
  })

  it('says no time and no tokens when nothing picked can be counted', async () => {
    await mount()
    fireEvent.click(box('Swap the picture'))
    expect(figures()).toBe('1 picked')
    expect(screen.getByTestId('deck-run-strip-notes').textContent).toBe('! 1 unestimated')
  })

  it('names the accounts only when the tokens are split between two', async () => {
    await mount()
    fireEvent.click(box('Write the dependencies'))
    fireEvent.click(box('Test the restore'))
    expect(figures()).toContain('Tokens (Company) about 0.20% · Tokens (Personal) about 0.60%')
  })

  it('opens the rails over the whole view, where a row can be added, and keeps the picks when it is closed', async () => {
    await mount()
    fireEvent.click(box('Draw the arrows'))
    press('deck-run-strip-open')
    expect(strip().className).toContain('deck-run-panel-big')
    expect(screen.queryByTestId('deck-run-grip')).toBeNull()
    expect(screen.getByTestId('deck-run-enter')).toBeTruthy()
    fireEvent.click(within(cardOf('Add the order')).getByTestId('deck-run-add'))
    expect(screen.getByTestId('deck-run-big').textContent).toBe('Shrink')
    press('deck-run-big')
    expect(strip().className).toContain('deck-run-strip')
    expect(screen.queryAllByTestId('deck-run-card')).toHaveLength(0)
    expect(figures()).toContain('2 picked')
    expect(box('Add the order').getAttribute('aria-checked')).toBe('true')
  })

  it('does not take the height the panel was dragged to', async () => {
    await mount()
    act(() => setHeight(500))
    expect(strip().style.height).toBe('')
  })

  it('says on the second line what was not taken and that the start failed', async () => {
    api.postRun.mockResolvedValueOnce({ ok: true, started: [], refused: [{ book: 'personal', item: 101, code: 'already_running' }] })
    await mount()
    fireEvent.click(box('Write the dependencies'))
    await act(async () => { press('deck-run-enter') })
    expect(screen.getByTestId('deck-run-strip-notes').textContent).toBe('! 1 not taken')
    api.postRun.mockRejectedValueOnce(new DeckApiError('network', '', 0))
    await act(async () => { press('deck-run-enter') })
    expect(screen.getByTestId('deck-run-strip-notes').textContent).toContain('network')
    press('deck-run-strip-open')
    expect(screen.getByTestId('deck-run-refused').textContent).toContain('It is running already')
  })
})

describe('a phone held on its side', () => {
  it('has the strip though the panel is wide, as its window is short', async () => {
    panel.isWide = true
    stubScreen({ fingers: true, short: true })
    await mount()
    expect(strip().className).toContain('deck-run-strip')
    expect(screen.queryByTestId('deck-run-grip')).toBeNull()
  })

  it('keeps the panel as it is on a touch screen that is wide and tall', async () => {
    panel.isWide = true
    await mount()
    expect(strip().className).toBe('deck-run-panel')
    expect(screen.getByTestId('deck-run-grip')).toBeTruthy()
    expect(screen.getByTestId('deck-run-pick-head')).toBeTruthy()
  })
})

describe('a computer, whose screen is not worked by fingers', () => {
  it('keeps the panel on a narrow window, with its grip and the height it was dragged to', async () => {
    stubScreen({})
    await mount()
    act(() => setHeight(500))
    expect(strip().className).toBe('deck-run-panel deck-run-narrow')
    expect(strip().style.height).toBe('500px')
    expect(screen.getByTestId('deck-run-grip')).toBeTruthy()
    expect(screen.getByTestId('deck-run-pick-head')).toBeTruthy()
  })

  it('keeps the panel on a short window', async () => {
    panel.isWide = true
    stubScreen({ short: true })
    await mount()
    expect(strip().className).toBe('deck-run-panel')
    expect(screen.getByTestId('deck-run-grip')).toBeTruthy()
  })
})
