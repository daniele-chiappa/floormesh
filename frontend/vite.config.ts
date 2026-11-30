import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// In development the backend runs on its own port; proxying keeps the app
// same-origin, which is what the cookie-based session relies on.
const backend = process.env.FLOORMESH_BACKEND_URL ?? 'http://localhost:8000'
const contracts = fileURLToPath(new URL('../contracts', import.meta.url))
// The origins FloorMesh trusts to embed it (ADR-0035): in development their pages load the
// web components' modules from this server, and call the API and the WebSocket through it.
const origins = (value: string) =>
  value
    .split(',')
    .map((origin) => origin.trim())
    .filter(Boolean)
const trusted = origins(process.env.FLOORMESH_ALLOWED_ORIGINS ?? '')
// Who may frame share links (`/s/…`), as the backend says (FLOORMESH_EMBED_ORIGINS).
const embedders = origins(process.env.FLOORMESH_EMBED_ORIGINS ?? '*')

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    {
      // The contracts are outside the root: watch their folder, or a schema generated
      // again may not reach the editors until the dev server restarts.
      name: 'watch-contracts',
      configureServer(server) {
        server.watcher.add(contracts)
      },
    },
    {
      // Who may frame the pages, as the backend says in production (api/web.py): its own
      // pages and the trusted origins', share links the embedders' too.
      name: 'frame-ancestors',
      configureServer(server) {
        const own = `frame-ancestors ${["'self'", ...trusted].join(' ')}`
        const shared = `frame-ancestors ${["'self'", ...embedders].join(' ')}`
        server.middlewares.use((request, response, next) => {
          const policy = request.url?.startsWith('/s/') ? shared : own
          response.setHeader('Content-Security-Policy', policy)
          next()
        })
      },
    },
    {
      // The web components' module (docs/embedding.md), from their sources: the build
      // makes it with vite.embed.config.ts.
      name: 'embed-module',
      configureServer(server) {
        server.middlewares.use('/embed/v1/floormesh.js', (_request, response) => {
          response.setHeader('Content-Type', 'text/javascript')
          response.end("export * from '/src/embed/index.ts'\n")
        })
      },
    },
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    // The map pages (loaded on demand) bring Three.js's WebGPU build: about 1 MB,
    // 300 kB gzipped. The rest of the application stays small.
    chunkSizeWarningLimit: 1200,
  },
  server: {
    // `frontend` is the service name in the dev compose (acceptance runs inside the network);
    // `site`, CI's front that puts the example intranet on FloorMesh's site (deploy/ci).
    allowedHosts: ['frontend', 'site'],
    // Trusted pages read the modules and call the API with the session, as the backend
    // lets them (api/cors.py); others are refused, as by default.
    ...(trusted.length ? { cors: { origin: trusted, credentials: true } } : {}),
    fs: {
      // The editors validate documents against contracts/documents.schema.json.
      allow: ['.', contracts],
    },
    // The acceptance suite writes its traces and report here while it runs: HTML files
    // among them would make every open page reload, in the middle of the suite's tests.
    watch: { ignored: ['**/e2e-results/**', '**/e2e-report/**'] },
    // The browser's Host goes through (a string target would change it to the
    // backend's): the backend makes addresses from it, like the redirect URI it gives
    // an identity provider.
    proxy: {
      // `ws`: the map editor's agent talks on /api/maps/{slug}/agent (ADR-0071).
      '/api': { target: backend, changeOrigin: false, ws: true },
      '/health': { target: backend, changeOrigin: false },
      '/graphql': { target: backend, changeOrigin: false },
      '/mcp': { target: backend, changeOrigin: false },
      '/ws': { target: backend, ws: true },
    },
  },
})
