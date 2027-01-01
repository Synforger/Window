// Golden path: a row or an event pressed on a Deck screen opens a sheet in front of it, over the sample notebook of Deck (backend/deck/sample/sample_deck.py): the sheet of a task (a theme, a PJ and a milestone have a page of their own)
// show the way to the row, its story, the fields it holds (an empty one is left out: docs/reference/deck.md, the sheet of a row) and its record, newest first, a field written in "Edit"
// is there when the sheet is shut and opened again, the sheet of an event
// of a calendar shows what the calendar gave and has no "Edit", and at 390 and 1280 px nothing of the sheet leaves its frame. The pictures of the three sheets are kept in the test's output folder.

import { test, expect } from '@playwright/test'
import { declareSheetEventDeckBook, dropSheetEventDeckBook, loadDeckSample, readDeckRows } from '../../helpers/deck-sample.js'
import { seedSession } from '../../helpers/fixture.js'
import { findOverflows } from '../../helpers/overflow.js'
import { openClient, openDeck } from '../../helpers/pwa.js'

const SID = 'ses_e2echatgld'
const TASK = 'Tables and rules'
const EVENT = 'Dentist visit'
// Fields the task of the sample holds, so the sheet shows each of them.
const HELD_FIELDS = ['done_condition', 'assignee', 'due', 'estimate', 'dependency', 'labels', 'where']
// Fields the task holds no value in (no scenario writes them), so the sheet has no place for them.
const EMPTY_FIELDS = ['done_evidence', 'deliverable', 'deadline', 'actual', 'answer']
// What the sheet says outside the fields: the way to the row stands above them, and what the story tells (the purpose of the project above) is not said twice.
const SAID_ABOVE = ['path', 'purpose']
const WAY = 'Ship Deck › Deck core'
const PURPOSE = 'One place for the work of every tab'
// in the order the sheet reads them: what a person reads first, the fields for the machine last
const EVENT_FIELDS = ['event_title', 'event_when', 'event_all_day', 'event_location', 'event_meeting', 'event_description', 'event_guests', 'event_organizer', 'event_attachments', 'event_calendar_name', 'event_link', 'event_book', 'event_color', 'event_id']
// From this width of the screen the sheet is a plate at the right with the screen beside it; below it the sheet fills the screen.
const WIDE_FROM_PX = 720
// What is written differs at each run: the notebook is kept between the runs of the two browsers, and a field written with the value it has is no change.
const WRITTEN = `Written in the sheet, then read again ${Date.now()}`

const sheet = (page) => page.locator('[data-testid=deck-sheet]')
const fieldOf = (page, name) => sheet(page).locator(`[data-testid=deck-sheet-field][data-field=${name}]`)

async function openDeckAt(page, request, seat) {
  await seedSession(request, 'e2e-chat-golden')
  await openClient(page, { sid: SID })
  await openDeck(page)
  await page.locator(`[data-testid=deck-nav-${seat}]`).click()
}

// Press the title of the row of the table whose own title is `title` (a task opens its sheet over the page of its project; a theme, a PJ and a milestone open their own page, which has no sheet).
const pressRow = (page, title) => page.locator('[data-testid=deck-table-open]', { hasText: new RegExp(`^${title}$`) }).first().click()

// A picture of the foot of the sheet (what slides under the first screen of it: the rest of the fields and the record).
async function pictureOfFoot(page, path) {
  await sheet(page).locator('[data-testid=deck-sheet-body]').evaluate((node) => { node.scrollTop = node.scrollHeight })
  await page.screenshot({ path })
}

async function expectRowShown(page) {
  await expect(sheet(page).locator('[data-testid=deck-sheet-path]')).toContainText(WAY)
  await expect(sheet(page).locator('[data-testid=deck-story]')).toContainText(PURPOSE)
  for (const name of HELD_FIELDS) await expect(fieldOf(page, name)).toHaveCount(1)
  for (const name of [...EMPTY_FIELDS, ...SAID_ABOVE]) await expect(fieldOf(page, name)).toHaveCount(0)
}

