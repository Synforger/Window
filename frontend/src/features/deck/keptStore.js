// Reads and writes the picture of Deck kept on this device: one record for each part, in an IndexedDB database of its own, so that it
// takes no room from what the conversations keep. The parts are kept as objects. A device that cannot keep one keeps nothing.
// Used by useKeptPicture.js.
//
//   DB: cpc_deck
//   ObjectStore: kept (key = part, value = { version, picture })

const DB_NAME = 'cpc_deck'
const DB_VERSION = 1
const STORE = 'kept'
// Moves when the shape of a kept part changes: a record of another shape is not read.
const KEPT_VERSION = 1

function openDB() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') {
      reject(new Error('IndexedDB unavailable'))
      return
    }
    const request = indexedDB.open(DB_NAME, DB_VERSION)
    request.onupgradeneeded = (event) => {
      const database = event.target.result
      if (!database.objectStoreNames.contains(STORE)) database.createObjectStore(STORE)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

/** Run one request on the store; `aborted` is called when its transaction is given up, which may be after the request succeeded. */
async function ask(mode, run, aborted) {
  const database = await openDB()
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(STORE, mode)
    transaction.onabort = () => {
      aborted?.()
      reject(transaction.error)
    }
    const request = run(transaction.objectStore(STORE))
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
    database.close?.()   // closes once the transaction is over
  })
}

/** The part kept on this device, or null when there is none that can be read. */
export async function loadKept(part) {
  try {
    const record = await ask('readonly', (store) => store.get(part))
    return record?.version === KEPT_VERSION ? record.picture : null
  } catch {
    return null
  }
}

// An older copy left behind a save that failed would be shown as the last one read, so it goes too.
function forget(part) {
  ask('readwrite', (store) => store.delete(part)).catch(() => {})
}

/** Keep `picture` as the part. Saves that overlap are written in the order they were asked for, so the last one stays. */
export async function saveKept(part, picture) {
  try {
    await ask('readwrite', (store) => store.put({ version: KEPT_VERSION, picture }, part), () => forget(part))
  } catch {
    forget(part)
  }
}
