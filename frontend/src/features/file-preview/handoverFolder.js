// Whether a path is written through a handover folder (= where an agent puts files for the operator). Only tells what to
// ask the backend, which judges by where the path really leads (`backend/routes/file_download.py`). Used by `openPath.js`
// (= what a tap opens) and `useFileDownload.js` (= the save button).

// The same name as the backend's (a test of the backend compares the two).
const HANDOVER_FOLDER = '渡す物'

export function isInHandoverFolder(path) {
  return path.normalize('NFC').split('/').slice(0, -1).includes(HANDOVER_FOLDER)
}
