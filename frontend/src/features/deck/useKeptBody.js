// How much of an open sheet stays for the row itself while a talk grows above the field: its body is held at least as tall as down to the end of the next step, so a long talk
// stops short of it and slides in itself. The title and the state stand in the head, which never shrinks. On a screen too low for both, the field to write in comes first: the
// body gives way. Used by `SheetTalk.jsx`.

import { useLayoutEffect, useRef } from 'react'

// The most of the sheet the body is held to: past this a long next step (or what stands above it) would leave the talk no room to be read, so the body slides instead.
export const KEPT_SHARE_MAX = 0.45
// The least of the talk left to read, as `.deck-talk-list` of `Sheet.css` has it.
export const TALK_MIN_PX = 96
// The space left under the last line kept, so that it does not touch the edge.
const UNDER_PX = 8

/**
 * @param {{ upTo: number, sheet: number, room: number }} sizes `room` is what the sheet has left beside its head, the foot without the talk and the least of the talk
 * @returns {number} the least height of the body: down to `upTo` px of its content, never more than its share of the sheet nor than the room
 */
export const keptHeight = ({ upTo, sheet, room }) => Math.max(0, Math.round(Math.min(upTo + UNDER_PX, sheet * KEPT_SHARE_MAX, room)))

// All the foot holds but the talk. It is added up from its parts: a squeezed foot reports the height it was given, not the height they need.
function besideTalk(foot) {
  const style = getComputedStyle(foot)
  const px = (value) => parseFloat(value) || 0
  const parts = [...foot.children].filter((part) => !part.classList.contains('deck-talk-list'))
  return parts.reduce((sum, part) => sum + part.offsetHeight, 0) + px(style.paddingTop) + px(style.paddingBottom) + px(style.borderTopWidth) + px(style.rowGap) * (foot.children.length - 1)
}

/**
 * @param {boolean} hasTalk the body is held only while the foot holds a talk
 * @returns {{ current: HTMLElement | null }} the ref for the foot of the sheet, which stands right under its body
 */
export function useKeptBody(hasTalk) {
  const foot = useRef(null)
  useLayoutEffect(() => {
    const body = foot.current?.previousElementSibling
    if (!hasTalk || !body) return undefined
    const keep = () => {
      // a row with no next step keeps down to its way, the first line of the body
      const last = body.querySelector('[data-field="next_step"]') ?? body.querySelector('[data-testid="deck-sheet-path"]')
      const upTo = last ? last.getBoundingClientRect().bottom - body.getBoundingClientRect().top + body.scrollTop : 0
      const sheet = body.parentElement
      const head = body.getBoundingClientRect().top - sheet.getBoundingClientRect().top
      body.style.minHeight = `${keptHeight({ upTo, sheet: sheet.clientHeight, room: sheet.clientHeight - head - besideTalk(foot.current) - TALK_MIN_PX })}px`
    }
    keep()
    // the sheet changes with the window and the keyboard, its content with the zoom and a read of the row
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(keep)
    observer?.observe(body.parentElement)
    // the foot grows with what is said under the field
    observer?.observe(foot.current)
    if (body.firstElementChild) observer?.observe(body.firstElementChild)
    return () => {
      observer?.disconnect()
      body.style.minHeight = ''
    }
  }, [hasTalk])
  return foot
}
