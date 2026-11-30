import { describe, expect, it } from 'vitest'

import type { RackStructure } from '@floormesh/contracts'
import {
  at,
  bayCount,
  codeSettingsOf,
  formatPart,
  locationCodes,
  parsePattern,
  parsePositions,
  PatternError,
  slotIndex,
  type CodeSettings,
  bayLines,
  corners,
  heightsOf,
  layoutOf,
  levelBottoms,
  MAX_BAYS,
  rackStructure,
  runOfRing,
  runOfSegment,
  structureOf,
} from '../racks'

// The same cases as the server's tests (backend/tests/mapping/test_racks.py): the
// editor's preview must cut racks as the build does.
describe('structured racks (ADR-0040)', () => {
  it('centre a segment’s run on it', () => {
    expect(runOfSegment([0, 0], [10, 0], 1)).toEqual({
      origin: [0, -0.5],
      theta: 0,
      length: 10,
      depth: 1,
    })
    expect(runOfSegment([1, 1], [1, 1], 1)).toBeNull()
    // Up the y axis: its left is -x, so the run starts half its depth to the right.
    const up = runOfSegment([0, 0], [0, 10], 2.4)!
    expect(up.origin).toEqual([1.2, 0])
    expect(up.theta).toBeCloseTo(Math.PI / 2)
  })

  it('run a footprint along its longest edge, whichever way it is drawn', () => {
    const along = [
      [0, 0],
      [10, 0],
      [10, 1],
      [0, 1],
    ] as const
    expect(runOfRing(along)).toEqual({ origin: [0, 0], theta: 0, length: 10, depth: 1 })
    expect(runOfRing([...along].reverse())).toEqual({
      origin: [0, 0],
      theta: 0,
      length: 10,
      depth: 1,
    })
    const upright = runOfRing([
      [0, 0],
      [1, 0],
      [1, 10],
      [0, 10],
      [0, 0],
    ])!
    expect(upright.origin).toEqual([1, 0])
    expect(upright.theta).toBeCloseTo(Math.PI / 2)
    // A footprint turned by 30°: its run keeps the turn.
    const turn = Math.PI / 6
    const turned = corners({ origin: [0, 0], theta: turn, length: 8, depth: 2 })
    const run = runOfRing(turned)!
    expect(run.theta).toBeCloseTo(turn)
    expect([run.length, run.depth]).toEqual([8, 2])
  })

  it('count bays, levels and their limits as the server does', () => {
    expect(levelBottoms([1.5, 1.2, 1.2])).toEqual({ bottoms: [0, 1.5, 2.7], height: 3.9 })
    expect(bayCount(28, 2.7)).toBe(10)
    expect(bayCount(1, 2.7)).toBe(1)
    expect(bayCount(6.75, 2.7)).toBe(3) // halves round up, on both sides
    expect(bayCount(5000, 1)).toBe(MAX_BAYS)
  })

  it('read a sketch rack’s settings, ignoring those the generator ignores', () => {
    expect(layoutOf({ levels: 3, level_height: 1.2 })).toBeNull() // a plain rack
    expect(layoutOf({ type: 'drive-in' })).toBeNull()
    expect(layoutOf({ type: 'shelving', levels: 2, level_height: 1 })).toEqual({
      type: 'shelving',
      bayWidth: 1,
      slots: 1,
      sides: 1,
      heights: [1, 1],
    })
    expect(
      layoutOf({ level_heights: '1.6, 1.4', slots_per_bay: 2.5, double_sided: 'yes' }),
    ).toEqual({ type: 'pallet', bayWidth: 2.7, slots: 1, sides: 2, heights: [1.6, 1.4] })
    expect(heightsOf([1.5, 0])).toBeNull()
    expect(heightsOf('1.5 1.2;1')).toEqual([1.5, 1.2, 1])
  })

  it('make the structure the server makes, and draw its bays', () => {
    const run = runOfRing([
      [2, 0],
      [30, 0],
      [30, 1.1],
      [2, 1.1],
    ])!
    const structure = structureOf(run, {
      type: 'pallet',
      bayWidth: 2.7,
      slots: 3,
      sides: 2,
      heights: [1.5, 1.2, 1.2],
    })
    expect(structure).toEqual({
      type: 'pallet',
      origin: [2, 0],
      theta: 0,
      length: 28,
      depth: 1.1,
      bays: 10,
      slots: 3,
      sides: 2,
      levels: [0, 1.5, 2.7],
      codes: [],
    })
    expect(rackStructure({ structure })).toEqual(structure)
    expect(rackStructure({ structure: { ...structure, sides: 3 } })).toBeNull()
    expect(rackStructure({ levels: 3 })).toBeNull()

    const lines = bayLines(structure)
    expect(lines).toHaveLength(9 + 1) // between ten bays, and the spine
    expect(lines[0]).toEqual([
      [4.8, 0],
      [4.8, 1.1],
    ])
    expect(lines[9]![0]).toEqual([2, 0.55])
    expect(at(structure, 28, 1.1)).toEqual([30, 1.1])
  })
})

