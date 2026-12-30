// path をタップした時の開き先 (= チャット・メモ・ファイルの木・お気に入りの全部の入口で同じ)。
// HTML (= .html / .htm) だけが client の外のブラウザで開く (= スクリプトが動く形。 backend の /file/open が、 隣の画像ごと
// sandbox を掛けて配る。 設定の page_origin の folder の物は、 sandbox の無い別の port へ回す)。 どのブラウザへ渡すかは
// _common/externalBrowser.js (= Mac・PC は新しいタブ、 iPhone の app とホーム画面の PWA は OS へ渡す)。
// folder は木、 それ以外 (= Markdown・画像・資料の pdf・Office・tif) は client の中のプレビュー。 資料はプレビューの
// 枠の中で、 backend が頁の画像にして返した頁を見せる。
//
// Links written in the chat and the memo go through `openLinkedPath`: on a computer every path but Markdown and HTML
// opens on the machine the backend runs on, as a double click in Finder would (= a folder in Finder, a file in its
// default application). Markdown stays in the preview and HTML in the browser as above, unless they are in a handover
// folder, whose files are shown selected in Finder whatever their type. A screen on another machine than the backend's
// is told that nothing was opened, and shows the path itself. An iPhone or iPad keeps all of the above, since its
// operator may not be near that machine. The file tree and the favorites stay in the client, which is where they browse.
//
// A path in the reply of a peer tab (= a tab of another machine) names a file of that machine: it is read into the
// preview here, never opened by an OS. A folder, an HTML page and a document are opened on that machine's own screen,
// so the screen only says so.
import { openPeerPreview, setOverlay } from '../../state/ui.js'
import { apiFetch, apiUrl } from '../../_common/api.js'
import { peerName, peerOfTab } from '../../_common/peerTab.js'
import { tRaw } from '../../i18n/t.js'
import { openInBrowser } from '../../_common/externalBrowser.js'
import { isMobileSafari } from '../push-notify/push.js'
import { isInHandoverFolder } from './handoverFolder.js'

const HTML_RE = /\.html?$/i
// backend の資料の口が頁にして返す拡張子 (= `backend/documents/convert.py` の PDF / OFFICE / TIFF と同じ)
const DOCUMENT_RE = /\.(pdf|pptx|xlsx|docx|tiff?)$/i

export function isHtmlPath(path) {
  return HTML_RE.test(path)
}

// プレビューの枠が iframe の頁として見せる path (= HTML と資料。 資料は backend が頁の画像の頁にして返す)
export function isPagePath(path) {
  return HTML_RE.test(path) || DOCUMENT_RE.test(path)
}

// onLeave = 木かプレビューへ移る直前に呼ぶ (= メモのように、 同じ場所に重なる物を畳む)。 外のブラウザで開く時は呼ばない。
export function openPath(path, { onLeave } = {}) {
  if (isHtmlPath(path)) {
    openInBrowser(apiUrl(`/file/open?path=${encodeURIComponent(path)}`))
    return
  }
  onLeave?.()
  if (path.endsWith('/')) setOverlay('treeOpen', path)
  else setOverlay('previewPath', path)
}

const MARKDOWN_RE = /\.(md|markdown)$/i

function openPeerPath(path, { peer, tabId, onLeave }) {
  if (path.endsWith('/') || isPagePath(path)) {
    globalThis.alert?.(tRaw('peer.open_on_peer', { peer: peerName(peer) }))
    return
  }
  onLeave?.()
  openPeerPreview(path, tabId)
}

async function openWithOs(path) {
  try {
    const response = await apiFetch('/file/os-open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    })
    return response.ok && (await response.json()).opened === true
  } catch {
    return false
  }
}

// The backend decides how its OS opens a path (= a folder written without the last `/`, a file that would run
// something), so it is asked first. HTML and Markdown outside a handover folder are decided here: a browser opens a new
// tab only within the tap. For the same reason HTML the backend was asked about and did not open goes to the preview,
// which also offers to save it. `tabId` is the tab whose reply the path was pressed in (none for the memo and Deck).
export async function openLinkedPath(path, { onLeave, tabId } = {}) {
  const peer = peerOfTab(tabId)
  if (peer !== null) {
    openPeerPath(path, { peer, tabId, onLeave })
    return
  }
  const isShownByClient = (isHtmlPath(path) || MARKDOWN_RE.test(path)) && !isInHandoverFolder(path)
  if (isShownByClient || isMobileSafari()) {
    openPath(path, { onLeave })
    return
  }
  if (await openWithOs(path)) return
  if (isHtmlPath(path)) {
    onLeave?.()
    setOverlay('previewPath', path)
    return
  }
  openPath(path, { onLeave })
}
