// @vitest-environment node
import { readFile } from 'node:fs/promises'

import { describe, expect, it } from 'vitest'

import { OUTPUT_URL, SCHEMA_URL, renderContracts } from '../../../scripts/contracts.ts'
import { DOCUMENTS_URL, VALIDATORS_URL, renderValidators } from '../../../scripts/validators.ts'

describe('generated contracts', () => {
  it('match the JSON Schema bundle (run scripts/generate-contracts.sh if not)', async () => {
    const schema = JSON.parse(await readFile(SCHEMA_URL, 'utf8'))

    expect(await renderContracts(schema)).toBe(await readFile(OUTPUT_URL, 'utf8'))
  })

  it('compiled validators match the documents schema (run scripts/generate-contracts.sh if not)', async () => {
    const documents = JSON.parse(await readFile(DOCUMENTS_URL, 'utf8'))

    expect(renderValidators(documents)).toBe(await readFile(VALIDATORS_URL, 'utf8'))
  })
})
