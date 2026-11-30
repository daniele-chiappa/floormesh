#!/usr/bin/env node
// Whether the whole acceptance suite passed on a commit (the release workflow): a run of
// ci.yml at that commit, started by a push to main, each night or on demand rather than
// by a pull request (which runs only the gates), whose `e2e` job (after the gates)
// finished green.
//
//   node scripts/full-suite-passed.mjs <commit sha>
//
// GITEA_URL, GITEA_REPOSITORY (owner/name) and GITEA_TOKEN (one that reads the
// repository's Actions runs) say where and as whom.
//
// It reads the jobs (`/actions/tasks`), not the runs: Gitea's runs say "push" for the
// night's run, the event of the push that scheduled it, while its jobs say "schedule".
const [sha] = process.argv.slice(2)
const { GITEA_URL, GITEA_REPOSITORY, GITEA_TOKEN } = process.env
if (!sha || !GITEA_URL || !GITEA_REPOSITORY || !GITEA_TOKEN) {
  console.error('usage: full-suite-passed.mjs <commit sha>, with GITEA_URL,')
  console.error('GITEA_REPOSITORY and GITEA_TOKEN in the environment')
  process.exit(2)
}
const api = `${GITEA_URL.replace(/\/$/, '')}/api/v1/repos/${GITEA_REPOSITORY}`
const WHOLE = new Set(['push', 'schedule', 'workflow_dispatch'])
const PAGE = 50
const PAGES = 6 // the latest 300 jobs, newest first: a tag follows its run closely

const jobs = []
for (let page = 1; page <= PAGES; page++) {
  // Gitea ignores `limit` without `page`.
  const response = await fetch(`${api}/actions/tasks?page=${page}&limit=${PAGE}`, {
    headers: { Authorization: `token ${GITEA_TOKEN}` },
  })
  if (!response.ok) {
    console.error(`GET the jobs: ${response.status} ${await response.text()}`)
    console.error('The token must read the Actions runs (secret CI_READ_TOKEN, if the workflow token cannot).')
    process.exit(1)
  }
  const batch = (await response.json()).workflow_runs ?? []
  jobs.push(...batch)
  if (batch.length < PAGE) break
}
const suites = jobs.filter(
  (job) =>
    job.head_sha === sha &&
    job.workflow_id === 'ci.yml' &&
    job.name === 'e2e' &&
    WHOLE.has(job.event),
)
const passed = suites.find((job) => job.status === 'success')
if (passed) {
  console.log(`the whole suite passed on ${sha}: run ${passed.run_number} (${passed.event})`)
} else {
  const seen = suites.map((job) => `#${job.run_number} ${job.event} ${job.status}`)
  console.error(`the whole suite has not passed on ${sha}${seen.length ? ` (${seen.join(', ')})` : ''}.`)
  console.error('Run ci.yml on demand on that commit (or wait for the night), then push the tag again.')
  process.exit(1)
}
