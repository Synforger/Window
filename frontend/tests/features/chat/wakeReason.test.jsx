// @vitest-environment jsdom
//
// A turn that nobody typed says why it started, right above it: the card of a notice that started a turn stands there,
// live, when the tab is opened again and when the reader goes back, and its one line names the reason.
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { render, renderHook, cleanup } from '@testing-library/react'
import '../../../src/features/chat/index.js'
import '../../../src/features/tasks/index.js'
import MessageList from '../../../src/features/chat/MessageList.jsx'
import { processStreamEvent } from '../../../src/features/chat/processStreamEvent.js'
import { mergeOlder } from '../../../src/features/chat/olderHistory.js'
import { sortByTs } from '../../../src/features/chat/sortByTs.js'
import { useStreamBuffer } from '../../../src/features/chat/useStreamBuffer.js'
import { CLIENT_NOTICE_OPENING } from '../../../src/features/chat/agentMessage.js'
import { setLang } from '../../../src/state/locale.js'

beforeEach(() => setLang('ja'))
afterEach(cleanup)

// The messages the screen draws from `events`, on top of `held`, built by the path of the stream and the history.
function screenOf(events, held = []) {
  let state = { s: held }
  const setMessages = (update) => { state = typeof update === 'function' ? update(state) : update }
  const { result } = renderHook(() => useStreamBuffer({ setMessages }))
  const deps = { setMessages, ...result.current }
  for (const event of events) processStreamEvent(deps, 's', event)
  deps.cancelAndFlush('s')
  return state.s
}

// A short name for each message, in the order the screen shows them.
const shape = (messages) => sortByTs(messages).map((m) => (m.role === 'system' ? `card:${m.ts}` : `${m.uuid}`))

const reply = (uuid, ts, text = uuid) => ({ type: 'assistant', uuid, ts, pos: ts, message: { content: [{ type: 'text', text }] } })
const ended = { type: 'result', stop_reason: 'end_turn' }
const summary = 'Background command "画面の build をする" completed (exit code 0)'
const queued = (ts, over = {}) => ({ type: 'task_notification', uuid: 'task-notification-b1-0a', ts, pos: ts, taskId: 'b1', status: 'completed', summary, exitCode: 0, ...over })
const started = (ts, over = {}) => queued(ts, { startsTurn: true, ...over })

// The notice arrives while the reply before is being written, and starts the next one after it.
const before = [reply('m1', 100), queued(200)]
const after = [reply('m2', 300), ended, started(400), reply('m3', 500), ended]
const PLACED = ['m1', 'm2', 'card:400', 'm3']

describe('the card of a notice that started a turn', () => {
  it('stands once, right above that turn, as the rows arrive live', () => {
    expect(shape(screenOf([...before, ...after]))).toEqual(PLACED)
  })

  it('moves there when a tab opened again reads the rest of the record over what it had kept', () => {
    const kept = screenOf([...before, reply('m2', 300)])
    expect(shape(screenOf([queued(200), ...after], kept))).toEqual(PLACED)
  })

  it('stays as it is when the same rows are read again', () => {
    const once = screenOf([...before, ...after])
    expect(shape(screenOf([...before, ...after], once))).toEqual(PLACED)
  })

  it('stands there when the reader goes back over both of its rows', () => {
    const held = screenOf([reply('m9', 900), ended])
    const older = screenOf([...before, ...after])
    expect(shape(mergeOlder(held, older).messages)).toEqual([...PLACED, 'm9'])
  })

  it('stands there when the window read further back begins between its two rows', () => {
    const held = screenOf([started(400), reply('m3', 500), ended])
    const older = screenOf([...before, reply('m2', 300), ended])
    expect(shape(mergeOlder(held, older).messages)).toEqual(PLACED)
  })

  it('stands above each of its turns when a watch says the same words twice', () => {
    const again = [queued(600), started(700), reply('m4', 800), ended]
    const messages = screenOf([...before, ...after, ...again])
    expect(shape(messages)).toEqual([...PLACED, 'card:700', 'm4'])
    expect(shape(screenOf([...before, ...after, ...again], messages))).toEqual([...PLACED, 'card:700', 'm4'])
  })
})

let serial = 0
const row = (fields) => { serial += 1; return { id: `r${serial}`, ts: serial, ...fields } }
const card = (over = {}) => row({ role: 'system', kind: 'task', summary, exitCode: 0, startsTurn: true, ...over })
const answered = () => row({ role: 'agent', text: '始めます。', meta: { stop_reason: 'end_turn' } })
const typed = () => row({ role: 'user', text: '次はこれ' })
const list = (messages) => (
  <MessageList scrollerDomRef={{ current: null }} onScroll={() => {}} viewMode="chat" displayMessages={messages} onOpenFile={() => {}} />
)
const linesOf = (messages) => [...render(list(messages)).container.querySelectorAll('.task-note-label, .tool-system-note')].map((n) => n.textContent)

describe('the line that says why a turn started', () => {
  it.each([
    [summary, 0, '裏の命令が終わったので動きました: 画面の build をする'],
    ['Background command "試験を流す" failed with exit code 1', 1, '裏の命令が失敗したので動きました: 試験を流す'],
    ['Agent "差分を読む" finished', null, 'サブエージェントが終わったので動きました: 差分を読む'],
    ['Monitor event: "配備の赤"', null, '見張りの知らせで動きました: 配備の赤'],
    ['something new', null, '裏の仕事の知らせで動きました: something new'],
  ])('names the reason of %s', (text, exitCode, line) => {
    expect(linesOf([card({ summary: text, exitCode }), card(), answered()])[0]).toBe(line)
  })

  it('is not said of a notice that no turn answered, nor of one taken in the middle of a turn', () => {
    expect(linesOf([card(), typed(), answered()])).toEqual([summary])
    cleanup()
    expect(linesOf([card({ startsTurn: false }), answered()])).toEqual([summary])
  })

  it('names a wake-up by what it was set to do', () => {
    const wake = (prompt) => row({ role: 'system', kind: 'system_note', subtype: 'scheduled_task_fire', content: 'Running scheduled task', prompt })
    expect(linesOf([wake('配備の結果を見る\n赤なら直す'), wake(null), answered()]))
      .toEqual(['ℹ 時刻の目覚ましで動きました: 配備の結果を見る', 'ℹ 時刻の目覚ましで動きました'])
  })

  it('heads a notice of Deck with what it is about, in place of its envelope', () => {
    const text = `${CLIENT_NOTICE_OPENING}\n<deck-notice kind="answered" book="personal" item="12">\n答えが入りました\n</deck-notice>`
    const view = render(list([row({ role: 'user', text }), answered()]))
    expect(view.getByTestId('client-notice-label').textContent).toBe('Deck の知らせ: 問いに答えが入りました')
    expect(view.getByTestId('client-notice-body').textContent).not.toContain('deck-notice')
  })
})
