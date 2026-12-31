// Whether the file in the preview can be saved as it is (= the "save" button of FilePreviewModal), and saving it.
//
// The backend decides which files it hands out (`backend/routes/file_download.py`), by where a path really leads. It is
// asked only for a path written through a handover folder, so that any other preview sends nothing, and when the preview
// opens rather than when the button is pressed: a browser opens another window only within the press.
import { useCallback, useEffect, useState } from 'react'
import { apiFetch, apiUrl } from '../../_common/api.js'
import { downloadInBrowser } from '../../_common/externalBrowser.js'
import { translateHttpErrorDetail } from '../../_common/httpError.js'
import { withPeerTab } from '../../_common/peerTab.js'
import { isInHandoverFolder } from './handoverFolder.js'

const NOTHING = { path: null, savable: false, refusal: null }

// `refusal` is the reason in words for a file the backend would hand out but for its size. `tabId` = a peer tab whose
// machine the file is on, null for this machine.
export function useFileDownload(path, tabId = null) {
  const [answer, setAnswer] = useState(NOTHING)

  useEffect(() => {
    if (!isInHandoverFolder(path)) return undefined
    const controller = new AbortController()
    const ask = async () => {
      const response = await apiFetch(withPeerTab(`/file/download/check?path=${encodeURIComponent(path)}`, tabId), { signal: controller.signal })
      const body = await response.json()
      if (response.ok) setAnswer({ path, savable: body.savable === true, refusal: null })
      else if (response.status === 413) setAnswer({ path, savable: false, refusal: translateHttpErrorDetail(body.detail, `HTTP ${response.status}`) })
    }
    // Without an answer there is no button, and the preview itself goes on.
    ask().catch(() => {})
    return () => controller.abort()
  }, [path, tabId])

  const download = useCallback(
    () => downloadInBrowser(apiUrl(withPeerTab(`/file/download?path=${encodeURIComponent(path)}`, tabId))),
    [path, tabId],
  )
  // The answer to the path shown before says nothing about this one.
  const { savable, refusal } = answer.path === path ? answer : NOTHING
  return { savable, refusal, download }
}
