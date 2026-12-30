import { describe, it, expect } from 'vitest'
import { blockersOf, bookFacts, progressOf } from '../../../src/features/deck/listStats.js'
import { row } from './sampleBoard.js'

const ITEMS = [
  row(1, 'goal', null, 1, 'Goal'),
  row(2, 'project', 1, 1, 'Project'),
  row(3, 'task', 2, 1, 'With subtasks'),
  row(4, 'subtask', 3, 1, 'First', { state: 'done' }),
  row(5, 'subtask', 3, 2, 'Second'),
  row(6, 'task', 2, 2, 'Alone', { state: 'done' }),
  row(7, 'task', 2, 3, 'Untouched'),
  row(8, 'task', 2, 4, 'Dropped', { state: 'cancelled' }),
  row(9, 'project', 1, 2, 'Empty project'),
]
const facts = bookFacts({ items: ITEMS, links: [] })
const at = (id) => ITEMS.find((item) => item.id === id)

describe('how many rows below are done', () => {
  it('counts the rows of one level below a row, whatever stands between, and not the cancelled', () => {
    expect(progressOf(at(2), facts, 'task')).toEqual({ done: 1, total: 3 })
    expect(progressOf(at(1), facts, 'project')).toEqual({ done: 0, total: 2 })
    expect(progressOf(at(1), facts, 'task')).toEqual({ done: 1, total: 3 })
    expect(progressOf(at(9), facts, 'task')).toEqual({ done: 0, total: 0 })
  })
})

describe('what holds a task back', () => {
  const links = [
    { id: 1, kind: 'depends', item_id: 6, other_id: 3 },
    { id: 2, kind: 'depends', item_id: 6, other_id: 4 },
    { id: 3, kind: 'depends', item_id: 7, external_db: 'company' },
    { id: 4, kind: 'related', item_id: 7, other_id: 3 },
  ]
  const linked = bookFacts({ items: ITEMS, links })

  it('names the rows it depends on that are not closed, and the book it waits for', () => {
    expect(blockersOf(at(6), linked)).toEqual([{ kind: 'row', title: 'With subtasks', holder: null }])
    expect(blockersOf(at(7), linked)).toEqual([{ kind: 'book', book: 'company' }])
    expect(blockersOf(at(3), linked)).toEqual([])
  })

  it('says who holds each row it waits for: the operator, a person or the tier, none for a row nobody holds', () => {
    const held = (assignee) => bookFacts({ items: ITEMS.map((item) => (item.id === 3 ? { ...item, assignee } : item)), links })
    expect(blockersOf(at(6), held('operator'))[0].holder).toEqual({ kind: 'operator' })
    expect(blockersOf(at(6), held('Sato'))[0].holder).toEqual({ kind: 'person', name: 'Sato' })
    expect(blockersOf(at(6), held('agent_a:tiers/AP'))[0].holder).toEqual({ kind: 'tier', tier: { id: 'agent_a:tiers/AP', agent: 'agent_a', names: ['AP'] } })
  })

  it('says what a waiting task waits for, after the lines it depends on', () => {
    const waiting = { ...at(6), state: 'waiting', wait_condition: 'the review', waiting_on: 'Apple' }
    expect(blockersOf(waiting, linked)).toEqual([{ kind: 'row', title: 'With subtasks', holder: null }, { kind: 'wait', text: 'the review / Apple' }])
    expect(blockersOf({ ...at(7), state: 'waiting' }, linked)).toEqual([{ kind: 'book', book: 'company' }])
  })

  it('says why a task is held back after what it waits for, whatever its state, and nothing for a row without the field', () => {
    const waiting = { ...at(6), state: 'waiting', waiting_on: 'Apple', hold_reason: 'the store is closed' }
    expect(blockersOf(waiting, linked).slice(1)).toEqual([{ kind: 'wait', text: 'Apple' }, { kind: 'hold', text: 'the store is closed' }])
    expect(blockersOf({ ...at(3), state: 'someday', hold_reason: 'next quarter' }, linked)).toEqual([{ kind: 'hold', text: 'next quarter' }])
    expect(blockersOf({ ...at(3), hold_reason: null }, linked)).toEqual([])
  })
})
