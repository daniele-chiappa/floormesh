/**
 * Acceptance suite: each iteration's criteria, against a running stack.
 *
 *   docker compose up -d
 *   docker compose run --rm tools scripts/acceptance.sh
 *
 * FLOORMESH_E2E_BASE_URL   the web client, as the browser reaches it (default http://localhost:5173)
 * FLOORMESH_E2E_MQTT_URL   the broker, as the tests reach it (default mqtt://localhost:1883)
 * PW_TEST_CONNECT_WS_ENDPOINT  a remote browser (e.g. a shared `playwright run-server`);
 *                          without it, locally installed browsers are used.
 */
import { defineConfig } from '@playwright/test'

const wsEndpoint = process.env.PW_TEST_CONNECT_WS_ENDPOINT
const baseURL = process.env.FLOORMESH_E2E_BASE_URL ?? 'http://localhost:5173'
const site = process.env.FLOORMESH_E2E_SITE_URL ?? baseURL
// Popups that events open by themselves (the demo's AGVs entering danger zones) would take
// the place of what a test opened, or cover what it clicks: off in every browser of the
// suite, on in the tests of them (`autoOpen` in e2e/support.ts).
const origins = [...new Set([new URL(baseURL).origin, new URL(site).origin])].map((origin) => ({
  origin,
  localStorage: [{ name: 'floormesh.auto-open', value: 'off' }],
}))

export default defineConfig({
  testDir: 'e2e',
  // The simulator's AGVs take a couple of minutes to show every behaviour.
  timeout: 240_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  // In CI once more: the runner's machine is shared, and a test slower than its wait
  // there passes the second time. A test that fails twice is a failure.
  retries: process.env.CI ? 1 : 0,
  // In CI the suite stops itself before the job's 110 minutes, so the report is written
  // and the steps after it still keep the logs and stop the stack.
  globalTimeout: process.env.CI ? 100 * 60_000 : 0,
  reporter: [['list'], ['html', { outputFolder: 'e2e-report', open: 'never' }]],
  outputDir: 'e2e-results',
  use: {
    baseURL,
    storageState: { cookies: [], origins },
    // An action or a page that never comes says so within half a minute, where it waits,
    // instead of holding the test until its timeout.
    actionTimeout: 30_000,
    navigationTimeout: 30_000,
    viewport: { width: 1280, height: 800 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    ...(wsEndpoint ? { connectOptions: { wsEndpoint } } : {}),
  },
})
