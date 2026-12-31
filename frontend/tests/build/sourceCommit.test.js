import { describe, it, expect } from 'vitest'
import { join } from 'node:path'
import { sourceCommitAt, sourceCommitPlugin } from '../../build/sourceCommit.js'

// The folder of this test: inside the checkout the tests run from, whose last commit is after 2020.
const HERE = import.meta.dirname
const YEAR_2020 = 1_577_836_800

describe('the commit the screen is built from', () => {
  it('is dated by the commit, in epoch seconds, and handed to the build', () => {
    const at = sourceCommitAt(HERE)
    expect(at).toBeGreaterThan(YEAR_2020)
    expect(sourceCommitPlugin(HERE).config().define.__SOURCE_COMMIT_AT__).toBe(String(at))
  })

  it('is null where git answers nothing, and the build goes on', () => {
    const nowhere = join(HERE, 'no-such-folder')
    expect(sourceCommitAt(nowhere)).toBeNull()
    expect(sourceCommitPlugin(nowhere).config().define.__SOURCE_COMMIT_AT__).toBe('null')
  })
})
