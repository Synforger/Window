// The words the operator sent about a row that are not known to have reached a tab, at the top of "your turn" whatever group is shown: the row (its title opens its sheet), the
// words whole, and why with "send again" and "delete" (`TalkUnsent.jsx`). Used by `YourTurn.jsx`.

import { clockOfTime, dayOfTime } from './doneDay.js'
import { openRowSheet } from './sheetState.js'
import TalkUnsent from './TalkUnsent.jsx'
import { rowPrefill } from './talkPrefill.js'
import { useGoToConversation } from './useGoToConversation.js'
import { readYourTurn } from './yourTurnReader.js'
import './Unsent.css'

// A book the other machine keeps has no revision here to move, so everything is read again.
const readAgain = () => { readYourTurn({ all: true }) }

function UnsentLine({ line, t }) {
  const { book, id, title } = line.item
  const { go, opening } = useGoToConversation(null, { book, id }, null, rowPrefill({ title }, t))
  return (
    <li data-testid="deck-unsent-line" data-book={book} data-item={id}>
      <button type="button" className="deck-unsent-title" onClick={() => openRowSheet(book, id)} data-testid="deck-unsent-title">{title}</button>
      <span className="deck-talk-meta">{[line.tab_name, `${dayOfTime(line.sent_at)} ${clockOfTime(line.sent_at)}`.trim()].filter(Boolean).join(' · ')}</span>
      <p className="deck-unsent-words" data-testid="deck-unsent-words">{line.words}</p>
      <TalkUnsent row={{ book, id }} talk={{ id: line.talk, state: line.state, reason: line.reason }} onGo={go} opening={opening} onResent={readAgain} t={t} />
    </li>
  )
}

/** @param {{ lines: import('./yourTurnData.js').Unsent[], t: Function }} props */
export default function UnsentWords({ lines, t }) {
  return (
    <section className="deck-unsent" data-testid="deck-unsent">
      <h3>{t('deck.unsent_heading', { count: lines.length })}</h3>
      <ul>
        {lines.map((line) => <UnsentLine key={`${line.item.book}:${line.talk}`} line={line} t={t} />)}
      </ul>
    </section>
  )
}
