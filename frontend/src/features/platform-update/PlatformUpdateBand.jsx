// The band of the platform's update: while a tool is not brought up to date for too long, one line under the load band
// names the one behind the longest, why and for how long, and how many others there are; a tap opens one line for each
// tool below it and a second tap folds them (the open state is not kept). It has no close button: it goes by itself once
// the update catches up.

import { useId, useState } from 'react'
import { useT } from '../../i18n/t.js'
import { useFrontRead } from '../../_common/useFrontPoll.js'
import { platformUpdateBand } from './platformUpdateView.js'
import '../../_common/FoldingBand.css'
import './PlatformUpdateBand.css'

const ICON = '⚠'

function ageText(t, age) {
  return age ? t(`platform_update.age_${age.unit}`, { count: age.count }) : '?'
}

/** The band for one answer of `GET /platform-update` read at `readAt` (null while no tool is named). */
export function PlatformUpdateBandView({ answer, readAt }) {
  const t = useT()
  const [isOpen, setIsOpen] = useState(false)
  const listId = useId()
  const band = platformUpdateBand(answer, readAt)
  if (!band) return null
  const [first, ...others] = band.tools
  const reason = (tool) => t(`platform_update.why.${tool.why}`)
  return (
    <div className="fold-band platform-update" data-testid="platform-update-band">
      <button type="button" className="fold-band-row fold-band-toggle" aria-expanded={isOpen} aria-controls={listId}
        onClick={() => setIsOpen((wasOpen) => !wasOpen)}>
        <span className="fold-band-icon" aria-hidden="true">{ICON}</span>
        <span className="fold-band-text">
          {t('platform_update.title', { repo: first.repo, reason: reason(first) })}
        </span>
        {/* Outside the cut text: on a phone how long and how many others stay in sight */}
        <span className="fold-band-tail">{ageText(t, first.age)}</span>
        {others.length > 0 ? (
          <span className="fold-band-tail">{t('platform_update.others', { count: others.length })}</span>
        ) : null}
        <span className="fold-band-chevron" aria-hidden="true">{isOpen ? '▾' : '▸'}</span>
      </button>
      {isOpen ? (
        <div className="fold-band-detail" id={listId} data-testid="platform-update-tools">
          {band.tools.map((tool) => (
            <div key={tool.repo}>
              {t('platform_update.tool', { repo: tool.repo, reason: reason(tool), age: ageText(t, tool.age), runs: tool.runs })}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

export default function PlatformUpdateBand() {
  const { answer, readAt } = useFrontRead('/platform-update')
  return <PlatformUpdateBandView answer={answer} readAt={readAt} />
}
