import { useState, useEffect, useCallback, useSyncExternalStore } from 'react'
import { favsRefusal, loadFavs, removeFav, subscribeFavs } from './favorites.js'
import { openFileOverlay, setOverlay } from '../../state/ui.js'
import { subscribe as subscribeSessions, getSnapshot as getSessionsSnapshot } from '../../state/sessions.js'
import { peerTabId } from '../../_common/peerTab.js'
import { useT } from '../../i18n/t.js'
import { openPath } from '../file-preview/openPath.js'
import { shortenHomePath } from '../../_common/homeFolder.js'
import './FileTreePanel.css'

// ⭐ ボタンから開くポップアップ。 ファイルツリーを経由せずお気に入りだけを縦並び表示し、
// タップで dir なら FileTreePanel に、 file なら FilePreviewModal に飛ばす。
//
// W2 Phase E1: OverlayHost 経由 render に対応するため props を全廃 (= props 自己解決契約)。
// onOpenFile / onOpenDir / onClose を全部 setOverlay 直呼出に切り替え (= 旧 AppShell 内 inline
// callback を本 component 内に移送、 onClose 経路は `setOverlay('favs', false)`)。
// 開いているタブが相手のタブ (= 別の機械のタブ) の時は、 その機械の一覧を出し、 選んだ物もその機械で開く。
export default function FavoritesQuickPicker() {
  const { activeId } = useSyncExternalStore(subscribeSessions, getSessionsSnapshot)
  const tabId = peerTabId(activeId)
  return <FavoritesQuickPickerBody key={tabId || ''} tabId={tabId} />
}

function FavoritesQuickPickerBody({ tabId }) {
  const t = useT()
  const onOpenFile = useCallback((path) => openPath(path, { tabId }), [tabId])
  const onOpenDir = useCallback((path) => openFileOverlay('treeOpen', path, tabId), [tabId])
  const onClose = useCallback(() => setOverlay('favs', false), [])
  const [favs, setFavs] = useState(() => loadFavs(tabId))
  useEffect(() => subscribeFavs(setFavs, tabId), [tabId])
  const refusal = favsRefusal(tabId)

  const handleRemove = (path) => setFavs(removeFav(path, tabId))

  const handlePick = (fav) => {
    if (fav.is_dir) onOpenDir?.(fav.path)
    else onOpenFile?.(fav.path)
    onClose?.()
  }

  return (
    <div className="tree-overlay" onClick={onClose}>
      <div className="tree-panel" onClick={e => e.stopPropagation()}>
        <div className="tree-header">
          <div className="tree-nav">
            <span className="tree-path">{t('file_tree.favorites_header')}</span>
          </div>
          <button className="modal-close" onClick={onClose}>✕</button>
        </div>
        <div className="tree-body">
          {refusal && <span className="error tree-loading">{refusal}</span>}
          {favs.length === 0 && !refusal && (
            <div className="dim tree-loading">
              {t('file_tree.favorites_empty')}
            </div>
          )}
          {favs.map(fav => (
            <div key={fav.path} className="tree-fav-entry">
              <div className="tree-fav-main" onClick={() => handlePick(fav)}>
                <span className="tree-icon">{fav.is_dir ? '📁' : '📄'}</span>
                <div className="tree-fav-text">
                  <div className="tree-fav-name">{fav.name}</div>
                  <div className="tree-fav-path">{shortenHomePath(fav.path)}</div>
                </div>
              </div>
              <button
                className="tree-fav-remove"
                onClick={(e) => { e.stopPropagation(); handleRemove(fav.path) }}
                aria-label="remove-favorite"
              >✕</button>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
