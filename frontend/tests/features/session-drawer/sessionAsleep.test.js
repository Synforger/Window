import { describe, it, expect } from 'vitest'
import { asleepChanges, wakeChanges } from '../../../src/features/session-drawer/sessionAsleep.js'

describe('asleepChanges', () => {
  const sessions = [
    { id: 'ses_a', asleep: false },
    { id: 'ses_b', asleep: true },
    { id: 'ses_c' },
  ]

  it('names the tabs that went to sleep and the tabs that woke up', () => {
    const payload = { ses_a: { asleep: true }, ses_b: { asleep: false }, ses_c: { asleep: true } }
    expect(asleepChanges(sessions, payload)).toEqual([['ses_a', true], ['ses_b', false], ['ses_c', true]])
  })

  it('names nothing when every tab already shows what the snapshot says', () => {
    const payload = { ses_a: { asleep: false }, ses_b: { asleep: true }, ses_c: { asleep: false } }
    expect(asleepChanges(sessions, payload)).toEqual([])
  })

  it('leaves a tab alone when the snapshot says nothing about whether it sleeps', () => {
    const payload = { ses_a: { busy: false }, ses_b: {}, ses_c: null }
    expect(asleepChanges(sessions, payload)).toEqual([])
  })

  it('ignores a tab the list does not have', () => {
    expect(asleepChanges(sessions, { ses_z: { asleep: true } })).toEqual([])
  })

  it('takes a missing snapshot for nothing to change', () => {
    expect(asleepChanges(sessions, undefined)).toEqual([])
  })
})

describe('wakeChanges', () => {
  const sessions = [{ id: 'ses_a' }, { id: 'ses_b', wake: 'waking' }, { id: 'ses_c', wake: 'failed' }]

  it('names the tabs whose wake started, ended or failed', () => {
    const payload = { ses_a: { wake: 'waking' }, ses_b: { wake: 'failed' }, ses_c: { wake: null } }
    expect(wakeChanges(sessions, payload)).toEqual([['ses_a', 'waking'], ['ses_b', 'failed'], ['ses_c', null]])
  })

  it('names nothing when the rows agree, or when the snapshot says nothing about the wake', () => {
    expect(wakeChanges(sessions, { ses_a: { wake: null }, ses_b: { wake: 'waking' }, ses_c: { busy: false } })).toEqual([])
    expect(wakeChanges(sessions, undefined)).toEqual([])
  })
})
