// Which tabs of the list changed between asleep and awake, in being woken, or (a peer tab) in whether its machine
// answers, according to one overview snapshot.
//
// A tab whose claude was put to sleep (backend/sleep/) shows 💤 in the list. The list rows carry `asleep` from
// GET /sessions; the overview snapshot repeats it per tab when the backend sends it, so a list that is already on
// screen follows a tab going to sleep or waking up without being reloaded. `wake` (`waking` / `failed` / null) is said
// by the overview only. A tab the snapshot says nothing about keeps what its row says.

/** @param {Array<{id: string, asleep?: boolean}>} sessions the rows of the list
 *  @param {Record<string, {asleep?: boolean}>} payload one overview snapshot
 *  @returns {Array<[string, boolean]>} [tab id, asleep] for every tab whose state differs from its row */
export function asleepChanges(sessions, payload) {
  const changes = []
  for (const s of sessions) {
    const info = payload?.[s.id]
    if (!info || typeof info.asleep !== 'boolean') continue
    if (!!s.asleep !== info.asleep) changes.push([s.id, info.asleep])
  }
  return changes
}

/** @param {Array<{id: string, wake?: string|null}>} sessions the rows of the list
 *  @param {Record<string, {wake?: string|null}>} payload one overview snapshot
 *  @returns {Array<[string, string|null]>} [tab id, wake] for every tab whose wake differs from its row */
export function wakeChanges(sessions, payload) {
  const changes = []
  for (const s of sessions) {
    const info = payload?.[s.id]
    if (!info || !('wake' in info)) continue
    const wake = info.wake ?? null
    if ((s.wake ?? null) !== wake) changes.push([s.id, wake])
  }
  return changes
}

/** A peer tab (= a tab of another machine) says `unreachable` while its machine does not answer; only the overview says it.
 *  @param {Array<{id: string, unreachable?: boolean}>} sessions the rows of the list
 *  @param {Record<string, {unreachable?: boolean}>} payload one overview snapshot
 *  @returns {Array<[string, boolean]>} [tab id, unreachable] for every tab whose state differs from its row */
export function unreachableChanges(sessions, payload) {
  const changes = []
  for (const s of sessions) {
    const info = payload?.[s.id]
    if (!info || typeof info.unreachable !== 'boolean') continue
    if (!!s.unreachable !== info.unreachable) changes.push([s.id, info.unreachable])
  }
  return changes
}
