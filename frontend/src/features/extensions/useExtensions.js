// 拡張 (= 別 repo のアプリを iframe に嵌める口) の一覧と、 枠に出す URL。
//
// backend の `GET /extensions` が config の宣言を返し、 各 path に HEAD を 1 回投げて 2xx の物だけを
// 残す。 宣言していても Tailscale Serve に載っていない拡張はボタンを出さない (= client と別の origin の
// 拡張は判定せずに出す)。 🧩 の一覧 (= ExtensionMenu) と枠 (= ExtensionHost) が同じ結果を読むので、 取れた
// 一覧は module に 1 つ持ち、 PWA の再読込まで使う。 タブの段ごとの URL だけは、 枠が取り直す
// (= `useExtensionsForTab`)。
//
// 取れなかった時 (= backend が起き直している間など) は一覧を持たず、 backend とつながった時と 🧩 を押した時と、
// そのタブを開き直した時に取り直す。
//
// A tab of another machine has that machine's extensions, not this machine's: its list is asked for by the tab and kept
// apart from this machine's, and each of its items carries `peer` and the one address the backend wrote for it. Which
// list is read follows the tab on the screen.
import { useEffect, useState, useSyncExternalStore } from 'react'
import { apiFetch } from '../../_common/api.js'
import { peerTabId, withPeerTab } from '../../_common/peerTab.js'
import { subscribe as subscribeUi, getSnapshot as getUiSnapshot } from '../../state/ui.js'
import { subscribe as subscribeSessions, getSnapshot as getSessionsSnapshot } from '../../state/sessions.js'

// 宣言の一覧から、 head(path) が true を返した物だけを宣言順で残す。 1 件の失敗は他を巻き込まない。
// URL を持つ拡張 (= `url` / `tab_urls` / `https_port`) は別の origin にあって HEAD の返事を読めないので、
// 判定せずに残す。
export async function resolveReachable(declared, head) {
  if (!Array.isArray(declared)) return []
  const reachable = await Promise.all(declared.map(async (ext) => {
    if (ext.url || ext.tab_urls || ext.https_port) return true
    try {
      return await head(ext.path)
    } catch {
      return false
    }
  }))
  return declared.filter((_, i) => reachable[i])
}

async function headOk(path) {
  const res = await apiFetch(path, { method: 'HEAD', credentials: 'same-origin' })
  return res.ok
}

// The key of this machine's list; the list of another machine is keyed by the tab it was asked for.
const THIS_MACHINE = ''
const listKeyOfTab = (tabId) => peerTabId(tabId) ?? THIS_MACHINE
const shownListKey = () => listKeyOfTab(getSessionsSnapshot().activeId)

// 取れなかった時は null。
async function fetchDeclared(key) {
  try {
    const res = await apiFetch(withPeerTab('/extensions', key || null))
    return res.ok ? await res.json() : null
  } catch {
    return null
  }
}

// 取れなかった時は null (= 宣言が空で取れた空の一覧と分ける)。
// The other machine's list comes checked by the backend; an item that names no machine is not one of it.
async function loadExtensions(key) {
  const declared = await fetchDeclared(key)
  if (declared === null) return null
  if (key === THIS_MACHINE) return resolveReachable(declared, headOk)
  return Array.isArray(declared) ? declared.filter((ext) => ext.peer) : []
}

const NO_EXTENSIONS = []
// Each list: `list` は取れた一覧 (= 取れるまで null)、 `failed` は最後の回が取れなかったこと。
const NOT_ASKED = { list: null, failed: false }
const lists = new Map()
// The lists being asked for, and whether the backend connected meanwhile.
const loading = new Map()
const listeners = new Set()

function keep(key, list) {
  lists.set(key, { list, failed: list === null })
  listeners.forEach((listener) => listener())
}

// 一覧がまだ無く、 取りに行っている最中でもなければ、 取りに行く。
function load(key) {
  if (lists.get(key)?.list || loading.has(key)) return
  const asking = { isConnectedMeanwhile: false }
  loading.set(key, asking)
  loadExtensions(key).then((list) => {
    loading.delete(key)
    keep(key, list)
    // 取っている間につながった合図はもう一度は来ないので、 この回が落ちたならここで取り直す。
    if (asking.isConnectedMeanwhile) load(key)
  })
}

export const loadIfMissing = () => load(shownListKey())

// `cpc:connected` は backend との接続が開くたびに出る (= transport/unified.ts)。
function onConnected() {
  const key = shownListKey()
  const asking = loading.get(key)
  if (asking) asking.isConnectedMeanwhile = true
  else load(key)
}

