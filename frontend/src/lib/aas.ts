/**
 * Asset Administration Shells as an entity's window shows them (ADR-0049): the
 * submodels of IDTA's templates people look for first, the digital nameplate
 * (02006), technical data (02003) and handover documentation (02004), and any
 * other as rows. Submodels come as the AAS JSON of the metamodel v3 (IDTA-01001).
 */

/** An element of a submodel, as AAS JSON: what is read of it. */
export interface AasElement {
  modelType?: string
  idShort?: string
  value?: unknown
  contentType?: string
  min?: string
  max?: string
  valueType?: string
  statements?: AasElement[]
  displayName?: LangString[]
  semanticId?: { keys?: { value?: string }[] }
}

export interface AasSubmodel extends AasElement {
  id?: string
  submodelElements?: AasElement[]
}

interface LangString {
  language?: string
  text?: string
}

export type SubmodelKind = 'nameplate' | 'technical' | 'documentation' | 'other'

/** A row of a submodel: a value, a file or a group of rows, at a depth. */
export interface AasRow {
  depth: number
  label: string
  value: string | null
  file: { path: string; contentType: string } | null
  group: boolean
}

export interface AasDocument {
  title: string
  files: { path: string; contentType: string }[]
}

const MAX_ROWS = 500

/** The submodels of an environment (`{assetAdministrationShells, submodels}`). */
export function submodelsOf(environment: Record<string, unknown>): AasSubmodel[] {
  const submodels = environment.submodels
  return Array.isArray(submodels)
    ? submodels.filter((s): s is AasSubmodel => typeof s === 'object' && s !== null)
    : []
}

function semantic(element: AasElement): string {
  return element.semanticId?.keys?.[0]?.value ?? ''
}

/** Which of IDTA's templates a submodel follows, by its semantic id or its name. */
export function kindOf(submodel: AasSubmodel): SubmodelKind {
  const said = `${semantic(submodel)} ${submodel.idShort ?? ''}`.toLowerCase()
  if (said.includes('nameplate')) return 'nameplate'
  if (said.includes('technicaldata')) return 'technical'
  if (said.includes('documentation') || said.includes('ahf578') || said.includes('2770'))
    return 'documentation'
  return 'other'
}

const ORDER: Record<SubmodelKind, number> = {
  nameplate: 0,
  technical: 1,
  documentation: 2,
  other: 3,
}

/** Nameplate first, then technical data, documentation and the others as they come. */
export function ordered(submodels: AasSubmodel[]): AasSubmodel[] {
  return submodels
    .map((submodel, index) => ({ submodel, index }))
    .sort((a, b) => ORDER[kindOf(a.submodel)] - ORDER[kindOf(b.submodel)] || a.index - b.index)
    .map((s) => s.submodel)
}

/** The reader's languages, preferred first, as tags lowercased with `-` (`de-ch`). */
export type Languages = readonly string[]

function tag(language: string): string {
  return language.trim().replace(/_/g, '-').toLowerCase()
}

/** The languages a browser says its reader prefers, in order (none without one). */
export function readerLanguages(
  from: { language?: string; languages?: readonly string[] } | undefined = globalThis.navigator,
): string[] {
  const listed = from?.languages?.length ? from.languages : from?.language ? [from.language] : []
  return listed.map(tag).filter(Boolean)
}

/** A text in one of several languages: in the first of `languages` it has (with that
 * tag, else another of the same language: `de-DE` for `de-ch`), else in English, else
 * the first. */
export function text(value: unknown, languages: Languages): string | null {
  if (!Array.isArray(value)) return null
  const texts = value
    .filter(
      (v): v is LangString & { text: string } =>
        typeof v === 'object' && v !== null && typeof v.text === 'string',
    )
    .map((t) => ({ tag: tag(t.language ?? ''), text: t.text }))
  const primary = (t: string) => t.split('-')[0]
  for (const wanted of languages.includes('en') ? languages : [...languages, 'en']) {
    const found =
      texts.find((t) => t.tag === wanted) ?? texts.find((t) => primary(t.tag) === primary(wanted))
    if (found) return found.text
  }
  return texts[0]?.text ?? null
}

