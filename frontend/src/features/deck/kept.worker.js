// Packs and unpacks the kept picture of Deck off the main thread: packing the rows of a big book takes seconds on a phone.
// Takes `{ id, value }` and answers `{ id, packed }`, or takes `{ id, packed }` and answers `{ id, value }` (null when it cannot be read).

import LZString from 'lz-string'

self.onmessage = ({ data }) => {
  const { id, value, packed } = data || {}
  if (typeof packed !== 'string') {
    self.postMessage({ id, packed: LZString.compressToUTF16(JSON.stringify(value)) })
    return
  }
  let read = null
  try { read = JSON.parse(LZString.decompressFromUTF16(packed)) } catch { /* a broken copy is no copy */ }
  self.postMessage({ id, value: read })
}
