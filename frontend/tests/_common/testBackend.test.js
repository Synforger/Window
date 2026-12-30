// The address the tests give the API (`env` in vitest.config.js): a request a test forgot to stub must reach no backend, the one in use on this machine least of all.
import { describe, expect, it } from 'vitest'

import { API_BASE } from '../../src/_common/constants.js'

const FETCH_REFUSES_PORT = '9'

describe('the backend of the tests', () => {
  it('is an address no request can reach', async () => {
    expect(new URL(API_BASE).port).toBe(FETCH_REFUSES_PORT)
    await expect(fetch(`${API_BASE}/healthz`)).rejects.toMatchObject({ cause: { message: 'bad port' } })
  })
})
