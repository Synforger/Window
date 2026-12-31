// @vitest-environment jsdom
//
// The conversation of a peer tab (a tab of another machine) is written to and forked like any other, but shows no VS Code
// place (= the editor is on this machine). The parts that read the backend are replaced; what is checked is which parts
// the panel mounts.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, cleanup } from '@testing-library/react'

const seen = { messageList: null }
const forked = vi.fn()

vi.mock('../../src/features/session-drawer/useSessions.js', async () => {
  const sessions = await import('../../src/state/sessions.js')
  return { useSessions: () => ({ sessions: sessions.getSnapshot().sessions, setActiveId: () => {}, forkSession: (...args) => forked(...args) }) }
})
vi.mock('../../src/features/session-drawer/useSessionsOverview.js', () => ({ useSessionsOverview: () => {} }))
vi.mock('../../src/features/session-drawer/useSessionActivity.js', () => ({ useSessionActivity: () => {} }))
vi.mock('../../src/features/session-drawer/useViewsWs.js', () => ({ useViewsWs: () => ({ sendStopIntent: () => {} }) }))
vi.mock('../../src/features/chat/useChatStorage.js', () => ({
  useChatStorage: () => ({ messages: {}, setMessages: () => {}, input: {}, setInput: () => {} }),
}))
vi.mock('../../src/features/chat/useAutoScroll.js', () => ({
  useAutoScroll: () => ({ scrollerDomRef: { current: null }, isAtBottomRef: { current: true }, showScrollBtn: false,
    hasNew: false, scrollToBottom: () => {}, onScroll: () => {} }),
}))
vi.mock('../../src/features/chat/useChatStream.js', () => ({
  useChatStream: () => ({ loading: {}, setLoading: () => {}, sendMessage: () => {}, fetchLatest: () => {}, optimisticRef: { current: {} } }),
}))
vi.mock('../../src/features/attachments/useAttachments.js', () => ({
  useAttachments: () => ({ attachments: {}, fileInputRef: { current: null }, handleFileSelect: () => {},
    removeAttachment: () => {}, clearAttachments: () => {} }),
}))
vi.mock('../../src/features/attachments/imageStore.js', () => ({ gcImages: () => Promise.resolve() }))
vi.mock('../../src/features/status-bar/useStatus.js', () => ({ useStatus: () => null }))
vi.mock('../../src/features/push-notify/useSessionBadges.js', () => ({
  useSessionBadges: () => ({ unreadCount: 0, onOverviewPayload: () => {} }),
}))
vi.mock('../../src/features/push-notify/badge.js', () => ({ setBadge: () => {} }))
vi.mock('../../src/features/tasks/ActivityBar.jsx', () => ({ default: () => null }))
vi.mock('../../src/features/status-bar/PromptStateBanner.jsx', () => ({ PromptStateBanner: () => null }))
vi.mock('../../src/features/chat/ChatInput.jsx', () => ({ default: () => <div data-testid="chat-input" /> }))
vi.mock('../../src/features/chat/MessageList.jsx', () => ({
  default: (props) => { seen.messageList = props; return null },
}))
vi.mock('../../src/features/chat/AttachmentsBar.jsx', () => ({ default: () => null }))
vi.mock('../../src/features/ide/IdePlaceChip.jsx', () => ({ default: () => <div data-testid="ide-place" /> }))
vi.mock('../../src/features/extensions/useExtensions.js', () => ({ usePageExtensionOpen: () => false }))
vi.mock('../../src/features/voice/index.js', () => ({ setVoiceSender: () => {}, adoptAppCall: () => {} }))
const opened = vi.fn()
vi.mock('../../src/features/file-preview/openPath.js', () => ({ openLinkedPath: (...args) => opened(...args) }))

import ChatPanel from '../../src/layout/ChatPanel.jsx'
import { setSessions } from '../../src/state/sessions.js'

const HERE = { id: 'ses_here', agent_id: 'agent_a', title: 'Desk', created_at: 2 }
const FAR = { id: 'ses_far', agent_id: 'agent_a', title: 'Far desk', created_at: 1, peer: 'home' }

beforeEach(() => { setSessions([HERE, FAR]); seen.messageList = null; opened.mockClear() })
afterEach(() => { cleanup(); setSessions([]) })

describe('ChatPanel of a peer tab', () => {
  it('keeps the input, attachments and fork, with no VS Code place', () => {
    const { queryByTestId } = render(<ChatPanel sid="ses_far" />)
    expect(queryByTestId('chat-input')).not.toBeNull()
    expect(document.querySelector('input[type="file"]')).not.toBeNull()
    expect(queryByTestId('ide-place')).toBeNull()
    seen.messageList.onFork('uuid-1')
    expect(forked).toHaveBeenCalledWith('ses_far', 'uuid-1')
  })

  it('keeps both for a tab of this machine', () => {
    const { queryByTestId } = render(<ChatPanel sid="ses_here" />)
    expect(queryByTestId('ide-place')).not.toBeNull()
    expect(typeof seen.messageList.onFork).toBe('function')
  })

  it('opens a path of a reply as a path of the tab shown', () => {
    render(<ChatPanel sid="ses_far" />)
    seen.messageList.onOpenFile('/home/me/notes.md')
    expect(opened).toHaveBeenCalledWith('/home/me/notes.md', { tabId: 'ses_far' })
  })
})
