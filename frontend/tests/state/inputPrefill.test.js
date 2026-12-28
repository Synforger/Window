// The sentence about a row stays paired with the row after the field took it, until a message that still begins with it is sent.
import { describe, it, expect } from 'vitest'
import { setPrefill, takeHeadedRow, takePrefill } from '../../src/state/inputPrefill.js'

const ROW = { book: 'personal', id: 3 }
const HEAD = "About the row 'Doors': "

const written = (sid, text, row) => {
  setPrefill(sid, text, row)
  return takePrefill(sid)
}

describe('the row of the sentence a field took', () => {
  it('is given once to a message that begins with the sentence, of that tab only', () => {
    expect(written('a', HEAD, ROW)).toBe(HEAD)
    expect(takeHeadedRow('b', `${HEAD}what is this`)).toBeNull()
    expect(takeHeadedRow('a', `${HEAD}what is this`)).toEqual(ROW)
    expect(takeHeadedRow('a', `${HEAD}and again`)).toBeNull()
  })

  it('stays while the messages sent do not begin with the sentence', () => {
    written('c', HEAD, ROW)
    expect(takeHeadedRow('c', 'another matter')).toBeNull()
    expect(takeHeadedRow('c', `more: ${HEAD}`)).toBeNull()
    expect(takeHeadedRow('c', HEAD.trim())).toEqual(ROW)
  })

  it('is each row\'s own when a second sentence came while the first is still typed', () => {
    written('d', HEAD, ROW)
    written('d', "About the row 'Other': ", { book: 'personal', id: 9 })
    expect(takeHeadedRow('d', `${HEAD}still the first`)).toEqual(ROW)
  })

  it('is none for a sentence that names no row, also one that replaced a sentence about a row before the field took it', () => {
    setPrefill('e', HEAD, ROW)
    setPrefill('e', "About the proposal 'map': ")
    takePrefill('e')
    expect(takeHeadedRow('e', "About the proposal 'map': yes")).toBeNull()
    expect(takeHeadedRow('e', `${HEAD}no`)).toBeNull()
  })
})
