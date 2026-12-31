// The story of a row at the top of its sheet, in plain sentences from the top down (`rowStory.js`): what the work is for, why the row was made, what has
// happened and been decided (the newest open, the rest folded), how it stands now and what the operator is asked or has to do. The same part for a question,
// a thing the operator does and a plain task; a part with nothing in it has no heading. Used by `ItemSheet.jsx`.

import RefLine from './RefLine.jsx'
import { STORY_ENTRIES_SHOWN } from './rowStory.js'

function Part({ name, title, children }) {
  return (
    <div className="deck-story-part" data-testid="deck-story-part" data-part={name}>
      <h3>{title}</h3>
      {children}
    </div>
  )
}

function Entries({ entries }) {
  return (
    <ul className="deck-story-entries">
      {entries.map((entry, at) => (
        <li key={at} data-testid="deck-story-entry"><time>{entry.at}</time><span><RefLine text={entry.text} writtenAt={entry.writtenAt} /></span></li>
      ))}
    </ul>
  )
}

/** @param {{ item: object, story: ReturnType<typeof import('./rowStory.js').storyOf>, t: Function }} props `story` is what `storyOf` told of the row */
export default function RowStory({ item, story, t }) {
  const { purpose, madeFor, happened, now, wanted } = story
  const folded = happened.slice(STORY_ENTRIES_SHOWN)
  if (!purpose && !madeFor && happened.length === 0 && !now && !wanted) return null
  return (
    <section className="deck-story" aria-label={t('deck.story_title')} data-testid="deck-story">
      {purpose && <Part name="purpose" title={t('deck.story_purpose')}><p><RefLine text={purpose} writtenAt={item.created_at} /></p></Part>}
      {madeFor && (
        <Part name="made" title={t('deck.story_made')}>
          <p>
            {madeFor.href
              ? <a href={madeFor.href} {...(madeFor.external ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>{madeFor.text}</a>
              : <RefLine text={madeFor.text} writtenAt={item.created_at} />}
          </p>
        </Part>
      )}
      {happened.length > 0 && (
        <Part name="happened" title={t('deck.story_happened')}>
          <Entries entries={happened.slice(0, STORY_ENTRIES_SHOWN)} />
          {folded.length > 0 && (
            <details className="deck-story-more" data-testid="deck-story-more">
              <summary>{t('deck.story_more', { count: folded.length })}</summary>
              <Entries entries={folded} />
            </details>
          )}
        </Part>
      )}
      {now && (
        <Part name="now" title={t(now.kind === 'next_step' ? 'deck.story_next' : 'deck.turn_f_now')}>
          <p><RefLine text={now.text} writtenAt={item.updated_at} /></p>
        </Part>
      )}
      {wanted && (
        <Part name="wanted" title={t(wanted.kind === 'do' ? 'deck.story_do' : 'deck.story_asks')}>
          {wanted.lines.map((line, at) => <p key={at}><RefLine text={line} writtenAt={item.updated_at} /></p>)}
        </Part>
      )}
    </section>
  )
}
