import process from 'node:process'

import { defineConfig } from 'vitest/config'

import { slowestTestsPlugin } from './testing/slowestTests.js'

// アプリの vite.config.js は config 時に manifest.json を生成する副作用があるため、
// テストはそれを読まない独立 config にする。 全テストは node 環境で完結する
// (= DOM 依存は localStorage 等を in-memory スタブで差し替える方針)。
// A test that runs past TEST_TIMEOUT_MS fails instead of holding the whole run. The limit is three times the slowest
// test of a normal run: 1.43 s (snapshotRender's colors) on 2026-11-21. Measure again with the slowest tests every run
// prints (testing/slowestTests.js) when they change.
const TEST_TIMEOUT_MS = 5_000
// Node 25 and later turn the Web Storage API on by default: `localStorage` without `--localstorage-file` is undefined
// and every read of it (`typeof` too) prints an ExperimentalWarning, and `sessionStorage` is a real in-memory store.
// CI runs Node 24 (.github/actions/setup/action.yml), where neither exists and the tests stub the storage they use, so
// the workers of a newer Node run with Web Storage off: the tests run as they do in CI and print no warning.
const WEB_STORAGE_ON_BY_DEFAULT_FROM = 25
const NODE_MAJOR = Number(process.versions.node.split('.')[0])
const WORKER_ARGUMENTS = NODE_MAJOR >= WEB_STORAGE_ON_BY_DEFAULT_FROM ? ['--no-experimental-webstorage'] : []

// The API's address in the tests. Without one the source falls back to localhost:8765, where the backend in use listens on the machine of a person who
// runs the client: a request a test does not stub went there, and a run of the Deck screens kept it busy for a minute and more. Fetch refuses port 9
// ("bad port") before it opens a connection, so such a request fails at once, as it does in CI, where no backend runs.
const API_BASE_NO_REQUEST_REACHES = 'http://localhost:9'

export default defineConfig({
  plugins: [slowestTestsPlugin()],
  test: {
    environment: 'node',
    testTimeout: TEST_TIMEOUT_MS,
    execArgv: WORKER_ARGUMENTS,
    env: { VITE_API_BASE: API_BASE_NO_REQUEST_REACHES },
    include: ['tests/**/*.test.{js,jsx,ts}'],
  },
})
