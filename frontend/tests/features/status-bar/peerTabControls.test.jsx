// @vitest-environment jsdom
//
// The buttons around the conversation of a peer tab (a tab of another machine) are those of any tab: the terminal screen,
// ending the session and the memo among them. No call window or call is offered for one; its replies are read aloud when
// this machine can voice them. The line above the conversation says when its machine does not answer, and a refused answer to a window says why.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup, fireEvent, act } from '@testing-library/react'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args), apiUrl: (path) => path }))
vi.mock('../../../src/transport/http.ts', () => ({ apiFetch: (...args) => apiFetch(...args) }))
vi.mock('../../../src/transport/select.ts', () => ({
  overviewSse: { subscribe: () => () => {} }, statusSse: { subscribe: () => () => {} },
}))
vi.mock('../../../src/features/voice/voice.js', async (importOriginal) => ({
  ...await importOriginal(), hasAppCall: () => true,
}))
vi.mock('../../../src/features/extensions/ExtensionMenu.jsx', () => ({ default: () => null }))
vi.mock('../../../src/features/deck/DeckButton.jsx', () => ({ default: () => null }))

import MoreMenu from '../../../src/features/status-bar/MoreMenu.jsx'
import Topbar from '../../../src/features/topbar/Topbar.jsx'
import VoiceButtons from '../../../src/features/voice/VoiceButtons.jsx'
import TabWakingNote from '../../../src/features/deck/TabWakingNote.jsx'
import TaskNotification from '../../../src/features/tasks/TaskNotification.jsx'
import { answerWindow } from '../../../src/features/permission-window/answerWindow.js'
import { sendRawKey } from '../../../src/features/status-bar/PromptReplyControls.jsx'
import { ReplyTabContext } from '../../../src/features/chat/writtenPath.js'
import { refreshVoiceAvailable } from '../../../src/features/voice/voice.js'
import { setSessions, setActiveId, patchSession } from '../../../src/state/sessions.js'
import { getSnapshot } from '../../../src/state/ui.js'
import { setLang } from '../../../src/state/locale.js'
import { tRaw } from '../../../src/i18n/t.js'

const HERE = { id: 'ses_here', agent_id: 'agent_a', title: 'Desk', created_at: 2 }
const FAR = { id: 'ses_far', agent_id: 'agent_a', title: 'Far desk', created_at: 1, peer: 'company' }

beforeEach(() => {
  apiFetch.mockReset()
  apiFetch.mockResolvedValue({ ok: true, json: async () => ({}) })
  vi.stubGlobal('alert', vi.fn())
  setSessions([HERE, FAR])
  setLang('en')
})
afterEach(() => { cleanup(); setSessions([]); vi.unstubAllGlobals() })

const show = (sid) => { setActiveId(sid) }

describe('the ⋯ menu of a peer tab', () => {
  const entries = (sid) => {
    show(sid)
    const view = render(<MoreMenu />)
    fireEvent.click(view.getByTestId('more-menu-toggle'))
    return view
  }

  it.each(['more-menu-call-picture'])('has no %s', (id) => {
    expect(entries('ses_far').queryByTestId(id)).toBeNull()
    cleanup()
    expect(entries('ses_here').queryByTestId(id)).not.toBeNull()
  })

  it('opens the file tree of its own machine', () => {
    fireEvent.click(entries('ses_far').getByTestId('more-menu-file-tree'))
    expect([getSnapshot().overlays.treeOpen, getSnapshot().overlays.treeTab]).toEqual(['~', 'ses_far'])
    cleanup()
    fireEvent.click(entries('ses_here').getByTestId('more-menu-file-tree'))
    expect([getSnapshot().overlays.treeOpen, getSnapshot().overlays.treeTab]).toEqual(['~', null])
  })

  it('has attaching, the file tree, the terminal screen, reading the conversation again and ending the session', () => {
    const view = entries('ses_far')
    for (const id of ['more-menu-file-attach', 'more-menu-file-tree', 'view-toggle', 'refetch-chat', 'more-menu-end-session']) {
      expect(view.queryByTestId(id)).not.toBeNull()
    }
  })
})

describe('the title bar over a peer tab', () => {
  it('has the memo button of any tab', () => {
    show('ses_far')
    expect(render(<Topbar />).queryByTestId('notes-open-button')).not.toBeNull()
  })
})

describe('the voice buttons of a peer tab', () => {
  it.each([[true, 'off', 'the reply read aloud'], [false, 'unavailable', 'no reply read aloud']])(
    'have the microphone that types, and with speaks %s a speaker button that is %s: %s', async (speaks, state) => {
      apiFetch.mockResolvedValue({ ok: true, json: async () => ({ enabled: true, speaks, listen: true, marks: [] }) })
      await act(() => refreshVoiceAvailable('ses_far'))
      const far = render(<VoiceButtons sid="ses_far" />)
      expect(far.getByTestId('chat-mic-button').title).toBe(tRaw('chat.mic_muted_input'))
      expect(far.getByTestId('chat-voice-button').dataset.state).toBe(state)
    })
})

describe('the line above the conversation', () => {
  it('says the machine of a peer tab does not answer, only while it does not', () => {
    show('ses_far')
    const view = render(<TabWakingNote />)
    expect(view.queryByTestId('tab-unreachable-note')).toBeNull()
    act(() => patchSession('ses_far', { unreachable: true }))
    expect(view.getByTestId('tab-unreachable-note').textContent).toBe('Not reachable')
    act(() => patchSession('ses_far', { unreachable: false }))
    expect(view.queryByTestId('tab-unreachable-note')).toBeNull()
  })
})

describe('what a reply of a peer tab offers', () => {
  it('opens the output of a background task, read from that machine', async () => {
    apiFetch.mockResolvedValue({ ok: true, json: async () => ({ content: 'raw task output' }) })
    const msg = { summary: 'Background command "x" completed', outputFile: '/tmp/x.output', exitCode: 0 }
    const open = (sid) => {
      const view = render(<ReplyTabContext.Provider value={sid}><TaskNotification msg={msg} /></ReplyTabContext.Provider>)
      fireEvent.click(view.container.querySelector('button.task-note-head'))
      return view
    }
    await open('ses_far').findByText('raw task output')
    cleanup()
    await open('ses_here').findByText('raw task output')
    expect(apiFetch.mock.calls.map(([path]) => path)).toEqual([
      '/task-output?path=%2Ftmp%2Fx.output&session_id=ses_far', '/task-output?path=%2Ftmp%2Fx.output',
    ])
  })
})

describe('an answer the peer did not take', () => {
  const refuse = (status, code) => {
    const answer = { ok: false, status, json: async () => ({ detail: { code } }) }
    apiFetch.mockResolvedValue({ ...answer, clone: () => answer })
  }

  it('to a permission window says why', async () => {
    refuse(503, 'peer_tab_unreachable')
    const onRefusal = vi.fn()
    expect(await answerWindow('ses_far', 1, 'allow', { onRefusal })).toBe('refused')
    expect(onRefusal).toHaveBeenCalledWith('Cannot reach the company machine. Nothing was delivered')
  })

  it('to a prompt of the terminal says why', async () => {
    refuse(504, 'peer_tab_unconfirmed')
    await sendRawKey('ses_far', '1', false)
    expect(globalThis.alert).toHaveBeenCalledWith('No answer from the company machine. Check whether it arrived')
  })
})
