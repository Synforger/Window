// Golden path: the link cards of a reply lie in one row that scrolls sideways up to the right edge of the screen, each
// with the text of its link and its domain. Nothing is asked of a linked page, by the screen or by the backend, until its
// card is pressed (the site is a stand-in, helpers/outside-site.js).
//
// Each run writes two pictures at the width of an iPhone into the test's output folder (= link-row-start.png,
// link-row-end.png).

import { test, expect } from '@playwright/test'
import { openClient } from '../../helpers/pwa.js'
import { testCard } from '../../helpers/png.js'
import { startOutsideSite } from '../../helpers/outside-site.js'

const SID = 'ses_e2elinkrow'

// path → the text of the link in the reply
const LINKS = {
  '/articles/harbour': '港の朝の写真を撮る: 光の向きと潮の時間を読んで、 毎週同じ場所に通う人の長い話',
  '/docs/tide': '潮の表の読み方',
  '/news/ferry': '渡し船の記事',
  '/blog/lens': 'レンズの記事',
  '/talks/walk': '歩く道の記事',
}

const row = (type, uuid, content, second) => ({
  type,
  uuid,
  message: type === 'user'
    ? { role: 'user', content }
    : {
      id: `msg_${uuid}`, role: 'assistant', model: 'claude-opus-4-7', stop_reason: 'end_turn',
      content: [{ type: 'text', text: content }], usage: { input_tokens: 3, output_tokens: 4 },
    },
  timestamp: `2026-06-28T10:00:0${second}Z`,
})

test.use({ viewport: { width: 390, height: 844 }, locale: 'ja-JP' })

test.describe('golden: the link cards of a reply', () => {
  let site

  test.beforeAll(async ({ request }) => {
    site = await startOutsideSite(testCard(720, 480))
    const reply = [
      '港の写真の撮り方は、 次の記事にまとまっています。',
      Object.entries(LINKS).map(([path, text]) => `- [${text}](${site.url(path)})`).join('\n'),
    ].join('\n\n')
    const res = await request.post('/debug/e2e/seed', {
      data: {
        sid: SID, agent_id: 'agent_e2e', account_id: 'e2e', title: 'link card row', notify_mode: 'both',
        jsonl_events: [row('user', 'row-u1', '港の写真の撮り方を調べてください。', 0), row('assistant', 'row-a1', reply, 1)],
      },
    })
    expect(res.ok()).toBeTruthy()
  })

  test.afterAll(async ({ request }) => {
    await request.delete(`/sessions/${SID}`)
    await site?.close()
  })

  test('lie in one row, and no linked page is read before its card is pressed', async ({ page }, testInfo) => {
    await openClient(page, { sid: SID })
    const reply = page.locator('[data-testid=message-bubble-agent]')
    const list = reply.locator('.link-cards-row')
    const cards = list.locator('.link-card')
    await expect(cards).toHaveCount(5, { timeout: 15_000 })
    await expect(cards.locator('.link-card-title')).toHaveText(Object.values(LINKS))

    // One row, each card 220 wide, up to the right edge of the screen; nothing else scrolls sideways
    const boxes = await cards.evaluateAll((nodes) => nodes.map((node) => {
      const { x, y, width } = node.getBoundingClientRect()
      return { x, y, width }
    }))
    for (const box of boxes) {
      expect(box.y).toBeCloseTo(boxes[0].y, 0)
      expect(box.width).toBeCloseTo(220, 0)
    }
    const listBox = await list.boundingBox()
    expect(listBox.x + listBox.width).toBeCloseTo(390, 0)
    expect(boxes[1].x).toBeLessThan(390)
    expect(boxes[1].x + boxes[1].width).toBeGreaterThan(390)
    expect(await list.evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true)
    for (const outer of ['.messages', 'html']) {
      expect(await page.locator(outer).first().evaluate((node) => node.scrollWidth - node.clientWidth), outer).toBe(0)
    }
    // a long title takes two lines at most
    const title = cards.nth(0).locator('.link-card-title')
    const oneLine = (await cards.nth(1).locator('.link-card-title').boundingBox()).height
    expect((await title.boundingBox()).height / oneLine).toBeCloseTo(2, 0)
    expect(await title.evaluate((node) => node.scrollHeight > node.clientHeight)).toBe(true)
    await page.screenshot({ path: testInfo.outputPath('link-row-start.png') })

    // A scroll comes to rest at the start of a card
    await list.evaluate((node) => node.scrollBy({ left: 150 }))
    await expect.poll(() => list.evaluate((node) => Math.round(node.scrollLeft))).toBe(228)
    await list.evaluate((node) => node.scrollTo({ left: node.scrollWidth }))
    await expect(cards.nth(4)).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath('link-row-end.png') })

    // Every card was on the screen, and the site was asked nothing
    await page.waitForTimeout(500)
    expect(site.requests).toEqual([])
    const opened = page.context().waitForEvent('page')
    await cards.nth(4).click()
    await expect.poll(() => site.requests.map((request) => request.path)).toContain('/talks/walk')
    await (await opened).close()
  })
})
