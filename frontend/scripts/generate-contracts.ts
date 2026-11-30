// Usage: node scripts/generate-contracts.ts [--check]
import { readFile, writeFile } from 'node:fs/promises'

import { OUTPUT_URL, SCHEMA_URL, renderContracts } from './contracts.ts'
import { DOCUMENTS_URL, VALIDATORS_URL, renderValidators } from './validators.ts'

const schema = JSON.parse(await readFile(SCHEMA_URL, 'utf8'))
const documents = JSON.parse(await readFile(DOCUMENTS_URL, 'utf8'))
const outputs: [URL, string][] = [
  [OUTPUT_URL, await renderContracts(schema)],
  [VALIDATORS_URL, renderValidators(documents)],
]

if (process.argv.includes('--check')) {
  for (const [url, rendered] of outputs) {
    const current = await readFile(url, 'utf8').catch(() => null)
    if (current !== rendered) {
      console.error(`${url.pathname} is out of date: run scripts/generate-contracts.sh`)
      process.exit(1)
    }
  }
} else {
  for (const [url, rendered] of outputs) await writeFile(url, rendered)
}
