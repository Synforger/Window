// The lines a refused decision says, held to the cases the backend is held to (`refusedLines.json`, `backend/tests/deck/test_refused_lines.py`): the backend tells the tab that put a
// proposal forward the same words the screen showed.
import { describe, it, expect } from 'vitest'
import ja from '../../../src/i18n/ja.json'
import { refusedEntries, refusedLine } from '../../../src/features/deck/refusedRows.js'
import CASES from './refusedLines.json'

const t = (key, vars) => (ja[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => (vars && name in vars ? String(vars[name]) : `{${name}}`))

describe('the lines of a refused decision', () => {
  it.each(CASES)('says each refused row in the words of the screen (%#)', ({ rows, titles, lines }) => {
    const refused = refusedEntries({ code: 'deck_refused', rows }, t)
    expect(refused.map((one) => refusedLine(one, (item) => titles[item], t))).toEqual(lines)
  })
})
