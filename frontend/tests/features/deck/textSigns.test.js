// A phone draws some signs as a colour picture although they were written as signs: the characters Unicode lists as emoji that a font draws as text by default (▶ ◀ ⏸ ⚠ ✔ ↕ and their like).
// Each one a screen of Deck shows says how it is to be drawn: U+FE0E after a sign, U+FE0F after a picture that was chosen as one.
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import en from '../../../src/i18n/en.json'
import ja from '../../../src/i18n/ja.json'

const DECK_DIR = resolve(import.meta.dirname, '../../../src/features/deck')
const UNSAID = /(?=\p{Emoji})(?!\p{Emoji_Presentation})[\u{2000}-\u{1FAFF}](?![\uFE0E\uFE0F])/gu

const character = (hex) => String.fromCodePoint(parseInt(hex, 16))
/** The text of a source file as a screen gets it: comments taken out, escapes (`\uXXXX` in a script, `\XXXX ` in a stylesheet) turned into their characters. */
function shownText(name) {
  const code = readFileSync(resolve(DECK_DIR, name), 'utf-8').replace(/\/\*[\s\S]*?\*\//g, '')
  if (name.endsWith('.css')) return code.replace(/\\([0-9A-Fa-f]{4,5}) ?/g, (_, hex) => character(hex))
  return code.replace(/^\s*\/\/.*$/gm, '').replace(/\\u\{?([0-9A-Fa-f]{4,5})\}?/g, (_, hex) => character(hex))
}
const unsaid = (where, text) => [...text.matchAll(UNSAID)].map(([sign]) => `${where}: U+${sign.codePointAt(0).toString(16).toUpperCase()}`)

describe('the signs of Deck say that they are text', () => {
  it('in the sources', () => {
    const names = readdirSync(DECK_DIR, { recursive: true }).filter((name) => /\.(js|jsx|css)$/.test(name))
    expect(names.flatMap((name) => unsaid(name, shownText(name)))).toEqual([])
  })

  it.each([['en', en], ['ja', ja]])('in the words of Deck (%s)', (_, words) => {
    expect(Object.entries(words).filter(([key]) => key.startsWith('deck.')).flatMap(([key, text]) => unsaid(key, text))).toEqual([])
  })
})
