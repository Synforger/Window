// @vitest-environment jsdom
//
// Shares of the 7-day window account by account, on every screen that writes them: one account, two accounts, an assumed share, a share that cannot be converted, and a row that
// does not say its accounts (`account_use` missing).
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, cleanup, screen, act } from '@testing-library/react'
import { progressFigures, sharesText } from '../../../src/features/deck/accountUse.js'
import { applyBoardRead, resetBoard } from '../../../src/features/deck/boardState.js'
import OutlookBand from '../../../src/features/deck/OutlookBand.jsx'
import PageProgress from '../../../src/features/deck/pages/PageProgress.jsx'
import { pickPlan } from '../../../src/features/deck/run/pickPlan.js'
import { EstimatedTokens, SpentTokens } from '../../../src/features/deck/run/RunTokens.jsx'
import { indexRows } from '../../../src/features/deck/run/runRows.js'
import { estimatedByAccount, spentByAccount } from '../../../src/features/deck/run/tokenSums.js'
import { resetSeats } from '../../../src/features/deck/seatState.js'
import { sheetFields } from '../../../src/features/deck/sheetFields.js'
import { tRaw as t } from '../../../src/i18n/t.js'
import { book } from './run/runBoard.js'
import { OUTLOOK_RESPONSE, TODAY, row } from './sampleBoard.js'

afterEach(() => {
  cleanup()
  act(() => { resetSeats(); resetBoard() })
  vi.restoreAllMocks()
})

const share = (side, account, pct, extra = {}) => ({ side, account, pct, ...extra })
const used = (estimate, spent = [], left = estimate) => ({ account_use: { estimate, spent, left } })
const PROGRESS = { done: 1, total: 2, doing: 1, waiting: 0, todo: 0, estimate_pct: 9, actual_pct: 9 }
const project = (extra) => row(2, 'project', null, 1, 'PJ', { progress: PROGRESS, ...extra })

const ONE = project(used([share('head', 'personal', 0.1), share('children', 'personal', 0.2)], [share('head', 'personal', 0.05, { assumed: false })]))
const TWO = project(used(
  [share('head', 'company', 0.1), share('children', 'company', 0.3)],
  [share('head', 'personal', 0.2, { assumed: false }), share('head', 'company', 0.05, { assumed: false }), share('children', 'personal', 0.1, { assumed: false })],
))
const ASSUMED = project(used([share('head', 'personal', 0.5)], [share('head', 'personal', 0.3, { assumed: true })]))
const UNCONVERTIBLE = project(used([share('head', 'company', null), share('children', 'company', 0.2)], [share('head', 'personal', 0.1)]))

// an account's name and its share are joined by a space that does not break
const plain = (text) => text.replaceAll('\u00a0', ' ')
const sheetOf = (item) => Object.fromEntries(sheetFields(item, { t, today: TODAY, byId: new Map([[item.id, item]]), links: [], withAgent: false }).map(({ key, lines }) => [key, lines.map(plain)]))

describe('the sheet of a row', () => {
  it('writes the account beside each side, on one line while each side is of one account', () => {
    expect([sheetOf(ONE).estimate, sheetOf(ONE).actual]).toEqual([['itself Personal 0.10% · children Personal 0.20%'], ['itself Personal 0.05%']])
  })

  it('writes a line for each side once a side is of two accounts', () => {
    expect(sheetOf(TWO).actual).toEqual(['itself Company 0.05% · Personal 0.20%', 'children Personal 0.10%'])
  })

  it('keeps the name of an account and its share on one line', () => {
    expect(sharesText([share('head', 'work', 0.1), share('head', 'personal', 0.2)], t)).toBe('Personal\u00a00.20% · Work\u00a00.10%')
  })

  it('marks an assumed share and names a share that cannot be converted', () => {
    expect(sheetOf(ASSUMED).actual).toEqual(['itself Personal 0.30% (assumed)'])
    expect(sheetOf(UNCONVERTIBLE).estimate).toEqual(['itself Company cannot convert · children Company 0.20%'])
  })

  it('writes the % fields as before for a row that does not say its accounts', () => {
    expect(sheetOf(project({ estimate_head_pct: 0.3, accounts: { head: 'personal', child: 'company' } })).estimate).toEqual(['itself 0.30%'])
  })
})

