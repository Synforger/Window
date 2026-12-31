// The words for who holds a row, who owns it and whom it waits for: the operator, a tier, a person or anyone outside, and no name at all.
import { describe, it, expect } from 'vitest'
import { holderOf, holderText, whoText } from '../../../src/features/deck/holderLabel.js'
import { isTierId, parseTierId } from '../../../src/features/deck/tierId.js'

const WORDS = { 'deck.assignee_operator': 'You' }
const t = (key) => WORDS[key]
const DECK = 'agent_a:tiers/AP/tiers/Deck'
const named = (text, withAgent = false) => whoText(text, { t, withAgent })

describe('whoText', () => {
  it('says "You" for the operator, however it is capitalised or spaced', () => {
    for (const text of ['operator', 'Operator', '  OPERATOR ']) expect(named(text)).toBe('You')
  })

  it('names a tier by its name and never writes its id', () => {
    expect(named(DECK)).toBe('AP / Deck')
    // no agent's name is known here, and the id is not written in its place
    for (const text of [named(DECK, true), named('agent_a:normal')]) expect(text).not.toContain('agent_a')
    expect(named(DECK, true)).toMatch(/ · AP \/ Deck$/)
  })

  it('writes a person and anyone outside as written, a colon in it too', () => {
    for (const text of ['Sato', 'the reply of Apple', 'customer: Sato', 'https://example.test/a', 'note:later', 'agent_a:tiers', 'the operator of the plant']) expect(named(text)).toBe(text)
  })

  it('is empty for no name', () => {
    for (const text of [null, undefined, '']) expect(named(text)).toBe('')
  })
})

describe('holderOf', () => {
  it('tells the operator, a person, the tier a row stands in and nobody apart', () => {
    const tier = parseTierId(DECK)
    expect(holderOf({ assignee: ' Operator' }, tier)).toEqual({ kind: 'operator' })
    expect(holderOf({ assignee: 'Sato' }, tier)).toEqual({ kind: 'person', name: 'Sato' })
    // a colon does not make a person a tier, also where the row was read into one
    expect(holderOf({ assignee: 'customer: Sato' }, parseTierId('customer: Sato'))).toEqual({ kind: 'person', name: 'customer: Sato' })
    expect(holderOf({ assignee: DECK }, tier)).toEqual({ kind: 'tier', tier })
    expect(holderOf({ assignee: null }, null)).toBeNull()
    expect(holderText(holderOf({ assignee: 'operator' }, null), { t, withAgent: false })).toBe('You')
  })
})

describe('isTierId', () => {
  it('takes the id the backend takes and no other text with a colon', () => {
    for (const text of [DECK, 'agent_a:normal', 'agent_a:tiers/AP']) expect(isTierId(text)).toBe(true)
    for (const text of ['agent a:normal', 'machine:tab-id', 'agent_a:tiers/AP/Deck', 'agent_a:', ':normal']) expect(isTierId(text)).toBe(false)
  })
})