/** An element's name for people: its display name, or its idShort spaced out. */
export function label(element: AasElement, languages: Languages, index = 0): string {
  const shown = text(element.displayName, languages)
  if (shown) return shown
  const name = element.idShort
  if (!name) return `#${index + 1}`
  const words = name
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/_/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .map((word, i) => (i === 0 || /^[A-Z0-9]{2,}$/.test(word) ? word : word.toLowerCase()))
  const spaced = words.join(' ')
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

function children(element: AasElement): AasElement[] | null {
  const kind = element.modelType
  if (kind === 'SubmodelElementCollection' || kind === 'SubmodelElementList') {
    return Array.isArray(element.value) ? (element.value as AasElement[]) : []
  }
  if (kind === 'Entity') return element.statements ?? []
  return null
}

/** What an element says, as text: `null` for one with nothing to show. */
export function valueOf(element: AasElement, languages: Languages): string | null {
  switch (element.modelType) {
    case 'Property':
      return element.value === undefined || element.value === null || element.value === ''
        ? null
        : String(element.value)
    case 'MultiLanguageProperty':
      return text(element.value, languages)
    case 'Range':
      if (element.min === undefined && element.max === undefined) return null
      return `${element.min ?? '…'} – ${element.max ?? '…'}`
    case 'ReferenceElement': {
      const keys = (element.value as { keys?: { value?: string }[] } | undefined)?.keys ?? []
      return keys.length ? keys.map((k) => k.value ?? '').join(' / ') : null
    }
    case 'Blob':
      return element.contentType ? `(${element.contentType} data)` : '(data)'
    default:
      return null
  }
}

/** A submodel as rows, its groups' rows under them (at most 500). */
export function rows(
  elements: AasElement[] | undefined,
  languages: Languages,
  depth = 0,
  into: AasRow[] = [],
): AasRow[] {
  for (const [index, element] of (elements ?? []).entries()) {
    if (into.length >= MAX_ROWS) break
    if (typeof element !== 'object' || element === null) continue
    const inner = children(element)
    if (inner) {
      const name = label(element, languages, index)
      into.push({ depth, label: name, value: null, file: null, group: true })
      rows(inner, languages, depth + 1, into)
      continue
    }
    const file =
      element.modelType === 'File' && typeof element.value === 'string' && element.value
        ? { path: element.value, contentType: element.contentType ?? '' }
        : null
    const value = valueOf(element, languages)
    if (file || value !== null) {
      into.push({ depth, label: label(element, languages, index), value, file, group: false })
    }
  }
  return into
}

/** What the asset is, as its nameplate names it (`MC-500 machining centre`). */
export function designation(submodels: AasSubmodel[], languages: Languages): string | null {
  const nameplate = submodels.find((s) => kindOf(s) === 'nameplate')
  const element = nameplate?.submodelElements?.find(
    (e) => e.idShort === 'ManufacturerProductDesignation',
  )
  return element ? valueOf(element, languages) : null
}

/** The documents of a handover documentation: each one's title and files (at most 500). */
export function documents(submodel: AasSubmodel, languages: Languages): AasDocument[] {
  const found: AasDocument[] = []
  const walk = (elements: AasElement[]): AasElement[] =>
    elements.flatMap((e) => [e, ...walk(children(e) ?? [])])
  for (const [index, element] of (submodel.submodelElements ?? []).entries()) {
    if (found.length >= MAX_ROWS) break
    const inner = children(element)
    if (!inner) continue
    const all = walk(inner)
    const files = all.flatMap((e) =>
      e.modelType === 'File' && typeof e.value === 'string' && e.value
        ? [{ path: e.value, contentType: e.contentType ?? '' }]
        : [],
    )
    if (!files.length) continue
    const titled = all.find((e) => e.idShort === 'Title' && valueOf(e, languages))
    found.push({
      title: (titled && valueOf(titled, languages)) ?? label(element, languages, index),
      files,
    })
  }
  return found
}

/** How a file is reached: through the server when the shell holds it, at its URL when
 * it is one, or not at all. */
export function fileLink(
  path: string,
  held: ReadonlySet<string>,
  served: (path: string) => string,
): string | null {
  if (held.has(path)) return served(path)
  return /^https?:\/\//i.test(path) ? path : null
}

/** A file's name, from its path. */
export function fileName(path: string): string {
  return path.split(/[/\\]/).pop() || path
}

export function isImage(contentType: string): boolean {
  return /^image\/(png|jpeg|gif|webp)$/i.test(contentType)
}

/** An id as the AAS API puts it in a path: base64url of its UTF-8, without padding. */
export function encodeId(id: string): string {
  const bytes = new TextEncoder().encode(id)
  let binary = ''
  for (const b of bytes) binary += String.fromCharCode(b)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}
