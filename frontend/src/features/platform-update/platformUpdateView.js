// What the band of the platform's update shows, from the answer of `GET /platform-update`. A pure function: the time is
// handed in, and it reads no store and no network. Which tools are behind long enough to be named is the backend's
// judgement; here they are only put into words.

// The words of `why` the platform writes (`manifest/README.md`, "How long a repository has been behind"). Each has a
// sentence in i18n; a word made later is said as the general one
export const KNOWN_WHYS = [
  'fetch-failed', 'ci-red', 'ci-pending', 'ci-unknown', 'verify-failed', 'activate-failed', 'build-failed', 'step-failed',
  'local-changes', 'diverged', 'merge-refused', 'merge-conflict', 'off-branch', 'restart-waiting',
]
const UNKNOWN_WHY = 'unknown'

const MS_PER_MINUTE = 60_000
const MINUTES_PER_HOUR = 60
const HOURS_PER_DAY = 24

// How long ago, in the largest whole unit; null when the date cannot be read
function ageOf(ms) {
  if (!Number.isFinite(ms)) return null
  const minutes = Math.max(0, Math.floor(ms / MS_PER_MINUTE))
  if (minutes < MINUTES_PER_HOUR) return { unit: 'minutes', count: minutes }
  const hours = Math.floor(minutes / MINUTES_PER_HOUR)
  if (hours < HOURS_PER_DAY) return { unit: 'hours', count: hours }
  return { unit: 'days', count: Math.floor(hours / HOURS_PER_DAY) }
}

function toolOf(entry, nowMs) {
  return {
    repo: entry.repo,
    why: KNOWN_WHYS.includes(entry.why) ? entry.why : UNKNOWN_WHY,
    age: ageOf(nowMs - Date.parse(entry.since)),
    runs: entry.runs,
  }
}

/**
 * The band for an answer of `GET /platform-update`, or null when no tool is named.
 * The band: { tools: [{ repo, why, age: { unit, count } | null, runs }] }, in the answer's order (the longest behind
 * first), so the closed line names the first one.
 */
export function platformUpdateBand(answer, nowMs) {
  const stalled = Array.isArray(answer?.stalled) ? answer.stalled : []
  if (stalled.length === 0) return null
  return { tools: stalled.map((entry) => toolOf(entry, nowMs)) }
}
