// TaskNotification (= `<task-notification>` harness event) の summary 文字列を type 別に分類する
// pure helper。 実 harness session 観測サンプル:
//   - Agent \"...\" finished                             → subagent
//   - Background command \"...\" completed (exit code N) → background bash
//   - Monitor event: \"...\"                             → monitor
//   - それ以外                                            → unknown (raw output 表示に fallback)
//
// 型に応じて card icon を変える。 判別は summary の先頭パターンだけ見るので
// 安定 (= 本文中に "Agent \"" が偶然登場しても命中しない、 命名スキーマは harness 固有)。

const AGENT_RE = /^Agent [\\]?"/
const BASH_RE = /^Background command [\\]?"/
// Monitor は 2 形式ある: 進行イベント `Monitor event: "..."` と終了通知 `Monitor "..." stream ended`。
// 後者を落とすと unknown 扱いでアイコンが ⚙ に化ける (= 2026-07-27 実 jsonl で観測)。
const MONITOR_RE = /^Monitor (event: )?[\\]?"/

/**
 * @param {string|null|undefined} summary
 * @returns {'agent' | 'bash' | 'monitor' | 'unknown'}
 */
export function classifyTaskNotification(summary) {
  if (typeof summary !== 'string' || !summary) return 'unknown'
  if (AGENT_RE.test(summary)) return 'agent'
  if (BASH_RE.test(summary)) return 'bash'
  if (MONITOR_RE.test(summary)) return 'monitor'
  return 'unknown'
}

const REASON_KEYS = {
  agent: 'task_note.woke_agent', bash: 'task_note.woke_command', monitor: 'task_note.woke_monitor',
  unknown: 'task_note.woke_other',
}
// The name a summary puts in quotes: `Background command "<name>" completed (exit code 0)`.
const NAMED_RE = /^(?:Agent|Background command|Monitor(?: event:)?) \\?"([\s\S]*?)\\?"(?=[^"]*$)/

/**
 * Why the notice started a turn, as the i18n key and the title of its one line.
 * @param {string|null|undefined} summary
 * @param {boolean} failed  the command ended with another exit code than 0
 * @returns {{ key: string, title: string }}
 */
export function wakeReason(summary, failed) {
  const type = classifyTaskNotification(summary)
  const key = type === 'bash' && failed ? 'task_note.woke_command_failed' : REASON_KEYS[type]
  return { key, title: NAMED_RE.exec(summary || '')?.[1] ?? (summary || '') }
}

/** icon: 型別に card 表示を切り分ける。 error 色は card 側で is-error 上書き。 */
export function iconForTaskType(type) {
  switch (type) {
    case 'agent': return '🤖'
    case 'bash': return '⚙'
    case 'monitor': return '👁'
    default: return '⚙'
  }
}
