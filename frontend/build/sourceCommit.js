// Tells the screen when the commit it is built from was made (`__SOURCE_COMMIT_AT__`, epoch seconds): the settings
// screen shows it as the version that is running. vite.config.js installs it. Outside a git checkout the value is null.
import { execFileSync } from 'node:child_process'

export function sourceCommitAt(dir) {
  try {
    const out = execFileSync('git', ['-C', dir, 'log', '-1', '--format=%ct'], {
      encoding: 'utf-8', stdio: ['ignore', 'pipe', 'ignore'],
    }).trim()
    return out ? Number(out) : null
  } catch {
    return null
  }
}

export function sourceCommitPlugin(dir) {
  return {
    name: 'source-commit',
    config: () => ({ define: { __SOURCE_COMMIT_AT__: JSON.stringify(sourceCommitAt(dir)) } }),
  }
}
