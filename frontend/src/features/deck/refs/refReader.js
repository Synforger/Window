// Reads a sentence of a book into the parts a screen draws: plain text, and the references in it that point at a
// deliverable (a pull request, a commit, a file path, a web address), a command to copy, and a row of a book. A pull
// request or a commit gets its repository from the word written before it (`client #735`, `型 #368 (43e64e0)`: the table
// of words is in `refRepos.js`), from a list it continues (`型 #397・#398`), or from the repository the caller names as
// the default; a number whose repository none of these decides stays plain text, so no link goes to a wrong repository.
// So does a number or a hash written before its repository was made again (`rebuilt` of the table), which is why the caller
// says when the sentence was written. No screen, no request. Used by `RefText.jsx` and `../sheetArtifacts.js`.

import refRepos from './refRepos.js'
import {
  findBackticks, findHashes, findOwnerPulls, findPaths, findPulls, findRows, findUrls, wholeRef,
} from './refFinders.js'
import { commitUrl, pullUrl } from './refUrls.js'

// What may not stand right before a repository word: a letter or digit (`myclient`), or a Han or Katakana character (`原型` is not `型`).
const NOT_A_WORD_BEFORE = /[A-Za-z0-9_-]|[\p{Script=Han}\p{Script=Katakana}]/u
// Between a repository word and its number: `番人の #375`, `client #735`.
const WORD_GAP = /の?\s*$/u
// Between two numbers of one list (`型 #397・#398`), and between a number and its commit (`#368 (43e64e0)`, `#368 = 790cc6e`).
const LIST_GAP = /^[・、,]\s?$/u
const COMMIT_GAP = /^[\s(（=＝:：の]*$/u

const sortedWords = new WeakMap()

/** The words that name a repository, longest first, as `[word, owner/repo]`: the table's words and the repositories' own names. */
function wordsOf(config) {
  if (!sortedWords.has(config)) {
    const names = Object.fromEntries(Object.keys(config.repos).map((name) => [name, name]))
    const entries = Object.entries({ ...names, ...config.words }).map(([word, name]) => [word.toLowerCase(), config.repos[name]])
    sortedWords.set(config, entries.sort((a, b) => b[0].length - a[0].length))
  }
  return sortedWords.get(config)
}

/** The `owner/repo` that the word written right before `index` names, or `null`. */
function repoWordBefore(text, index, config) {
  const head = text.slice(0, index).replace(WORD_GAP, '').toLowerCase()
  for (const [word, slug] of wordsOf(config)) {
    if (!head.endsWith(word)) continue
    const beforeIndex = head.length - word.length - 1
    if (beforeIndex < 0 || !NOT_A_WORD_BEFORE.test(head[beforeIndex])) return slug
  }
  return null
}

/** The first of the places that no accepted place overlaps, in the order given: a place found by an earlier finder wins. */
function acceptedPlaces(groups) {
  const accepted = []
  for (const place of groups.flat()) {
    if (accepted.every((other) => place.end <= other.start || place.start >= other.end)) accepted.push(place)
  }
  return accepted.sort((a, b) => a.start - b.start)
}

/** Every place of the text that may be a reference, before the repositories are decided. */
function placesOf(text, config) {
  const words = new Map(wordsOf(config))
  const backticks = findBackticks(text).map(({ start, end, inner }) => {
    const whole = wholeRef(inner)
    return whole ? { start, end, ...whole, text: inner.trim(), quoted: true } : { start, end, kind: 'command', text: inner }
  })
  const rows = findRows(text).map(({ start, end, name, id }) => (
    words.has(name) ? { start, end, kind: 'pr', number: id, slug: words.get(name), text: text.slice(start, end) }
      : { start, end, kind: 'row', book: name, id, text: text.slice(start, end) }
  ))
  return acceptedPlaces([
    backticks,
    findUrls(text).map(({ start, end, url }) => ({ start, end, kind: 'url', url, text: url })),
    findOwnerPulls(text).map(({ start, end, slug, number }) => ({ start, end, kind: 'pr', number, slug, text: text.slice(start, end) })),
    rows,
    findPulls(text).map(({ start, end, number }) => ({ start, end, kind: 'pr', number, text: text.slice(start, end) })),
    findHashes(text).map(({ start, end, hash }) => ({ start, end, kind: 'commit', hash, text: hash })),
    findPaths(text).map(({ start, end, path }) => ({ start, end, kind: 'path', path, text: path })),
  ])
}

/** The repository of a pull request or a commit at `place`, or `null` when nothing decides it. */
function repoOf(text, place, previous, config, defaultSlug) {
  const written = repoWordBefore(text, place.start, config)
  if (written) return written
  if (previous?.kind === 'pr' && previous.slug) {
    const gap = text.slice(previous.end, place.start)
    if (place.kind === 'pr' ? LIST_GAP.test(gap) : COMMIT_GAP.test(gap)) return previous.slug
  }
  return defaultSlug
}

/** Whether `slug` was made again after `writtenAt`. A time that is not known reads as before: text is better than a link to another pull request. */
function isFromBeforeRebuild(slug, writtenAt, config) {
  const name = Object.keys(config.rebuilt ?? {}).find((key) => config.repos[key]?.toLowerCase() === slug.toLowerCase())
  if (!name) return false
  return !(Date.parse(writtenAt) >= Date.parse(config.rebuilt[name]))
}

/** A span the book wrote in backticks that stays no link. */
const asCode = ({ start, end, text }) => ({ start, end, kind: 'code', text })

/** `{ kind: 'pr' | 'commit', ..., slug, url }` for a pull request or commit that points at something of now, and as plain text when it does not. */
function withRepository(text, places, config, { defaultRepo, writtenAt }) {
  const defaultSlug = defaultRepo ? (config.repos[defaultRepo] ?? (defaultRepo.includes('/') ? defaultRepo : null)) : null
  const decided = []
  for (const place of places) {
    if (place.kind !== 'pr' && place.kind !== 'commit') { decided.push(place); continue }
    const slug = place.slug ?? repoOf(text, place, decided.at(-1), config, defaultSlug)
    // One from before a rebuild stays in the list while the others are read, so that a number after it still takes its repository
    if (slug) decided.push({ ...place, slug, url: place.kind === 'pr' ? pullUrl(slug, place.number) : commitUrl(slug, place.hash), isGone: isFromBeforeRebuild(slug, writtenAt, config) })
    else if (place.quoted) decided.push(asCode(place))
  }
  return decided.flatMap(({ isGone, ...place }) => {
    if (!isGone) return [place]
    return place.quoted ? [asCode(place)] : []
  })
}

/**
 * The parts of a sentence, in order: `{ kind: 'text', text }` and the references `{ kind: 'pr' | 'commit' | 'path' | 'url' | 'command' | 'code' | 'row', text, ... }`
 * (`pr` and `commit` carry `slug` and `url`, `path` carries the path as written, `row` carries `book` and `id`). `defaultRepo` is the name of a
 * repository of the table (or an `owner/repo`) that a number with no repository of its own is read as; `writtenAt` is when the sentence
 * was written (ISO 8601).
 * @param {string} text
 * @param {{ config?: { words: Record<string, string>, repos: Record<string, string>, rebuilt?: Record<string, string> }, defaultRepo?: string | null, writtenAt?: string | null }} [options]
 */
export function readRefs(text, { config = refRepos, defaultRepo = null, writtenAt = null } = {}) {
  if (typeof text !== 'string' || text === '') return []
  const places = withRepository(text, placesOf(text, config), config, { defaultRepo, writtenAt })
  const parts = []
  let at = 0
  for (const place of places) {
    if (place.start > at) parts.push({ kind: 'text', text: text.slice(at, place.start) })
    const { start: _start, end, quoted: _quoted, ...part } = place
    parts.push(part)
    at = end
  }
  if (at < text.length) parts.push({ kind: 'text', text: text.slice(at) })
  return parts
}
