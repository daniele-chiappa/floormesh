// Renders the checks of the documents people write (contracts/documents.schema.json)
// into a standalone module: the validators are compiled once, here, so that the browser
// runs no `new Function` and the Content-Security-Policy needs no 'unsafe-eval'.
// Shared by the generator CLI and the drift test.
import Ajv2020 from 'ajv/dist/2020.js'
import standaloneModule from 'ajv/dist/standalone/index.js'

export const DOCUMENTS_URL = new URL('../../contracts/documents.schema.json', import.meta.url)
export const VALIDATORS_URL = new URL('../src/generated/validators.js', import.meta.url)

export const DOCUMENT_KINDS = ['ViewSpec', 'SiteManifest', 'SketchDocument', 'WidgetSpec'] as const

/** Ajv's one runtime helper (string lengths in code points), inlined: no `require`. */
const UCS2LENGTH = 'require("ajv/dist/runtime/ucs2length").default'

const BANNER = `/* eslint-disable */
// Generated from contracts/documents.schema.json by frontend/scripts/generate-contracts.ts.
// Do not edit by hand: run scripts/generate-contracts.sh from the repository root.
`

type Standalone = (ajv: InstanceType<typeof Ajv2020>, refs: Record<string, string>) => string

export function renderValidators(documents: object): string {
  const ajv = new Ajv2020({
    allErrors: true,
    strict: false,
    validateFormats: false,
    code: { source: true, esm: true },
  })
  ajv.addSchema(documents, 'documents')
  const standalone = ((standaloneModule as unknown as { default?: Standalone }).default ??
    standaloneModule) as unknown as Standalone
  const refs = Object.fromEntries(DOCUMENT_KINDS.map((kind) => [kind, `documents#/$defs/${kind}`]))
  const code = standalone(ajv, refs).split(UCS2LENGTH).join('((text) => [...text].length)')
  if (code.includes('require(')) throw new Error('the validators need a runtime helper: inline it')
  return `${BANNER}${code}\n`
}
