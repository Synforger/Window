// The result of a done row: what can be done now (the first paragraph of the proof of done) and under it what the work made, drawn as the sheet of a row draws
// it. Used by `RunView.jsx`.

import RefLine from '../RefLine.jsx'
import { evidenceWrittenAt } from '../refs/writtenAt.js'
import SheetArtifacts from '../SheetArtifacts.jsx'
import { openRow } from '../sheetState.js'
import { useRecord } from '../useRecord.js'
import '../Sheet.css'

/** @param {{ item: object, t: Function, onClose: () => void }} props */
export default function RunResult({ item, t, onClose }) {
  const record = useRecord({ book: item.book, id: item.id }, item.updated_at)
  const first = (item.done_evidence ?? '').trim().split(/\n\s*\n/)[0]
  return (
    <div className="deck-run-result" data-testid="deck-run-result">
      <div className="deck-run-result-head">
        <b>{item.title}</b>
        <button type="button" className="deck-choice deck-run-small" onClick={() => openRow(item)} data-testid="deck-run-result-open">{t('deck.run_open')}</button>
        <button type="button" className="deck-choice deck-run-small" onClick={onClose} data-testid="deck-run-result-close">{t('common.close')}</button>
      </div>
      <p>{first ? <RefLine text={first} writtenAt={evidenceWrittenAt(item)} /> : t('deck.run_result_none')}</p>
      <SheetArtifacts item={item} record={record} t={t} />
    </div>
  )
}
