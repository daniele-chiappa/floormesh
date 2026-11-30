import { existsSync, readFileSync, statSync } from 'node:fs'
import { dirname, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

/** `src/`, where `@/` leads: the tests run from `frontend/`. */
const SRC = resolve(process.cwd(), 'src')

/** The modules a source imports for their values (`import type` is erased). */
function imported(file: string): string[] {
  const source = readFileSync(file, 'utf8')
  const found = [
    ...source.matchAll(/^import\s+(?!type\b)[\s\S]*?\bfrom\s+['"]([^'"]+)['"]/gm),
    ...source.matchAll(/^import\s+['"]([^'"]+)['"]/gm),
  ]
  return found.map((match) => match[1]!)
}

function resolved(from: string, specifier: string): string | null {
  const base = specifier.startsWith('@/')
    ? resolve(SRC, specifier.slice(2))
    : specifier.startsWith('.')
      ? resolve(dirname(from), specifier)
      : null
  if (!base) return null // a package
  for (const candidate of [base, `${base}.ts`, `${base}/index.ts`]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate
  }
  return null
}

describe("the web components' script", () => {
  it("carries none of the application's texts, nor vue-i18n: only its own", () => {
    const seen = new Set<string>()
    const next = [resolve(SRC, 'embed/index.ts')]
    while (next.length) {
      const file = next.pop()!
      if (seen.has(file)) continue
      seen.add(file)
      for (const specifier of imported(file)) {
        if (specifier === 'vue-i18n' || specifier === 'vue') seen.add(specifier)
        const found = resolved(file, specifier)
        if (found) next.push(found)
      }
    }
    const modules = [...seen].map((file) => (file.startsWith('/') ? relative(SRC, file) : file))
    expect(modules).toContain('locales/embed/it.ts')
    const heavy = modules.filter((m) =>
      ['i18n.ts', 'locales/en.ts', 'locales/it.ts', 'vue-i18n', 'vue'].includes(m),
    )
    expect(heavy).toEqual([])
  })
})
