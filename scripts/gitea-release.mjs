#!/usr/bin/env node
// A release on Gitea for a tag, with its notes and files (the release workflow).
//
//   node scripts/gitea-release.mjs <tag> <notes.md> [file...]
//
// GITEA_URL (e.g. https://gitea.example.com), GITEA_REPOSITORY (owner/name) and
// GITEA_TOKEN (the workflow's own token) say where and as whom. A release that exists
// already is kept, and gets the files it lacks.
import { readFile } from 'node:fs/promises'
import { basename } from 'node:path'

const [tag, notesFile, ...files] = process.argv.slice(2)
const { GITEA_URL, GITEA_REPOSITORY, GITEA_TOKEN } = process.env
if (!tag || !notesFile || !GITEA_URL || !GITEA_REPOSITORY || !GITEA_TOKEN) {
  console.error('usage: gitea-release.mjs <tag> <notes.md> [file...], with GITEA_URL,')
  console.error('GITEA_REPOSITORY and GITEA_TOKEN in the environment')
  process.exit(2)
}
const api = `${GITEA_URL.replace(/\/$/, '')}/api/v1/repos/${GITEA_REPOSITORY}`
const headers = { Authorization: `token ${GITEA_TOKEN}` }

async function call(method, path, body) {
  const form = body instanceof FormData
  const response = await fetch(`${api}${path}`, {
    method,
    headers: form ? headers : { ...headers, 'Content-Type': 'application/json' },
    body: form ? body : JSON.stringify(body),
  })
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status} ${await response.text()}`)
  return response.json()
}

// Made again for its tag (the workflow run again, once the registry took the image), the
// release is kept and gets the files it lacks.
async function existing() {
  const response = await fetch(`${api}/releases/tags/${encodeURIComponent(tag)}`, { headers })
  if (response.status === 404) return null
  if (!response.ok) throw new Error(`GET the release of ${tag}: ${response.status}`)
  return response.json()
}

const notes = await readFile(notesFile, 'utf8')
const release =
  (await existing()) ??
  (await call('POST', '/releases', {
    tag_name: tag,
    name: tag,
    body: notes,
    draft: false,
    prerelease: tag.startsWith('v0.'),
  }))
const attached = new Set((release.assets ?? []).map((asset) => asset.name))
for (const file of files) {
  if (attached.has(basename(file))) continue
  const form = new FormData()
  form.append('attachment', new Blob([await readFile(file)]), basename(file))
  await call('POST', `/releases/${release.id}/assets?name=${encodeURIComponent(basename(file))}`, form)
}
console.log(`released ${tag}: ${release.html_url} (${files.length} files)`)