describe('the page of a row', () => {
  const figures = (item) => {
    render(<PageProgress item={item} book={{ items: [item] }} today={TODAY} t={t} />)
    return {
      estimate: plain(screen.getByTestId('deck-page-progress-estimate').textContent),
      shares: plain(screen.getByTestId('deck-page-progress-shares').textContent),
      bar: document.querySelector('.deck-page-meter-estimate i')?.style.width ?? null,
    }
  }

  it('writes one account with its name and draws the bar of it', () => {
    expect(figures(ONE)).toMatchObject({ estimate: 'Estimate Personal 0.30%of which spent Personal 0.05%', bar: '17%' })
  })

  it('writes two accounts side by side, and draws no bar across them', () => {
    const shown = figures(TWO)
    expect(shown.estimate).toBe('Estimate Company 0.40%of which spent Company 0.05% · Personal 0.30%')
    expect(shown.shares).toContain('head Company 0.10% + children Company 0.30%')
    expect(shown.shares).toContain('head Company 0.05% · Personal 0.20% + children Personal 0.10%')
    expect(shown.bar).toBeNull()
  })

  it('keeps an estimate that cannot be converted unknown, with no bar', () => {
    expect(figures(UNCONVERTIBLE)).toMatchObject({ estimate: 'Estimate Company cannot convertof which spent Personal 0.10%', bar: null })
  })

  it('writes the one figure of the backend as before for a row that does not say its accounts', () => {
    expect(progressFigures(project({}), PROGRESS, t)).toEqual({ estimate: '9.00%', actual: '9.00%', bar: { part: 9, whole: 9 } })
  })
})

describe('the heads of running', () => {
  const rows = [ONE, TWO, ASSUMED]

  it('adds what is planned and spent account by account, keeping the mark of an assumed share', () => {
    render(<SpentTokens planned={estimatedByAccount(rows)} spent={spentByAccount(rows)} t={t} />)
    expect(screen.getAllByTestId('deck-run-tokens').map((node) => node.textContent)).toEqual([
      'Spent (Company) 0.05% / estimated 0.40%',
      'Spent (Personal) 0.65% (assumed) / estimated 0.80%',
    ])
    cleanup()
    render(<SpentTokens planned={estimatedByAccount([ASSUMED])} spent={[{ account: 'personal', pct: 0.2 }]} t={t} />)
    expect(screen.getByTestId('deck-run-tokens').textContent).toMatch(/^Spent 0\.20% \/ estimated /)
  })

  it('writes no decimals from ten per cent on', () => {
    render(<SpentTokens planned={[{ account: 'personal', pct: 37.4 }]} spent={[{ account: 'personal', pct: 23.78, assumed: true }]} t={t} />)
    expect(screen.getByTestId('deck-run-tokens').textContent).toMatch(/^Spent 24% .*37%$/)
  })

  it('sets what the window has left beside what is still planned, and takes nothing from either', () => {
    const items = book().items.map((item) => (item.id === 101 ? { ...item, ...used([share('head', 'personal', 0.6)], [share('head', 'personal', 0.4)], [share('head', 'personal', 0.2)]) } : item))
    const { summary } = pickPlan(indexRows([book(items)]), ['personal:101'])
    render(<EstimatedTokens tokens={summary.tokens} outlook={OUTLOOK_RESPONSE} t={t} />)
    expect(screen.getByTestId('deck-run-tokens').textContent).toBe('Tokens (Personal) about 0.60% (left of the 7-day window 62.00% · still planned to spend 0.75%)')
  })

  it('says a share that cannot be converted instead of a number, and a plan that leaves some out as the band says it', () => {
    const [first, second] = OUTLOOK_RESPONSE.accounts
    render(<EstimatedTokens tokens={[{ account: 'personal', pct: null }]} outlook={{ ...OUTLOOK_RESPONSE, accounts: [{ ...first, unknown: true }, second] }} t={t} />)
    expect(screen.getByTestId('deck-run-tokens').textContent).toBe('Tokens (Personal) cannot convert (left of the 7-day window 62.00% · still planned to spend 0.75% + what cannot be converted)')
  })

  it('says nothing of the window for an account whose usage is not known', () => {
    render(<EstimatedTokens tokens={[{ account: 'company', pct: 0.2 }]} outlook={OUTLOOK_RESPONSE} t={t} />)
    expect(screen.getByTestId('deck-run-tokens').textContent).toBe('Tokens (Company) about 0.20%')
  })
})

describe('the age of the other machine\'s account table', () => {
  const NOW = new Date(2026, 11, 12, 12, 0)
  const read = (at) => {
    applyBoardRead({ items: { books: [{ name: 'personal', items: [], accounts_read_at: at }] }, outlook: OUTLOOK_RESPONSE })
    render(<OutlookBand outlook={OUTLOOK_RESPONSE} failed={false} t={t} />)
    return screen.queryByTestId('deck-outlook-accounts-read')?.textContent ?? null
  }
  beforeEach(() => vi.spyOn(Date, 'now').mockReturnValue(NOW.getTime()))

  it('is said only when it is older than an hour', () => {
    expect(read(new Date(2026, 11, 12, 10, 30).toISOString())).toBe('The other machine\'s accounts are as of 12/12 10:30')
  })

  it('is not said within the hour', () => {
    expect(read(new Date(2026, 11, 12, 11, 30).toISOString())).toBeNull()
  })

  it('is not said for a machine that needs no other table', () => {
    expect(read(null)).toBeNull()
  })
})