// The server's codes, case by case (backend/tests/mapping/test_racks.py, TestCodes).
describe('location codes (ADR-0040)', () => {
  const structure = { bays: 3, slots: 2, sides: 2, levels: [0, 1.5] } as unknown as RackStructure
  const settings = (pattern: string, more: Partial<CodeSettings> = {}): CodeSettings => ({
    pattern,
    aisle: '',
    aisleB: null,
    numbering: 'forward',
    firstColumn: 1,
    columnStep: 1,
    firstLevel: 1,
    firstSlot: 1,
    positions: new Map(),
    ...more,
  })
  const codes = (pattern: string, more: Partial<CodeSettings> = {}) =>
    locationCodes(structure, settings(pattern, more), 'R1').codes
  const at = (all: string[], bay: number, slot: number, side = 0) =>
    all[slotIndex(structure, bay, 0, slot, side)]

  it('put parts and formats in order', () => {
    const all = codes('{aisle:02}-{column:02}-{level:A}{slot}', { aisle: '3', aisleB: '4' })
    expect(all).toHaveLength(24)
    expect(all.slice(0, 4)).toEqual(['03-01-A1', '03-01-A2', '03-01-B1', '03-01-B2'])
    expect(all[slotIndex(structure, 2, 1, 0, 0)]).toBe('03-03-B1')
    expect(all[slotIndex(structure, 0, 0, 0, 1)]).toBe('04-01-A1')
  })

  it('count backwards, round the rack, odd and even', () => {
    const reverse = codes('{column}{slot}', { numbering: 'reverse' })
    const serpentine = codes('{column}{slot}/{side:A}', { numbering: 'serpentine' })
    const odd = codes('{column:02}-{level}-{slot}', { columnStep: 2 })
    const even = codes('{column:02}', { firstColumn: 2, columnStep: 2, firstLevel: 0 })
    expect([at(reverse, 0, 0), at(reverse, 2, 1)]).toEqual(['32', '11'])
    expect([at(serpentine, 0, 0), at(serpentine, 2, 1)]).toEqual(['11/A', '32/A'])
    expect([at(serpentine, 2, 1, 1), at(serpentine, 0, 0, 1)]).toEqual(['41/B', '62/B'])
    expect([0, 1, 2].map((bay) => at(odd, bay, 0))).toEqual(['01-1-1', '03-1-1', '05-1-1'])
    expect([...new Set(even)].sort()).toEqual(['02', '04', '06'])
  })

  it('leave optional parts out, and write letters', () => {
    const single = { ...structure, slots: 1, sides: 1 } as RackStructure
    const { codes: all } = locationCodes(
      single,
      settings('{rack}-{bay}{slot?}{side?}{aisle?}'),
      'R1',
    )
    expect(all.slice(0, 2)).toEqual(['R1-1', 'R1-1'])
    expect([1, 26, 27, 52, 703].map((n) => formatPart(n, 'A'))).toEqual([
      'A',
      'Z',
      'AA',
      'AZ',
      'AAA',
    ])
    expect(formatPart(-5, '03')).toBe('-05')
  })

  it('keep codes set by hand, and slots without a location', () => {
    const { positions, problems } = parsePositions('2/1/2/2=DOCK-7; 1/2/1=; 9/1/1/1=X; bad')
    const { codes: all, problems: said } = locationCodes(
      structure,
      settings('{column}{level}{slot}{side}', { positions }),
      'R1',
    )
    expect(problems).toEqual(["codes: ' bad' is not bay/level/slot/side=code"])
    expect(all[slotIndex(structure, 1, 0, 1, 1)]).toBe('DOCK-7')
    expect(all[slotIndex(structure, 0, 1, 0, 0)]).toBe('')
    expect(said).toEqual([])
  })

  it('say what is wrong', () => {
    for (const [pattern, wrong] of [
      ['', 'empty'],
      ['{row}-{level}', 'unknown part {row}'],
      ['{level:3}', 'a format is'],
      ['{level}}', 'a brace outside'],
      ['A-01', 'no part'],
    ] as const) {
      expect(() => parsePattern(pattern)).toThrow(PatternError)
      expect(() => parsePattern(pattern)).toThrow(wrong)
    }
    expect(locationCodes(structure, settings('{column}'), 'R1').problems).toEqual([
      "codes given to several slots: '1', '2', '3'",
    ])
    const long = locationCodes(
      structure,
      settings('{aisle}{column}{level}{slot}{side}', { aisle: 'X'.repeat(70) }),
      'R',
    )
    expect(long.problems[0]).toMatch(/^code 'X{20}'\.\.\. longer than 64/)
  })

  it('read a sketch rack’s settings as the generator does', () => {
    expect(codeSettingsOf({ type: 'pallet' })).toBeNull()
    expect(
      codeSettingsOf({
        code_pattern: '{aisle}-{column}',
        aisle: 7,
        numbering: 'sideways',
        column_step: 0,
        first_level: 0,
        codes: ['1/2/1=TOP'],
      }),
    ).toEqual({
      pattern: '{aisle}-{column}',
      aisle: '7',
      aisleB: null,
      numbering: 'forward',
      firstColumn: 1,
      columnStep: 1,
      firstLevel: 0,
      firstSlot: 1,
      positions: new Map([['1/2/1/1', 'TOP']]),
    })
  })
})
