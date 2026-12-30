// @vitest-environment jsdom
//
// The buttons around the conversation of a peer tab (a tab of another machine) offer nothing it cannot do from here: no
// terminal, no end of the session, no call window, no memo, no reply read aloud and no call. The line above the
// conversation says when its machine does not answer, and a refused answer to a window says why.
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
import { setLang } from '../../../src/state/locale.js'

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

  it.each(['view-toggle', 'more-menu-call-picture', 'more-menu-end-session'])('has no %s', (id) => {
    expect(entries('ses_far').queryByTestId(id)).toBeNull()
    cleanup()
    expect(entries('ses_here').queryByTestId(id)).not.toBeNull()
  })

  it('keeps what is done on this screen: attaching, the file tree, reading the conversation again', () => {
    const view = entries('ses_far')
    for (const id of ['more-menu-file-attach', 'more-menu-file-tree', 'refetch-chat']) {
      expect(view.queryByTestId(id)).not.toBeNull()
    }
  })
})

describe('the title bar over a peer tab', () => {
  it('has no memo button', () => {
    show('ses_far')
    expect(render(<Topbar />).queryByTestId('notes-open-button')).toBeNull()
    cleanup()
    show('ses_here')
    expect(render(<Topbar />).queryByTestId('notes-open-button')).not.toBeNull()
  })
})

describe('the voice buttons of a peer tab', () => {
  it('have the microphone that types and no reply read aloud, whatever the answer says it speaks', async () => {
    apiFetch.mockResolvedValue({ ok: true, json: async () => ({ enabled: true, speaks: true, listen: true, marks: [] }) })
    await act(() => refreshVoiceAvailable('ses_far'))
    await act(() => refreshVoiceAvailable('ses_here'))
    const far = render(<VoiceButtons sid="ses_far" />)
    expect(far.queryByTestId('chat-mic-button')).not.toBeNull()
    expect(far.queryByTestId('chat-voice-button')).toBeNull()
    cleanup()
    expect(render(<VoiceButtons sid="ses_here" />).queryByTestId('chat-voice-button')).not.toBeNull()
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
  it('has no output of a background task to open, which is a file of the other machine', () => {
    const msg = { summary: 'Background command "x" completed', outputFile: '/tmp/x.output', exitCode: 0 }
    const open = (sid) => render(
      <ReplyTabContext.Provider value={sid}><TaskNotification msg={msg} /></ReplyTabContext.Provider>,
    ).container.querySelector('button.task-note-head')
    expect(open('ses_far').disabled).toBe(true)
    cleanup()
    expect(open('ses_here').disabled).toBe(false)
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
