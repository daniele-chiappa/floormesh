// Renders the backend's JSON Schema bundle (contracts/floormesh.schema.json)
// into TypeScript types. Shared by the generator CLI and the drift test.
import { compile, type JSONSchema } from 'json-schema-to-typescript'

export const SCHEMA_URL = new URL('../../contracts/floormesh.schema.json', import.meta.url)
export const OUTPUT_URL = new URL('../packages/contracts/src/contracts.ts', import.meta.url)

const BANNER = `/* eslint-disable */
/**
 * Generated from contracts/floormesh.schema.json by frontend/scripts/generate-contracts.ts.
 * Do not edit by hand: run scripts/generate-contracts.sh from the repository root.
 */`

type SchemaNode = { [key: string]: unknown }

function isNode(value: unknown): value is SchemaNode {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

// Adapts the bundle to what json-schema-to-typescript understands:
// - it predates JSON Schema 2020-12 and ignores `prefixItems`, so fixed-size
//   tuples such as Vec2 would become `[unknown, unknown]`: rewrite them into
//   the equivalent draft-07 `items` array;
// - it copies a `$ref` that has sibling keywords into a new, numbered type
//   (`Vec31`): drop `default`, which never affects the generated types because
//   defaulted fields are required in the serialization schema anyway.
function prepare(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(prepare)
  if (!isNode(value)) return value
  const node: SchemaNode = {}
  for (const [key, child] of Object.entries(value)) {
    if (key !== 'default') node[key] = prepare(child)
  }
  if (Array.isArray(node.prefixItems)) {
    node.items = node.prefixItems
    node.additionalItems = false
    delete node.prefixItems
  }
  return node
}

export async function renderContracts(schema: JSONSchema): Promise<string> {
  return compile(prepare(schema) as JSONSchema, 'FloorMeshContracts', {
    bannerComment: BANNER,
    unreachableDefinitions: true,
    additionalProperties: false,
    strictIndexSignatures: true,
    style: { semi: false, singleQuote: true, printWidth: 100 },
  })
}
