/**
 * The words the engine writes by itself, and how it writes numbers: English, unless the
 * application gives its own with `setEngineTexts` (FloorMesh's web client gives the person's
 * language, ADR-0074). Each text is asked for when the engine writes it, never kept, so an
 * application whose texts follow its language shows a change at the next label.
 */

export interface EngineTexts {
  /** `value` with exactly `digits` decimals, as the language writes it: `3.20`, `3,20`. */
  number(value: number, digits: number): string
  /** A link drawn on the map, by its kind and length in metres: `ethernet · 12.5 m`. */
  link(kind: string, metres: string): string
  /** How many entities a container holds, and the worst of their states. */
  inside(count: number, severity: string | null): string
  /** A vertical handle in the editor: a height, a base or a sill, in metres. */
  handle(what: 'height' | 'base' | 'sill', metres: string): string
  /** A rack's handle of levels. */
  levels(n: number): string
  /** A wall's face being pulled: its top, a segment's, its thickness, its end, its side. */
  wallTop(metres: string): string
  segmentTop(n: number, metres: string): string
  thickness(metres: string): string
  length(metres: string): string
  moved(metres: string): string
  /** Where a pulled face or top stops: the floor above, the wall's own top, a segment's
   * top, where it was, another wall, another face. */
  floorAbove(): string
  theWall(): string
  segment(n: number): string
  whereItWas(): string
  aWall(): string
  aFace(): string
  /** A length drawn along an arc. */
  arc(): string
  /** The hint on a length shown while drawing. */
  typeLength(): string
  /** Stairs or a ramp being drawn: what they come to, or why they cannot be drawn here. */
  slope(percent: string, runs: number): string
  risers(n: number, riser: string, going: string): string
  noFloorAbove(): string
  noRoomToSlope(): string
  noRoomForFlight(): string
  tooSteep(length: string): string
  /** Why an entity cannot be put here by hand. */
  onlyOnFloors(floors: readonly string[]): string
  onlyInZones(types: readonly string[]): string
  /** What is wrong with the devices in a cabinet's units (`units`: `U3–U5`). */
  doesNotFit(id: string, units: string, count: number): string
  shareUnits(a: string, b: string, units: string): string
  /** A new id refused. */
  idRule(): string
  idTaken(id: string): string
  /** A rack's pattern of codes, and codes given by hand. */
  patternEmpty(): string
  patternUnknownPart(name: string, parts: string): string
  patternFormat(part: string): string
  patternBrace(): string
  patternNoPart(): string
  codesNotList(value: string): string
  codeNotSlot(item: string): string
  codeNoSlot(slot: string, code: string): string
  codeTooLong(code: string, max: number): string
  codesShared(codes: string, more: number): string
  /** A 3D model's file refused. */
  meshEmpty(): string
  meshMixed(): string
}

const or = (values: readonly string[]) => values.join(' or ')

/** The engine's own words. */
export const ENGLISH: EngineTexts = {
  number: (value, digits) => value.toFixed(digits),
  link: (kind, metres) => `${kind} · ${metres} m`,
  inside: (count, severity) => `${count} inside${severity ? `, ${severity}` : ''}`,
  handle: (what, metres) => `${what} ${metres} m`,
  levels: (n) => `${n} level${n === 1 ? '' : 's'}`,
  wallTop: (metres) => `wall ${metres} m`,
  segmentTop: (n, metres) => `segment ${n} ${metres} m`,
  thickness: (metres) => `thickness ${metres} m`,
  length: (metres) => `length ${metres} m`,
  moved: (metres) => `moved ${metres} m`,
  floorAbove: () => 'floor above',
  theWall: () => 'the wall',
  segment: (n) => `segment ${n}`,
  whereItWas: () => 'where it was',
  aWall: () => 'a wall',
  aFace: () => 'a face',
  arc: () => 'arc',
  typeLength: () => 'Click to type another length',
  slope: (percent, runs) => `slope ${percent} % · ${runs} run${runs === 1 ? '' : 's'}`,
  risers: (n, riser, going) => `${n} risers · ${riser} × ${going} cm`,
  noFloorAbove: () => 'no floor above to reach',
  noRoomToSlope: () => 'no room to slope',
  noRoomForFlight: () => 'no room for a flight',
  tooSteep: (length) => `too steep: ${length} of line needed`,
  onlyOnFloors: (floors) => `only on floor ${or(floors)}`,
  onlyInZones: (types) => `only in a zone of type ${or(types)}`,
  doesNotFit: (id, units, count) => `${id} does not fit: ${units} of ${count}`,
  shareUnits: (a, b, units) => `${a} and ${b} share ${units}`,
  idRule: () => 'letters, digits and . _ : - (starting with a letter or digit)',
  idTaken: (id) => `${id} is already used in this sketch`,
  patternEmpty: () => 'the pattern is empty',
  patternUnknownPart: (name, parts) => `unknown part {${name}}: use ${parts}`,
  patternFormat: (part) => `${part}: a format is 0N (zero-padded) or A (letters)`,
  patternBrace: () => 'a brace outside a part: parts are like {level} or {column:02}',
  patternNoPart: () => 'the pattern has no part: every slot would get the same code',
  codesNotList: (value) => `codes: ${value} is not a list`,
  codeNotSlot: (item) => `codes: '${item}' is not bay/level/slot/side=code`,
  codeNoSlot: (slot, code) => `no slot ${slot} for its code '${code}'`,
  codeTooLong: (code, max) => `code '${code}'... longer than ${max} characters: left out`,
  codesShared: (codes, more) =>
    `codes given to several slots: ${codes}${more ? ` and ${more} more` : ''}`,
  meshEmpty: () => 'the mesh file has no geometry',
  meshMixed: () => 'the mesh file mixes incompatible geometries',
}

let current: EngineTexts = ENGLISH

/** The texts the engine writes with now. */
export function texts(): EngineTexts {
  return current
}

/** Gives the engine an application's words; those it does not give stay English. */
export function setEngineTexts(given: Partial<EngineTexts>): void {
  current = { ...ENGLISH, ...given }
}
