import { describe, it, expect } from 'vitest'
import { artifactsOf, labelOf, sentencesOf } from '../../../src/features/deck/sheetArtifacts.js'

// A time after every repository of the table was made again, and one before the first of them was.
const NOW = '2026-12-30T00:00:00+00:00'
const OLD = '2026-12-20T00:00:00+00:00'
const written = (...texts) => texts.map((text) => ({ text, writtenAt: NOW }))

describe('the sentences that may name what the work made', () => {
  it('are the proof, the deliverable, the next step, the answer and each part of the work done, and none of the empty ones', () => {
    const item = { done_evidence: 'p', deliverable: null, next_step: 'n', answer: '', created_at: OLD, done_at: NOW }
    const record = { log: [{ at: 'first', what: 'w', decided: null, next: 'x', body: null }], notes: [{ at: 'second', what: null, decided: 'd', next: null, body: 'b' }] }
    expect(sentencesOf(item, record).map(({ text, writtenAt }) => [text, writtenAt])).toEqual(
      [['p', NOW], ['n', OLD], ['w', 'first'], ['x', 'first'], ['d', 'second'], ['b', 'second']])
  })
})

describe('what the work made', () => {
  it('is each pull request, commit, address, path and command once, in the order first written, and a number with no repository is none', () => {
    const found = artifactsOf(written('client #7 (abc1234) and `task check`', 'client #7 again, scripts/x.py and https://example.test/a, PR #9', '`task check`'))
    expect(found.map((part) => [part.kind, labelOf(part)])).toEqual([['pr', 'Window #7'], ['commit', 'abc1234'], ['command', 'task check'], ['path', 'scripts/x.py'], ['url', 'https://example.test/a']])
  })

  it('is none for sentences that name nothing', () => {
    expect(artifactsOf(written('plain words', 'a row personal#3'))).toEqual([])
  })

  it('leaves out a number and a commit written before their repository was made again, which open nothing of now', () => {
    const found = artifactsOf([{ text: 'client #735 (43e64e0)', writtenAt: OLD }, { text: 'client #3', writtenAt: NOW }])
    expect(found.map(labelOf)).toEqual(['Window #3'])
  })
})
