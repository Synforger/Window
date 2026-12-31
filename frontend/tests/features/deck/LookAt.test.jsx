// @vitest-environment jsdom
//
// What the operator opens to see what a row is about: a button for each thing under its title, a path opened in the client on the machine of the row's tab, an address in the
// browser, and a press that does not reach the row it stands in.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

const opened = vi.hoisted(() => ({ path: vi.fn(), web: vi.fn() }))
vi.mock('../../../src/features/file-preview/openPath.js', async (importOriginal) => ({ ...(await importOriginal()), openLinkedPath: opened.path }))
vi.mock('../../../src/_common/externalBrowser.js', async (importOriginal) => ({ ...(await importOriginal()), openInBrowser: opened.web }))

import LookAt from '../../../src/features/deck/LookAt.jsx'
import RowForm from '../../../src/features/deck/RowForm.jsx'
import { lookAtOf } from '../../../src/features/deck/lookAt.js'
import { rowOf } from '../../../src/features/deck/yourTurnRow.js'

const t = (key) => key
const ITEM = { id: 5, book: 'personal', level: 'task', title: 'Pick', state: 'waiting', counterpart_tab: 'ses_a', look_at: ['計画書: ~/plans/week.md', '頁: https://example.com/a'] }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('what to look at', () => {
  it('opens a path in the client and an address in the browser, and the press stays the button\'s', () => {
    const onRow = vi.fn()
    render(<div onClick={onRow}><LookAt lookAt={lookAtOf(ITEM)} t={t} /></div>)
    const [plan, page] = screen.getAllByTestId('deck-look-at-open')
    expect(plan.textContent).toContain('計画書')
    fireEvent.click(plan)
    fireEvent.click(page)
    expect(opened.path).toHaveBeenCalledWith('~/plans/week.md', { tabId: 'ses_a' })
    expect(opened.web).toHaveBeenCalledWith('https://example.com/a')
    expect(onRow).not.toHaveBeenCalled()
  })

  it('reads the paths of a row of another machine on that machine', () => {
    expect(lookAtOf({ ...ITEM, machine: 'home' }).tabId).toBe('home:ses_a')
    expect(lookAtOf({ ...ITEM, machine: 'home', counterpart_tab: 'company:ses_b' }).tabId).toBe('company:ses_b')
  })

  it('draws nothing for a row with none, and drops an entry that is not in the form', () => {
    render(<LookAt lookAt={lookAtOf({ ...ITEM, look_at: undefined })} t={t} />)
    expect(screen.queryByTestId('deck-look-at')).toBeNull()
    expect(lookAtOf({ ...ITEM, look_at: ['~/plans/week.md'] }).entries).toEqual([])
  })

  it('makes a path written in the texts of a question pressable', () => {
    const row = rowOf({ item: { ...ITEM, now_state: '中身は ~/plans/week.md に在ります' }, path: [] })
    render(<RowForm row={row} t={t} />)
    fireEvent.click(screen.getByText('~/plans/week.md'))
    expect(opened.path).toHaveBeenCalledWith('~/plans/week.md')
  })
})
