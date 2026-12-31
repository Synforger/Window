// What a row's work made, found in the sentences the row and its work done say: each pull request, commit, web address, file path and command once, in the order they are first written. A number whose
// repository the sentence does not say is not a deliverable here, and neither is one written before its repository was made again (both stay text, as in
// `refs/refReader.js`). No screen, no request. Used by `SheetArtifacts.jsx`.

import { readRefs } from './refs/refReader.js'
import { evidenceWrittenAt, rowWrittenAt } from './refs/writtenAt.js'

const ARTIFACT_KINDS = new Set(['pr', 'commit', 'url', 'path', 'command'])
const LOG_WORDS = ['what', 'decided', 'next', 'body']

/**
 * The sentences of a row that may name what the work made, each with when it was written: its proof of done, its deliverable, its next step and its
 * answer, and each part of each entry of its work done (`log`, `notes`).
 */
export function sentencesOf(item, record) {
  const own = [item.deliverable, item.next_step, item.answer].map((text) => ({ text, writtenAt: rowWrittenAt(item) }))
  const written = [...record.log, ...record.notes].flatMap((entry) => LOG_WORDS.map((word) => ({ text: entry[word], writtenAt: entry.at })))
  return [{ text: item.done_evidence, writtenAt: evidenceWrittenAt(item) }, ...own, ...written].filter(({ text }) => typeof text === 'string' && text !== '')
}

/** The words a deliverable is drawn as: a pull request with its repository (`Window #735`), a commit as its short hash, the rest as written. */
export function labelOf(part) {
  if (part.kind === 'pr' && part.slug) return `${part.slug.split('/').at(-1)} #${part.number}`
  return part.text
}

const keyOf = (part) => `${part.kind}:${part.url ?? part.path ?? part.text}`

/** @returns {ReturnType<typeof readRefs>} each deliverable the sentences (`sentencesOf`) name, once */
export function artifactsOf(sentences) {
  const found = new Map()
  for (const part of sentences.flatMap(({ text, writtenAt }) => readRefs(text, { writtenAt }))) {
    if (ARTIFACT_KINDS.has(part.kind) && !found.has(keyOf(part))) found.set(keyOf(part), part)
  }
  return [...found.values()]
}
