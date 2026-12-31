// @vitest-environment jsdom
//
// The band of the platform's update: shown only while the backend names a tool, as one line with the one behind the
// longest and the count of the others; a tap opens one line for each tool; read once at the front and then once a
// minute, and gone once the update has caught up.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { render, act, cleanup, fireEvent } from '@testing-library/react'
import { setLang } from '../../../src/state/locale.js'

const apiFetch = vi.fn()
vi.mock('../../../src/_common/api.js', () => ({ apiFetch: (...args) => apiFetch(...args) }))

const { default: PlatformUpdateBand, PlatformUpdateBandView } = await import('../../../src/features/platform-update/PlatformUpdateBand.jsx')
const { KNOWN_WHYS } = await import('../../../src/features/platform-update/platformUpdateView.js')
const { FRONT_POLL_INTERVAL_MS } = await import('../../../src/_common/useFrontPoll.js')

const NOW = new Date('2027-01-01T12:00:00+09:00')
const HOUR_MS = 3_600_000

function tool(repo, why, hoursAgo, runs = 6) {
  return { repo, why, since: new Date(NOW.getTime() - hoursAgo * HOUR_MS).toISOString(), runs }
}

const band = (container) => container.querySelector('[data-testid="platform-update-band"]')
const tools = (container) => container.querySelector('[data-testid="platform-update-tools"]')
const toggle = (container) => container.querySelector('button')
const open = (container) => fireEvent.click(toggle(container))

beforeEach(() => {
  vi.useFakeTimers({ now: NOW })
  setLang('ja')
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('PlatformUpdateBandView', () => {
  it.each([[null], [{}], [{ stalled: [] }]])('shows nothing for %j', (answer) => {
    const { container } = render(<PlatformUpdateBandView answer={answer} readAt={NOW.getTime()} />)
    expect(band(container)).toBeNull()
  })

  it('names the tool, why and for how long in one line, with no count and no close button', () => {
    const { container } = render(<PlatformUpdateBandView answer={{ stalled: [tool('guard', 'ci-red', 1.5)] }} readAt={NOW.getTime()} />)
    expect(toggle(container).textContent).toBe('⚠道具の更新が止まっています: guard (検査が赤)1 時間▸')
    expect(container.querySelectorAll('button')).toHaveLength(1)
  })

  it('counts the others after the line, and opens one line for each tool on a tap', () => {
    const answer = { stalled: [tool('guard', 'ci-red', 50, 290), tool('slides', 'ci-pending', 3, 18)] }
    const { container } = render(<PlatformUpdateBandView answer={answer} readAt={NOW.getTime()} />)
    expect(toggle(container).textContent).toContain('guard (検査が赤)2 日ほか 1▸')
    expect(tools(container)).toBeNull()
    open(container)
    expect(toggle(container).getAttribute('aria-expanded')).toBe('true')
    expect(toggle(container).getAttribute('aria-controls')).toBe(tools(container).id)
    expect([...tools(container).children].map((line) => line.textContent)).toEqual([
      'guard: 検査が赤 ・ 2 日前から ・ 290 回',
      'slides: 検査の終わり待ち ・ 3 時間前から ・ 18 回',
    ])
    open(container)
    expect(tools(container)).toBeNull()
  })

  it('has its own words for every reason the platform writes, and a general one for a word made later', () => {
    const stalled = [...KNOWN_WHYS, 'a-word-made-later'].map((why, index) => tool(`tool-${index}`, why, 4))
    const { container } = render(<PlatformUpdateBandView answer={{ stalled }} readAt={NOW.getTime()} />)
    open(container)
    const lines = [...tools(container).children].map((line) => line.textContent)
    expect(lines.filter((line) => line.includes('platform_update.'))).toEqual([])
    expect(lines.filter((line) => line.includes('更新が終わらない'))).toEqual([lines.at(-1)])
  })
})

describe('PlatformUpdateBand reads', () => {
  const settle = () => act(async () => { await Promise.resolve(); await Promise.resolve() })
  const answers = (stalled) => apiFetch.mockResolvedValue({ ok: true, json: async () => ({ stalled }) })

  beforeEach(() => apiFetch.mockReset())

  it('reads at once and once a minute, and goes by itself once the update has caught up', async () => {
    answers([tool('guard', 'build-failed', 2)])
    const { container } = render(<PlatformUpdateBand />)
    await settle()
    expect(apiFetch).toHaveBeenCalledWith('/platform-update')
    expect(band(container)).toBeTruthy()
    answers([])
    await act(async () => { vi.advanceTimersByTime(FRONT_POLL_INTERVAL_MS) })
    await settle()
    expect(apiFetch).toHaveBeenCalledTimes(2)
    expect(band(container)).toBeNull()
  })
})