function subscribe(listener) {
  if (listeners.size === 0) window.addEventListener('cpc:connected', onConnected)
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) window.removeEventListener('cpc:connected', onConnected)
  }
}

// The list of the machine of the tab on the screen.
function useShownList() {
  const key = useSyncExternalStore(subscribeSessions, shownListKey)
  const loaded = useSyncExternalStore(subscribe, () => lists.get(key) ?? NOT_ASKED)
  useEffect(() => { load(key) }, [key])
  return loaded
}

export function useExtensions() {
  return useShownList().list ?? NO_EXTENSIONS
}

export function useExtensionsFailed() {
  return useShownList().failed
}

// The names a screen opened on the machine itself has in its address, where no `https_port` is served.
const LOOPBACK_HOSTNAMES = ['localhost', '127.0.0.1', '[::1]']

// Where an extension with an origin of its own is for the screen at `page`: its port on the host name of the screen,
// or `local_url` on a loopback address (null when it has none).
function ownOriginUrl(ext, page) {
  if (LOOPBACK_HOSTNAMES.includes(page.hostname)) return ext.local_url || null
  return `https://${page.hostname}:${ext.https_port}${ext.path}`
}

// Addresses that name the machine that opens them.
const LOOPBACK_ADDRESS = /^(127(\.\d+){3}|0\.0\.0\.0|\[::1?\]|(.*\.)?localhost\.?)$/

// The address the backend wrote for an extension of another machine. Nothing of this machine is opened on a tab of
// another: not an address on the host name of the screen, whatever its port, nor a loopback or a relative one.
function addressElsewhere(url, page) {
  let at
  try { at = new URL(url) } catch { return null }
  const isHere = at.hostname === page.hostname || LOOPBACK_ADDRESS.test(at.hostname)
  return /^https?:$/.test(at.protocol) && !isHere ? url : null
}

// 枠に出す URL: そのタブの段の URL、 無ければ全部のタブの URL、 どちらも無ければ拡張の置き場。
// An extension with `https_port` never gets the client's own origin, whatever the settings say (a page there reads
// what the screen stored): null when this screen has no other address for it.
export function frameUrl(ext, tabId, page = globalThis.location) {
  if (ext.peer) return addressElsewhere(ext.url, page)
  const written = [ext.tab_urls?.[tabId], ext.url]
  if (!ext.https_port) return written.find(Boolean) || ext.path
  const elsewhere = (url) => url && new URL(url).origin !== page.origin
  return [...written, ownOriginUrl(ext, page)].find(elsewhere) || null
}

// `useExtensions` の段ごとの URL を新しくした物。 段ごとの URL を持つ拡張がある時だけ、 タブを切り替えた時と
// 拡張を開け閉めした時に一覧を取り直す (= 画面を読み込んだ後に立ったタブの段を拾う)。
// Another machine's list is asked again at the same times; while it cannot be had, the one read last stays.
export function useExtensionsForTab(tabId, openId) {
  const extensions = useExtensions()
  const [latest, setLatest] = useState([])
  const byTier = extensions.some((ext) => ext.tab_urls)
  const key = listKeyOfTab(tabId)
  useEffect(() => {
    if (!byTier) return undefined
    let cancelled = false
    fetchDeclared(THIS_MACHINE).then((declared) => { if (!cancelled && Array.isArray(declared)) setLatest(declared) })
    return () => { cancelled = true }
  }, [byTier, tabId, openId])
  useEffect(() => {
    if (key === THIS_MACHINE || !lists.get(key)?.list) return
    loadExtensions(key).then((list) => { if (list) keep(key, list) })
  }, [key, openId])
  return extensions.map((ext) => {
    const now = ext.peer ? null : latest.find((other) => other.id === ext.id)
    return now ? { ...ext, tab_urls: now.tab_urls } : ext
  })
}

// 拡張の開き方は宣言の `view` が持つ: 'band' = チャットの上の帯、 'page' = 入力欄の上を全部使う頁。
// 頁が開いている間、 メッセージの一覧と端末はその場所を譲る (= 入力欄は残る)。 枠 (= ExtensionHost) と
// それらが同じ判定を読むように、 判定はここ 1 か所に置く。
export function isPageOpen(extensions, openId) {
  return extensions.some((ext) => ext.id === openId && ext.view === 'page')
}

export function usePageExtensionOpen() {
  const extensions = useExtensions()
  const openId = useSyncExternalStore(subscribeUi, () => getUiSnapshot().overlays.extensionOpen)
  return isPageOpen(extensions, openId)
}
