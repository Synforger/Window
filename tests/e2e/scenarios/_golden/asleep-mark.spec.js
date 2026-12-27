// Golden path: a sleeping tab is marked in the drawer.
// Seed a parent tab with two child tabs and mark one child asleep, the way the sleep of
// backend/sleep/ leaves it. The drawer marks that row with 💤, on load and while it is open:
// a child put to sleep or woken while the list is on screen follows without a reload.
// Opening a sleeping tab leaves it asleep; typing in it wakes it, and the row says so until it is awake.

import { test, expect } from '@playwright/test'
import { openClient } from '../../helpers/pwa.js'

const TABS = [
  { sid: 'ses_e2esleeppa', title: 'Sleep parent' },
  { sid: 'ses_e2esleepc1', title: 'Sleep child one', parent_id: 'ses_e2esleeppa', child: true },
  { sid: 'ses_e2esleepc2', title: 'Sleep child two', parent_id: 'ses_e2esleeppa', child: true },
]

const row = (page, sid) => page.locator(`[data-testid=session-list-item][data-cpc-sid="${sid}"]`)
const mark = (page, sid) => row(page, sid).locator('[data-testid=session-asleep]')
const waking = (page, sid) => row(page, sid).locator('[data-testid=session-waking]')
// long enough to see the words of the wake before it ends
const WAKE_SECONDS = 5

async function setWakeSeconds(request, seconds) {
  const res = await request.post('/debug/e2e/wake-delay', { data: { seconds } })
  expect(res.ok()).toBeTruthy()
}

test.describe('golden: asleep-mark', () => {
  test.afterEach(async ({ request }) => setWakeSeconds(request, 0))

  test('a sleeping tab shows 💤 in the drawer, on load and while the list is open', async ({ page, request }) => {
    for (const tab of TABS) {
      const res = await request.post('/debug/e2e/seed', { data: { agent_id: 'agent_e2e', account_id: 'e2e', jsonl_events: [], ...tab } })
      expect(res.ok()).toBeTruthy()
    }
    const sleep = async (sid, asleep) => {
      const res = await request.post(`/debug/e2e/asleep/${sid}`, { data: { asleep } })
      expect(res.ok()).toBeTruthy()
    }
    await sleep('ses_e2esleepc1', true)

    // On load: the list rows carry `asleep` from GET /sessions.
    await openClient(page, { sid: 'ses_e2esleeppa' })
    await page.locator('[data-testid=drawer-toggle]').click()
    await expect(page.locator('[data-testid=session-drawer]')).toBeVisible()
    await row(page, 'ses_e2esleeppa').locator('[data-testid=session-fold]').click()
    await expect(mark(page, 'ses_e2esleepc1')).toBeVisible()
    await expect(mark(page, 'ses_e2esleepc2')).toHaveCount(0)
    await expect(mark(page, 'ses_e2esleeppa')).toHaveCount(0)

    // While the list is open: the overview carries the change.
    await sleep('ses_e2esleepc2', true)
    await expect(mark(page, 'ses_e2esleepc2')).toBeVisible()
    await sleep('ses_e2esleepc1', false)
    await expect(mark(page, 'ses_e2esleepc1')).toHaveCount(0)
    if (process.env.CPC_E2E_SHOT) {
      await page.locator('[data-testid=session-drawer]').screenshot({ path: process.env.CPC_E2E_SHOT })
    }
  })

  test('opening a sleeping tab leaves it asleep, and typing in it wakes it', async ({ page, request }) => {
    const sid = 'ses_e2ewaketype'
    const seeded = await request.post('/debug/e2e/seed', { data: { sid, title: 'Sleeping to type in', agent_id: 'agent_e2e', account_id: 'e2e', jsonl_events: [] } })
    expect(seeded.ok()).toBeTruthy()
    const slept = await request.post(`/debug/e2e/asleep/${sid}`, { data: { asleep: true } })
    expect(slept.ok()).toBeTruthy()
    await setWakeSeconds(request, WAKE_SECONDS)

    await openClient(page, { sid })
    await page.locator('[data-testid=drawer-toggle]').click()
    await expect(mark(page, sid)).toBeVisible()
    // a wake begun by opening the tab would show by now
    await page.waitForTimeout(2000)
    await expect(mark(page, sid)).toBeVisible()
    await expect(waking(page, sid)).toHaveCount(0)

    await page.locator('[data-testid=chat-input]').fill('h')
    await expect(waking(page, sid)).toBeVisible()
    await expect(mark(page, sid)).toHaveCount(0)
    await expect(waking(page, sid)).toHaveCount(0, { timeout: (WAKE_SECONDS + 10) * 1000 })
    await expect(mark(page, sid)).toHaveCount(0)
  })
})
