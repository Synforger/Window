// One link card: the text of the link and its domain, as the reply wrote them. Used by LinkCards.jsx. The linked page is
// not read before the card is pressed: reading an address tells its site what an agent wrote in it.
import WebLink from '../WebLink.jsx'

export default function LinkCard({ card }) {
  return (
    <WebLink href={card.url} className="link-card" data-testid="link-card">
      <span className="link-card-text">
        {card.title && <span className="link-card-title">{card.title}</span>}
        <span className="link-card-domain">{card.domain}</span>
      </span>
    </WebLink>
  )
}
