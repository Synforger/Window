import { describe, it, expect } from 'vitest'
import { createSoundHold, HELD_PIECES_MAX } from '../../../src/features/voice/soundHold.js'

describe('soundHold', () => {
  it('hands over what was held in order, then each piece as it comes', () => {
    const hold = createSoundHold()
    const heard = []
    hold.push(1)
    hold.push(2)
    hold.pieces((piece) => heard.push(piece))
    expect(heard).toEqual([1, 2])
    hold.push(3)
    expect(heard).toEqual([1, 2, 3])
  })

  it('drops the oldest pieces past the most it holds', () => {
    const hold = createSoundHold()
    for (let piece = 0; piece < HELD_PIECES_MAX + 2; piece += 1) hold.push(piece)
    const heard = []
    hold.pieces((piece) => heard.push(piece))
    expect(heard).toHaveLength(HELD_PIECES_MAX)
    expect(heard[0]).toBe(2)
  })

  it('holds nothing more once the listener has gone', () => {
    const hold = createSoundHold()
    const heard = []
    hold.pieces(() => {})()
    hold.push(1)
    hold.pieces((piece) => heard.push(piece))
    expect(heard).toEqual([])
  })
})