async function expectFitted(page) {
  expect(await findOverflows(page)).toEqual([])
  const body = sheet(page).locator('[data-testid=deck-sheet-body]')
  expect(await body.evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1)
  const box = await sheet(page).boundingBox()
  const viewport = page.viewportSize()
  expect(box.x).toBeGreaterThanOrEqual(-1)
  expect(box.x + box.width).toBeLessThanOrEqual(viewport.width + 1)
}

test.describe('the sheet', () => {
  test.beforeEach(async ({ request }) => {
    loadDeckSample()
    declareSheetEventDeckBook()
    await readDeckRows(request)
  })

  test.afterEach(() => dropSheetEventDeckBook())

  test('a task pressed in the table opens a sheet with its way, its story, the fields it holds and the record, and the cross, a press outside (on a wide screen) and Escape shut it', async ({ page, request }, testInfo) => {
    await openDeckAt(page, request, 'tasks')
    await pressRow(page, TASK)
    await expect(sheet(page)).toBeVisible()
    await expect(sheet(page).locator('[data-testid=deck-sheet-title]')).toHaveText(TASK)
    await expectRowShown(page)
    await expect(sheet(page).locator('[data-testid=deck-sheet-record-line]').first()).toBeVisible()
    await expectFitted(page)
    await page.screenshot({ path: testInfo.outputPath('sheet-task-shut.png') })
    await pictureOfFoot(page, testInfo.outputPath('sheet-task-shut-foot.png'))
    await page.locator('[data-testid=deck-sheet-close]').click()
    await expect(sheet(page)).toHaveCount(0)
    await pressRow(page, TASK)
    await page.keyboard.press('Escape')
    await expect(sheet(page)).toHaveCount(0)
    await expect(page.locator('[data-testid=deck-screen]')).toBeVisible()
    // on a phone the sheet fills the screen, so there is no outside to press
    if (page.viewportSize().width >= WIDE_FROM_PX) {
      await pressRow(page, TASK)
      await page.locator('[data-testid=deck-sheet-overlay]').click({ position: { x: 4, y: 4 } })
      await expect(sheet(page)).toHaveCount(0)
    }
  })

  test('a field written in Edit is there when the sheet is shut and opened again', async ({ page, request }, testInfo) => {
    await openDeckAt(page, request, 'tasks')
    await pressRow(page, TASK)
    await expect(sheet(page).locator('[data-testid=deck-sheet-title]')).toHaveText(TASK)
    await expectRowShown(page)
    await expectFitted(page)
    await page.screenshot({ path: testInfo.outputPath('sheet-task.png') })
    await page.locator('[data-testid=deck-sheet-edit-open]').click()
    // the description stands among the other fields, which are folded until they are asked for
    await page.locator('[data-testid=deck-sheet-edit-others] > summary').click()
    await page.locator('[data-testid=deck-sheet-edit-description]').fill(WRITTEN)
    await expectFitted(page)
    await page.locator('[data-testid=deck-sheet-edit-save]').click()
    await expect(page.locator('[data-testid=deck-sheet-edit]')).toHaveCount(0)
    await expect(fieldOf(page, 'description')).toContainText(WRITTEN)
    await expect(sheet(page).locator('[data-testid=deck-sheet-record-line]').first()).toContainText(WRITTEN.slice(0, 10))
    await pictureOfFoot(page, testInfo.outputPath('sheet-task-foot.png'))
    await page.locator('[data-testid=deck-sheet-close]').click()
    await pressRow(page, TASK)
    await expect(fieldOf(page, 'description')).toContainText(WRITTEN)
    const { items } = await readDeckRows(request)
    expect(items.find((item) => item.title === TASK).description).toBe(WRITTEN)
  })

  // The service worker of the app answers the requests of the screen itself in some browsers, and a route of the page does not see those: block it for the made answer
  test.describe('with a made answer of the record', () => {
    test.use({ serviceWorkers: 'block' })

    test('the entries of the log.md of a row stand among the lines of its record, marked as the log\'s, at 1280 and 390 px', async ({ page, request }, testInfo) => {
      // A made answer: the record the backend gives, with entries of a log.md put before the first line of it, between two lines of it and after the last.
      let events = []
      await page.route('**/deck/operator/items/*/*/record', async (route) => {
        const response = await route.fetch()
        const body = await response.json()
        events = body.events
        const first = Date.parse(events[0].at)
        const last = Date.parse(events.at(-1).at)
        const entry = (at, fields) => ({ at: new Date(at).toISOString(), what: null, decided: null, next: null, body: null, ...fields })
        await route.fulfill({
          response,
          json: { ...body, work_log: [
            entry(first - 86_400_000, { what: 'Made the folder of the row and its log.md', decided: 'One log.md for each row, written when something ends', next: 'Write the first entry' }),
            entry(first + 1, { what: 'Read the record of the row on the sheet', decided: 'The entries and the record come in one run', next: 'Look at it at 390 px' }),
            entry(last + 60_000, { what: 'Closed the row', next: 'Hand it to the parent' }),
          ] },
        })
      })
      await openDeckAt(page, request, 'tasks')
      await pressRow(page, TASK)
      const lines = sheet(page).locator('[data-testid=deck-sheet-record-line]')
      await expect(lines.first()).toBeVisible()
      const sources = await lines.evaluateAll((nodes) => nodes.map((node) => node.dataset.source))
      expect(sources.filter((source) => source === 'log')).toHaveLength(3)
      expect(sources[0]).toBe('log')
      expect(sources.at(-1)).toBe('log')
      expect(sources.slice(1, -1)).toContain('log')
      expect(sources.slice(1, -1)).toContain('event')
      await expect(lines.first()).toContainText('Hand it to the parent')
      await expect(lines.last()).toContainText('Made the folder of the row')
      for (const [name, size] of [['1280', { width: 1280, height: 900 }], ['390', { width: 390, height: 844 }]]) {
        await page.setViewportSize(size)
        // The screen behind the sheet lays itself out again after a change of the width: wait until nothing leaves its frame, then check the rest
        await expect.poll(() => findOverflows(page)).toEqual([])
        await expectFitted(page)
        await pictureOfFoot(page, testInfo.outputPath(`sheet-record-with-log-${name}.png`))
      }
    })
  })

  test('an event of the week opens a sheet of what the calendar gave, with no Edit', async ({ page, request }, testInfo) => {
    await openDeckAt(page, request, 'calendar')
    await page.locator('[data-testid=deck-week-grid] .fc-event', { hasText: EVENT }).first().click()
    await expect(sheet(page).locator('[data-testid=deck-sheet-title]')).toHaveText(EVENT)
    for (const name of EVENT_FIELDS) await expect(fieldOf(page, name)).toHaveCount(1)
    expect(await sheet(page).locator('[data-testid=deck-sheet-field]').evaluateAll((nodes) => nodes.map((node) => node.dataset.field))).toEqual(EVENT_FIELDS)
    await expect(fieldOf(page, 'event_title')).toContainText(EVENT)
    await expect(fieldOf(page, 'event_meeting').locator('a')).toHaveAttribute('href', 'https://meet.google.com/dnt-visit-now')
    await expect(fieldOf(page, 'event_organizer')).toContainText('Dr. Mori')
    await expect(fieldOf(page, 'event_attachments').locator('a')).toHaveText(['Intake form', 'X-ray list'])
    await expect(fieldOf(page, 'event_location')).toContainText('Clinic, 2nd floor')
    await expect(fieldOf(page, 'event_description')).toContainText('Bring the insurance card')
    await expect(fieldOf(page, 'event_description').locator('p')).toHaveCount(14)
    await expect(fieldOf(page, 'event_guests')).toContainText('Aki Tanaka')
    await expect(fieldOf(page, 'event_guests')).toContainText('clinic@example.com')
    await expect(fieldOf(page, 'event_calendar_name')).toContainText('Family')
    await expect(fieldOf(page, 'event_link').locator('a')).toHaveAttribute('href', 'https://www.google.com/calendar/event?eid=dentist')
    await expect(page.locator('[data-testid=deck-sheet-event-note]')).toHaveCount(0)
    await expect(page.locator('[data-testid=deck-sheet-edit-open]')).toHaveCount(0)
    await expectFitted(page)
    await page.screenshot({ path: testInfo.outputPath('sheet-event.png') })
  })
})
