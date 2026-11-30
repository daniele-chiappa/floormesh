import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'

// FloorMesh's web components for other sites' pages (docs/embedding.md): one ES module,
// /embed/v1/floormesh.js, built apart from the application and without Vue or Three.js.
// The major version of the embedding protocol is in the path.
export default defineConfig({
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  publicDir: false,
  build: {
    outDir: 'dist/embed/v1',
    emptyOutDir: true,
    lib: {
      entry: fileURLToPath(new URL('./src/embed/index.ts', import.meta.url)),
      formats: ['es'],
      fileName: () => 'floormesh.js',
    },
  },
})
