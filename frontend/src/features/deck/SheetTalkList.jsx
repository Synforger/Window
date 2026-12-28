// The talk of a row as a conversation: what the operator asked at the right, the last answer of the tab at the left (with the tab's name and the time), oldest first. It slides
// on its own and shows its foot when it opens; a reader who slid up is left there until a new line is sent. Used by `SheetTalk.jsx`.

import { useCallback, useEffect, useLayoutEffect, useRef } from 'react'
import MessageRenderer from '../chat/MessageRenderer.jsx'
import { openLinkedPath } from '../file-preview/openPath.js'
import { clockOfTime, dayOfTime } from './doneDay.js'

// How near to the foot counts as being at the foot, so that a few pixels of a bounce do not stop it from following.
const FOOT_SLACK_PX = 40

const openFile = (path) => { openLinkedPath(path) }
const stamp = (at) => `${dayOfTime(at)} ${clockOfTime(at)}`.trim()

function Answer({ talk, onGo, opening, t }) {
  const who = talk.tab_name || t('deck.talk_tab')
  return (
    <div className="deck-talk-theirs" data-testid="deck-talk-answer">
      <span className="deck-talk-meta">{talk.state === 'answered' ? `${who} · ${stamp(talk.replied_at)}` : who}</span>
      {talk.state === 'answered' && <div className="bubble deck-talk-reply"><MessageRenderer text={talk.reply ?? ''} onOpenFile={openFile} streaming={false} /></div>}
      {talk.state === 'waiting' && <p className="deck-talk-note" data-testid="deck-talk-waiting">{t('deck.talk_waiting')}</p>}
      {talk.state === 'elsewhere' && (
        <p className="deck-talk-note" data-testid="deck-talk-elsewhere">
          {t('deck.talk_elsewhere')}
          <button type="button" className="deck-choice" onClick={onGo ?? undefined} disabled={!onGo || opening} data-testid="deck-talk-go">{t('deck.sheet_talk_go')}</button>
        </p>
      )}
    </div>
  )
}

/** @param {{ talks: import('./talkApi.js').RowTalk[], onGo: (() => void) | null, opening: boolean, t: Function }} props `onGo` goes to the conversation of the row */
export default function SheetTalkList({ talks, onGo, opening, t }) {
  const list = useRef(null)
  const lines = useRef(null)
  const atFoot = useRef(true)
  const lastTop = useRef(0)
  const count = useRef(0)

  const toFoot = useCallback(() => {
    if (!atFoot.current || !list.current) return
    list.current.scrollTop = list.current.scrollHeight
    lastTop.current = list.current.scrollTop
  }, [])

  useLayoutEffect(() => {
    if (talks.length > count.current) atFoot.current = true
    count.current = talks.length
    toFoot()
  }, [talks, toFoot])

  // A picture that arrives, or the keyboard that makes the list shorter, moves the foot after the lines were drawn.
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(toFoot)
    observer.observe(list.current)
    observer.observe(lines.current)
    return () => observer.disconnect()
  }, [toFoot])

  // Only a move upwards stops the following: the list also grows away from its foot when it is made shorter, which no reader did.
  const follow = () => {
    const node = list.current
    if (node.scrollHeight - node.scrollTop - node.clientHeight < FOOT_SLACK_PX) atFoot.current = true
    else if (node.scrollTop < lastTop.current) atFoot.current = false
    lastTop.current = node.scrollTop
  }

  return (
    <div className="deck-talk-list" ref={list} onScroll={follow} data-testid="deck-talk-list">
      <ol ref={lines}>
        {talks.map((talk) => (
          <li key={talk.id} data-testid="deck-talk" data-state={talk.state}>
            <div className="deck-talk-mine">
              <span className="deck-talk-meta">{stamp(talk.sent_at)}</span>
              <p className="deck-talk-words" data-testid="deck-talk-words">{talk.words}</p>
            </div>
            <Answer talk={talk} onGo={onGo} opening={opening} t={t} />
          </li>
        ))}
      </ol>
    </div>
  )
}
