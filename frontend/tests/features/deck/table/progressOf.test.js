import { describe, it, expect } from 'vitest'
import { progressOf, shownStateOf } from '../../../../src/features/deck/table/progressOf.js'
import { row } from '../sampleBoard.js'

const GIVEN = { done: 1, total: 2, doing: 1, waiting: 0, todo: 0, estimate_pct: 0.5, actual_pct: 0.1 }

describe('the progress of a row', () => {
  it('is what Deck gave a PJ, none for one that was given nothing, none for a theme and none for a task', () => {
    expect(progressOf(row(2, 'project', 1, 1, 'P1', { progress: GIVEN }))).toBe(GIVEN)
    expect(progressOf(row(3, 'project', 1, 2, 'P2'))).toBeNull()
    expect(progressOf(row(1, 'goal', null, 1, 'G', { progress: GIVEN }))).toBeNull()
    expect(progressOf(row(5, 'task', 2, 1, 'T1'))).toBeNull()
  })
})

describe('the state a PJ shows', () => {
  it('is the state Deck derived for an open PJ, and the row\'s own for any other row or one that is closed', () => {
    expect(shownStateOf(row(1, 'project', null, 1, 'P', { state: 'todo', derived_state: 'done_ready' }))).toBe('done_ready')
    expect(shownStateOf(row(1, 'project', null, 1, 'P', { state: 'cancelled', derived_state: 'todo' }))).toBe('cancelled')
    expect(shownStateOf(row(1, 'goal', null, 1, 'G', { state: 'doing' }))).toBe('doing')
    expect(shownStateOf(row(2, 'task', 1, 1, 'T', { state: 'waiting', derived_state: 'doing' }))).toBe('waiting')
  })
})
