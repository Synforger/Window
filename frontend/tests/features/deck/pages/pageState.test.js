// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { act } from '@testing-library/react'
import { applyBoardRead, resetBoard } from '../../../../src/features/deck/boardState.js'
import { closePage, followHash, getSnapshot, hashOf, openPage, openRowOnPage, pageFromHash } from '../../../../src/features/deck/pages/pageState.js'
import { closeSheet, getSnapshot as getSheet, openRowSheet } from '../../../../src/features/deck/sheetState.js'
import { OUTLOOK_RESPONSE, PERSONAL_ITEMS, TODAY } from '../sampleBoard.js'

const read = () => act(() => applyBoardRead({ items: { today: TODAY, books: [{ name: 'personal', items: PERSONAL_ITEMS, links: [], health_advice: {} }] }, outlook: OUTLOOK_RESPONSE }))

beforeEach(() => { window.location.hash = '' })
afterEach(() => act(() => { closePage(); closeSheet(); resetBoard() }))

describe('the address of a page', () => {
  it('is written and read back for each kind of page', () => {
    expect(hashOf({ kind: 'project', book: 'personal', id: 2 })).toBe('#deck/project/personal/2')
    expect(hashOf({ kind: 'book', book: 'my book', id: null })).toBe('#deck/book/my%20book')
    for (const page of [{ kind: 'goal', book: 'personal', id: 1 }, { kind: 'milestone', book: 'a b', id: 9 }, { kind: 'book', book: 'personal', id: null }]) expect(pageFromHash(hashOf(page))).toEqual(page)
  })

  it('names no page for an address that is not one', () => {
    for (const hash of ['', '#other', '#deck/', '#deck/task/personal/3', '#deck/project/personal', '#deck/project/personal/x']) expect(pageFromHash(hash)).toBeNull()
  })
})

describe('going to a page', () => {
  it('keeps the page and writes it in the address, and leaving takes both away', () => {
    act(() => openPage({ kind: 'goal', book: 'personal', id: 1 }))
    expect(getSnapshot().page).toEqual({ kind: 'goal', book: 'personal', id: 1 })
    expect(window.location.hash).toBe('#deck/goal/personal/1')
    act(() => closePage())
    expect(getSnapshot().page).toBeNull()
    expect(window.location.hash).toBe('')
  })

  it('follows the address when it changes', () => {
    const stop = followHash()
    act(() => { window.location.hash = '#deck/project/personal/2'; window.dispatchEvent(new HashChangeEvent('hashchange')) })
    expect(getSnapshot().page).toEqual({ kind: 'project', book: 'personal', id: 2 })
    stop()
  })
})

describe('opening a row where it is read', () => {
  it('goes to the page of a goal or a project', () => {
    openRowOnPage({ book: 'personal', id: 1, level: 'goal', parent_id: null })
    expect(getSnapshot().page).toEqual({ kind: 'goal', book: 'personal', id: 1 })
    openRowOnPage({ book: 'personal', id: 2, level: 'project', parent_id: 1 })
    expect(getSnapshot().page).toEqual({ kind: 'project', book: 'personal', id: 2 })
  })

  it('opens a task, and a request under a task, as a sheet over the screen as it stands', async () => {
    await read()
    openRowOnPage({ book: 'personal', id: 5, level: 'task', parent_id: 2 })
    expect(getSnapshot().page).toBeNull()
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 5 })
    act(() => openPage({ kind: 'goal', book: 'personal', id: 1 }))
    openRowOnPage({ book: 'personal', id: 13, level: 'subtask', parent_id: 5 })
    expect(getSnapshot().page).toEqual({ kind: 'goal', book: 'personal', id: 1 })
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 13 })
  })

  it('opens only the sheet for a row with no project over it', async () => {
    await read()
    openRowOnPage({ book: 'personal', id: 99, level: 'task', parent_id: null })
    expect(getSnapshot().page).toBeNull()
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 99 })
  })

  it('shuts the sheet when a page is gone to from it, so that the page is seen', () => {
    openRowSheet('personal', 5)
    act(() => openPage({ kind: 'project', book: 'personal', id: 2 }))
    expect(getSheet().target).toBeNull()
    expect(getSnapshot().page).toEqual({ kind: 'project', book: 'personal', id: 2 })
  })
})

// The history of the browser moves on a later turn.
const moved = () => new Promise((resolve) => setTimeout(resolve, 30))
const back = async () => { window.history.back(); await moved() }
const hasSheetEntry = () => window.history.state?.deckSheet === true

describe('the sheet and the back of a device', () => {
  beforeEach(moved)

  it('shuts the sheet alone, and the page under it stays', async () => {
    act(() => openPage({ kind: 'goal', book: 'personal', id: 1 }))
    openRowSheet('personal', 5)
    await moved()
    await back()
    expect(getSheet().target).toBeNull()
    expect(getSnapshot().page).toEqual({ kind: 'goal', book: 'personal', id: 1 })
    expect(window.location.hash).toBe('#deck/goal/personal/1')
  })

  it('has one entry for the sheet, whichever rows it moves through, and takes it away when the sheet is shut another way', async () => {
    const before = window.history.state
    openRowSheet('personal', 5)
    await moved()
    expect(hasSheetEntry()).toBe(true)
    const length = window.history.length
    openRowSheet('personal', 13)
    await moved()
    expect(window.history.length).toBe(length)
    closeSheet()
    await moved()
    expect(hasSheetEntry()).toBe(false)
    expect(window.history.state).toEqual(before)
  })

  it('keeps a sheet opened again before the history has moved, with an entry of its own', async () => {
    openRowSheet('personal', 5)
    closeSheet()
    openRowSheet('personal', 13)
    await moved()
    expect(getSheet().target).toEqual({ kind: 'row', book: 'personal', id: 13 })
    expect(hasSheetEntry()).toBe(true)
  })

  it('keeps its entry when what opened it rewrites the address right after, as the link of a notice does', async () => {
    openRowSheet('personal', 5)
    window.history.replaceState({}, '', window.location.pathname)
    await moved()
    await back()
    expect(getSheet().target).toBeNull()
  })

  it('takes its entry out when the page gone to from it is the one under it', async () => {
    act(() => openPage({ kind: 'project', book: 'personal', id: 2 }))
    const before = window.history.state
    openRowSheet('personal', 5)
    await moved()
    act(() => openPage({ kind: 'project', book: 'personal', id: 2 }))
    await moved()
    expect(getSheet().target).toBeNull()
    expect(window.history.state).toEqual(before)
  })

  it('leaves no entry of a sheet behind when a page is gone to from it', async () => {
    openRowSheet('personal', 5)
    await moved()
    act(() => openPage({ kind: 'project', book: 'personal', id: 2 }))
    expect(hasSheetEntry()).toBe(false)
  })
})
