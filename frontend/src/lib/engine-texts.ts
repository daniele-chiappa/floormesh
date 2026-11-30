/**
 * The engine's words in the person's language (ADR-0074): the engine writes measures, hints
 * and refusals by itself, in English unless told otherwise. These ask vue-i18n each time the
 * engine writes, so they follow a change of language without being given again.
 */
import { setEngineTexts, type EngineTexts } from '@floormesh/engine'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

const t = (key: string, values: Record<string, unknown> = {}, plural?: number): string =>
  plural === undefined
    ? i18n.global.t(`engine.${key}`, values)
    : i18n.global.t(`engine.${key}`, values, plural)

/** `a`, `a or b`, `a or b or c`, in the language's word. */
const or = (values: readonly string[]): string => values.join(` ${t('or')} `)

export const ENGINE_TEXTS: EngineTexts = {
  number: (value, digits) =>
    formatNumber(value, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
      useGrouping: false,
    }),
  link: (kind, metres) => t('link', { kind, metres }),
  inside: (count, severity) =>
    severity ? t('insideSeverity', { count, severity }) : t('inside', { count }),
  handle: (what, metres) => t(`handles.${what}`, { metres }),
  levels: (n) => t('levels', { n }, n),
  wallTop: (metres) => t('wallTop', { metres }),
  segmentTop: (n, metres) => t('segmentTop', { n, metres }),
  thickness: (metres) => t('thickness', { metres }),
  length: (metres) => t('length', { metres }),
  moved: (metres) => t('moved', { metres }),
  floorAbove: () => t('floorAbove'),
  theWall: () => t('theWall'),
  segment: (n) => t('segment', { n }),
  whereItWas: () => t('whereItWas'),
  aWall: () => t('aWall'),
  aFace: () => t('aFace'),
  arc: () => t('arc'),
  typeLength: () => t('typeLength'),
  slope: (percent, runs) => t('slope', { percent, runs }, runs),
  risers: (n, riser, going) => t('risers', { n, riser, going }, n),
  noFloorAbove: () => t('noFloorAbove'),
  noRoomToSlope: () => t('noRoomToSlope'),
  noRoomForFlight: () => t('noRoomForFlight'),
  tooSteep: (length) => t('tooSteep', { length }),
  onlyOnFloors: (floors) => t('onlyOnFloors', { floors: or(floors) }, floors.length),
  onlyInZones: (types) => t('onlyInZones', { types: or(types) }),
  doesNotFit: (id, units, count) => t('doesNotFit', { id, units, count }),
  shareUnits: (a, b, units) => t('shareUnits', { a, b, units }),
  idRule: () => t('idRule'),
  idTaken: (id) => t('idTaken', { id }),
  patternEmpty: () => t('patternEmpty'),
  patternUnknownPart: (name, parts) => t('patternUnknownPart', { part: `{${name}}`, parts }),
  patternFormat: (part) => t('patternFormat', { part }),
  patternBrace: () => t('patternBrace', { level: '{level}', column: '{column:02}' }),
  patternNoPart: () => t('patternNoPart'),
  codesNotList: (value) => t('codesNotList', { value }),
  codeNotSlot: (item) => t('codeNotSlot', { item }),
  codeNoSlot: (slot, code) => t('codeNoSlot', { slot, code }),
  codeTooLong: (code, max) => t('codeTooLong', { code, max }),
  codesShared: (codes, more) =>
    more ? t('codesSharedMore', { codes, more }) : t('codesShared', { codes }),
  meshEmpty: () => t('meshEmpty'),
  meshMixed: () => t('meshMixed'),
}

/** Gives the engine the person's words; once, at start. */
export function giveEngineTexts(): void {
  setEngineTexts(ENGINE_TEXTS)
}
