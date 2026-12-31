// @vitest-environment jsdom
//
// The cards of a system row stack their parts in a column. Every row of the chat wraps, and a column that wraps sizes
// its parts by their longest unbroken line: the card then runs past the screen and cannot cut that line short.
import { describe, it, expect, afterEach, beforeAll } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, cleanup } from '@testing-library/react'
import { AttachmentCard, HookErrorCard, SystemNoteCard } from '../../../src/features/chat/SystemMessages.jsx'

beforeAll(() => {
  const style = document.createElement('style')
  style.textContent = readFileSync(resolve(import.meta.dirname, '../../../src/features/chat/MessageItem.css'), 'utf-8')
  document.head.append(style)
})
afterEach(cleanup)

const cards = [
  ['a wake-up', <SystemNoteCard msg={{ subtype: 'scheduled_task_fire', prompt: 'look at the deploy' }} />],
  ['a failed hook', <HookErrorCard msg={{ hookName: 'Stop', exitCode: 1, command: 'task check' }} />],
  ['an attached file', <AttachmentCard msg={{ subtype: 'file', attachment: { type: 'file', filename: 'a.txt' } }} />],
]

describe('a card that stacks its parts', () => {
  it.each(cards)('does not wrap its column: %s', (_, card) => {
    const { container } = render(card)
    const style = getComputedStyle(container.querySelector('.message'))
    expect([style.flexDirection, style.flexWrap]).toEqual(['column', 'nowrap'])
  })
})
