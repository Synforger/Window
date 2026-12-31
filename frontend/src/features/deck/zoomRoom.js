// How much height a screen of Deck has to draw itself whole in (what its "fit" button measures against). No request.

const num = (value) => parseFloat(value) || 0

/**
 * The height left in `view` (the element that scrolls) from where `box` starts down: the view's height less everything that stands over `box` in it (its padding, the bars of the seat and what a
 * screen says over its own drawing), the gap between the parts `box` lays out, and the padding under the view.
 */
export function roomUnder(view, box) {
  const over = box.getBoundingClientRect().top - view.getBoundingClientRect().top + view.scrollTop
  return view.clientHeight - over - num(getComputedStyle(box).rowGap) - num(getComputedStyle(view).paddingBottom)
}
