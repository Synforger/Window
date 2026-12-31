// When a sentence of a row was written, as far as the row tells: `refReader.js` needs it to know whether a number in the sentence
// is of a repository that was made again since. No screen, no request. Used by `yourTurnRow.js`, `sheetFields.js`, `sheetArtifacts.js`,
// `pages/PageHead.jsx` and `run/RunResult.jsx`.

/** A sentence of a row other than its proof is read as written when the row was made. */
export const rowWrittenAt = (item) => item?.created_at || null

/** The proof is written when the row is done; a row that is not done has no later time to give than its making. */
export const evidenceWrittenAt = (item) => item?.done_at || rowWrittenAt(item)
