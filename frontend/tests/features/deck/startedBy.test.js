import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { sheetFields } from '../../../src/features/deck/sheetFields.js'
import { startedByText } from '../../../src/features/deck/startedBy.js'
import { TIER_DECK, row } from './sampleBoard.js'

// The time of this machine is Japan's, so that a time the backend gives in UTC is read as it would be on the operator's.
beforeAll(() => vi.stubEnv('TZ', 'Asia/Tokyo'))
afterAll(() => vi.unstubAllEnvs())
beforeAll(() => vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-19T03:00:00Z') }))
afterAll(() => vi.useRealTimers())

const t = (key, values) => (values ? `${key}${JSON.stringify(values)}` : key)
const AT = '2026-12-18T05:08:00Z'
const why = (kind, extra = {}) => ({ kind, at: null, words: null, item_id: null, title: null, ...extra })

describe('why a row was started, in words', () => {
  it.each([
    ['a press, with when it was pressed', why('screen', { at: AT }), 'deck.started_screen{"when":"deck.started_at{\\"time\\":\\"12/18 14:08\\"}"}'],
    ['a request, with when and what was said', why('talk', { at: AT, words: 'do all of it' }),
      'deck.started_talk{"when":"deck.started_at{\\"time\\":\\"12/18 14:08\\"}","words":"do all of it"}'],
    ['a request whose time was not read', why('talk', { words: 'do all of it' }), 'deck.started_talk{"when":"","words":"do all of it"}'],
    ['a row given on the screen', why('given'), 'deck.started_given{"when":""}'],
    ['a row another needs first', why('needed', { item_id: 3, title: 'Build the shelf' }), 'deck.started_needed{"title":"Build the shelf"}'],
    ['a row needed by one with no title to show', why('needed'), 'deck.started_needed_other'],
    ['an answer of the operator to the row it waited on', why('answered', { words: 'do all of it', item_id: 3, title: 'Which shelf' }),
      'deck.started_answered{"title":"Which shelf","when":"","words":"do all of it"}'],
    ['an answer on a row with no title to show', why('answered', { words: 'do all of it' }), 'deck.started_answered_other{"when":"","words":"do all of it"}'],
    ['the row before it done', why('after_done', { item_id: 3, title: 'Cut the boards' }), 'deck.started_after_done{"title":"Cut the boards","when":""}'],
    ['the row before it cancelled, with no title to show', why('after_cancel'), 'deck.started_after_cancel_other{"when":""}'],
    ['a row put in before the reason was kept', why('unknown'), 'deck.started_unknown'],
    ['a row not in the run', null, ''],
    ['a row of a machine that does not say', undefined, ''],
  ])('%s', (_name, startedBy, words) => {
    expect(startedByText(startedBy, t)).toBe(words)
  })
})

describe('what the sheet of a row writes of how it came about', () => {
  const item = { ...row(1, 'task', null, 1, 'Task'), owner: TIER_DECK }
  const fieldsOf = (extra, tabs) => Object.fromEntries(sheetFields({ ...item, ...extra }, { t, today: '2026-12-19', byId: new Map(), links: [], withAgent: false, tabs })
    .map(({ key, lines }) => [key, lines]))

  it("keeps the words the operator asked in apart from the text a tab wrote", () => {
    const fields = fieldsOf({ request_text: 'Sweep the shed, as the tab words it', asked_words: null })
    expect(fields.asked_words).toEqual([])
    expect(fields.request_text).toEqual(['Sweep the shed, as the tab words it'])
    expect(fieldsOf({ asked_words: 'sweep it', started_by: why('given') })).toMatchObject({ asked_words: ['sweep it'], started_by: ['deck.started_given{"when":""}'] })
  })

  it('names the tab that talks by the name of the tab, and writes nothing for one that is not listed or is on another machine', () => {
    const tabs = { ses_one: { id: 'ses_one', title: 'Sort the shelves' }, ses_fork: { id: 'ses_fork', title: 'Try it', parent_id: 'ses_one', child: false } }
    expect(fieldsOf({ counterpart_tab: 'ses_one' }, tabs).counterpart_tab).toEqual(['Sort the shelves'])
    expect(fieldsOf({ counterpart_tab: 'ses_fork' }, tabs).counterpart_tab).toEqual(['⑂ Try it'])
    expect(fieldsOf({ counterpart_tab: 'ses_gone' }, tabs).counterpart_tab).toEqual([])
    expect(fieldsOf({ counterpart_tab: 'ses_one', machine: 'other' }, tabs).counterpart_tab).toEqual([])
    expect(fieldsOf({ counterpart_tab: null }, tabs).counterpart_tab).toEqual([])
  })
})
