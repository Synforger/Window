// A web image written in a message: one line with its description and the name of its host, and the picture once that
// line is pressed. Used by MessageRenderer.jsx. Reading an address tells its site what the address holds, and the address
// is an agent's words: none is read before the operator asks for it.
import { useState } from 'react'
import { useT } from '../../../i18n/t.js'

// The addresses pressed while the screen lives: drawn again, a message keeps the pictures it showed.
const pressed = new Set()

// The host name in the address, empty when the address cannot be read.
function hostOf(url) {
  try { return new URL(url).hostname } catch { return '' }
}

/** `missing` is what stands in the place of a picture that cannot be read; `onOpen` opens the picture shown. */
export default function WebImage({ src, alt, missing, onOpen }) {
  const t = useT()
  const [isShown, setIsShown] = useState(() => pressed.has(src))
  const [hasFailed, setHasFailed] = useState(false)
  if (hasFailed) return missing
  const host = hostOf(src)
  if (!isShown && !pressed.has(src)) {
    const show = (event) => {
      // an image may stand inside a link, which this press does not open
      event.preventDefault()
      event.stopPropagation()
      pressed.add(src)
      setIsShown(true)
    }
    return (
      <button type="button" className="md-image-closed" data-testid="web-image-closed" onClick={show}>
        <span className="md-image-closed-name">🖼 {alt || t('markdown.image_missing')}</span>
        <span className="md-image-closed-host">{t('markdown.image_press', { host })}</span>
      </button>
    )
  }
  return (
    <span className="md-web-image">
      <img className="md-image" src={src} alt={alt} loading="lazy" referrerPolicy="no-referrer"
        onError={() => setHasFailed(true)} onClick={onOpen} />
      {host && <span className="md-image-domain">{host}</span>}
    </span>
  )
}
