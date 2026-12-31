// @vitest-environment jsdom
//
// The way at the top of a page as boxes in boxes: the book's box holds everything, each parent of the row has one way down to the tag of the page, no title is folded or cut, the colour is a mark by the kind of the row,
// and a press on a box goes to its page.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, it, expect, afterEach } from 'vitest'
import { render, cleanup, fireEvent, screen, act, within } from '@testing-library/react'

import PageCrumbs from '../../../../src/features/deck/pages/PageCrumbs.jsx'
import { closePage, getSnapshot as getPage } from '../../../../src/features/deck/pages/pageState.js'
import en from '../../../../src/i18n/en.json'
import { row } from '../sampleBoard.js'

const t = (key, vars = {}) => Object.entries(vars).reduce((text, [name, value]) => text.replace(`{${name}}`, value), en[key])
const LONG = 'Put every tool of the work in one place, so that each of them moves the same way on whichever machine it is run'
const ROWS = [
  row(1, 'goal', null, 1, 'Take my own time back'),
  row(2, 'goal', 1, 1, LONG),
  row(3, 'goal', 2, 1, 'The agents plan their own work'),
  row(4, 'goal', 3, 1, 'Remake the way at the top of a page'),
  row(5, 'milestone', null, 1, 'A whole day of work from the phone before the spring version'),
  row(6, 'project', 3, 1, 'Two places', { theme_ids: [3], milestone_ids: [5] }),
  row(7, 'project', 1, 2, 'Three places', { theme_ids: [1, 3], milestone_ids: [5] }),
  row(8, 'milestone', null, 2, 'Right under the book'),
]
const BOOK = { name: 'personal', items: ROWS, links: [] }

const show = (id) => render(<PageCrumbs item={ROWS.find((item) => item.id === id)} book={BOOK} t={t} />)
const way = () => screen.getByTestId('deck-page-crumbs')
const titles = () => within(way()).queryAllByTestId('deck-table-chip').map((node) => node.textContent)
/** The titles of the boxes round `node`, the outermost first. */
const boxesRound = (node) => {
  const found = []
  for (let box = node.parentElement.closest('.deck-way-box'); box; box = box.parentElement.closest('.deck-way-box')) found.unshift(box.querySelector(':scope > .deck-way-name').textContent)
  return found
}
const marks = () => [...way().querySelectorAll('.deck-way-mark')].map((mark) => mark.className.replace('deck-way-mark deck-way-mark-', ''))

afterEach(() => {
  cleanup()
  act(() => closePage())
})

describe('the way at the top of a page', () => {
  it('holds each box in the one above it, the book outermost, every title whole, with the tag of the page innermost and not its name', () => {
    show(4)
    const here = screen.getByTestId('deck-page-crumb-here')
    expect(here.textContent).toBe('This page')
    expect(here.getAttribute('aria-current')).toBe('page')
    expect(boxesRound(here)).toEqual(['Book', 'Take my own time back', LONG, 'The agents plan their own work'])
    expect(way().textContent).not.toContain('…')
    expect(way().textContent).not.toContain('Remake the way at the top of a page')
    expect(marks()).toEqual(['book', 'goal', 'goal', 'goal'])
  })

  it('has no rule that cuts a title short', () => {
    const css = readFileSync(resolve(import.meta.dirname, '../../../../src/features/deck/pages/Page.css'), 'utf-8')
    const rules = css.split('\n').filter((line) => /^\.deck-(page-crumbs|way-(box|name))/.test(line)).join('\n')
    expect(rules).not.toMatch(/ellipsis|nowrap|line-clamp|overflow: *hidden/)
  })

  it('shows one way for each of two parents, each in the colour of its own kind, inside the one box of the book', () => {
    show(6)
    const heres = screen.getAllByTestId('deck-page-crumb-here')
    expect(heres.map(boxesRound)).toEqual([
      ['Book', 'Take my own time back', LONG, 'The agents plan their own work'],
      ['Book', 'A whole day of work from the phone before the spring version'],
    ])
    expect(marks()).toEqual(['book', 'goal', 'goal', 'goal', 'milestone'])
    expect(screen.queryByTestId('deck-page-crumbs-more')).toBeNull()
  })

  it('says how many more ways there are past two', () => {
    show(7)
    expect(screen.getAllByTestId('deck-page-crumb-here')).toHaveLength(2)
    const more = screen.getByTestId('deck-page-crumbs-more')
    expect(more.textContent).toBe(t('deck.table_place_more', { count: 1 }))
    expect(more.title).toBe('A whole day of work from the phone before the spring version')
  })

  it('is the box of the book and the tag alone for a row right under the book', () => {
    show(8)
    expect(titles()).toEqual([])
    expect(boxesRound(screen.getByTestId('deck-page-crumb-here'))).toEqual(['Book'])
  })

  it.each([
    ['a theme', 'Take my own time back', { kind: 'goal', book: 'personal', id: 1 }],
    ['a theme inside a theme', 'The agents plan their own work', { kind: 'goal', book: 'personal', id: 3 }],
    ['a milestone', 'A whole day of work from the phone before the spring version', { kind: 'milestone', book: 'personal', id: 5 }],
  ])('goes to the page of %s when its box is pressed', (_, title, page) => {
    show(6)
    fireEvent.click(within(way()).getByRole('button', { name: title }))
    expect(getPage().page).toEqual(page)
  })

  it('goes to the page of the book when the box of the book is pressed', () => {
    show(6)
    fireEvent.click(screen.getByTestId('deck-page-crumb'))
    expect(getPage().page).toEqual({ kind: 'book', book: 'personal', id: null })
  })
})
