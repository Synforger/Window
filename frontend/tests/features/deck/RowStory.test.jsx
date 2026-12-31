// @vitest-environment jsdom
//
// The story at the top of the sheet of a row: what the work is for, why the row was made, what happened and was decided (three open, the rest folded), how it
// stands now and what is asked of the operator, each only when the row holds it.
import { describe, it, expect, afterEach } from 'vitest'
import { render, cleanup, screen } from '@testing-library/react'
import RowStory from '../../../src/features/deck/RowStory.jsx'
import { storyOf } from '../../../src/features/deck/rowStory.js'

const t = (key, values) => (values ? `${key} ${Object.values(values).join(' ')}` : key)
const item = (fields) => ({ id: 2, book: 'personal', level: 'task', title: 'Make the key', why: {}, ...fields })
const parts = () => screen.queryAllByTestId('deck-story-part').map((node) => node.dataset.part)
const entry = (day, what, decided = null) => ({ at: `2026-12-${day}T10:00:00+09:00`, what, decided })
const draw = (row, entries = []) => render(<RowStory item={row} story={storyOf(row, { entries, links: [], byId: new Map(), t })} t={t} />)

afterEach(cleanup)

describe('the story of a row', () => {
  it('is nothing for a row that holds nothing to tell', () => {
    draw(item({}))
    expect(screen.queryByTestId('deck-story')).toBeNull()
  })

  it('reads from what the work is for down to what the operator has to do, a heading for each part that holds something', () => {
    draw(item({
      why: { purpose: 'So that the phone gets the notices' }, asked_words: 'make the key again', now_line: { kind: 'now_state', text: 'The old key is in use' },
      turn_kind: 'do', done_condition: 'A notice arrives',
    }), [entry('20', 'Made a draft', 'Keep one key')])
    expect(parts()).toEqual(['purpose', 'made', 'happened', 'now', 'wanted'])
    expect(screen.getByTestId('deck-story').textContent).toContain('deck.story_asked make the key again')
    expect(screen.getByTestId('deck-story').textContent).toContain('deck.do_done_when A notice arrives')
  })

  it('keeps the three newest entries open and folds the rest', () => {
    draw(item({}), [entry('20', 'one'), entry('23', 'four'), entry('21', 'two'), entry('22', 'three', 'go on')])
    const lines = screen.getAllByTestId('deck-story-entry').map((node) => node.querySelector('span').textContent)
    expect(lines).toEqual(['four', 'deck.story_decided go on', 'three', 'two', 'one'])
    expect(screen.getByTestId('deck-story-more').querySelectorAll('[data-testid="deck-story-entry"]')).toHaveLength(2)
  })

  it('says why the row was made by the row that needs it when no words asked for it, else by where it came from', () => {
    const byId = new Map([[7, { id: 7, title: 'Ship the app' }]])
    const links = [{ kind: 'depends', item_id: 7, other_id: 2 }]
    expect(storyOf(item({}), { entries: [], links, byId, t }).madeFor.text).toBe('deck.story_needed_by Ship the app')
    expect(storyOf(item({ why: { origin: 'https://example.test/thread' } }), { entries: [], links: [], byId, t }).madeFor.href).toBe('https://example.test/thread')
  })

  it('says what is asked for a question, with the recommendation', () => {
    const story = storyOf(item({ turn_kind: 'question', wait_condition: 'Which key?', recommendation: 'A new one' }), { entries: [], links: [], byId: new Map(), t })
    expect(story.wanted).toEqual({ kind: 'question', lines: ['Which key?', 'deck.turn_sum_recommendation A new one'] })
  })
})
