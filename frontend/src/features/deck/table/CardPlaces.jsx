// The rows a card names as words, not as boxes: the ones its row is a part of, at the head of the line under its title, and the places of a column of a kind above the row (`KindCells.jsx`). Each is pressed to open
// its page, and several stand in the order the face chose for the places. Used by `CardCells.jsx`, `../RowCells.jsx` and `KindCells.jsx`.

import { Fragment } from 'react'
import { useDisplay } from '../displayState.js'
import { openRowTarget } from './openRowTarget.js'
import { orderPlaces } from './placeOrder.js'

/** @param {{ places: object[], kind: string, testId: string, t: Function }} props `places` are rows of one `kind` (theme, milestone or project), `testId` names each word (all of them together by its plural); nothing is drawn for none */
export default function CardPlaces({ places, kind, testId, t }) {
  const { placeOrder } = useDisplay()
  if (places.length === 0) return null
  return (
    <span className="deck-card-places" data-testid={`${testId}s`}>
      {orderPlaces(places, placeOrder[kind]).map((place, at) => (
        <Fragment key={place.id}>
          {at > 0 && t('deck.card_place_join')}
          <button type="button" className="deck-card-place" title={place.title} onClick={() => openRowTarget(place)} data-testid={testId} data-row-id={place.id}>{place.title}</button>
        </Fragment>
      ))}
    </span>
  )
}
