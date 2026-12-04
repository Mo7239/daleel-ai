import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// The page calls /api/... on its OWN origin (5173) and Vite forwards it to FastAPI.
// So the refresh cookie is first-party (SameSite=Lax just works) and the Origin header
// the API checks is http://localhost:5173 — already in API__ALLOWED_ORIGINS.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) }, // works on Windows paths too
    },
    server: {
      port: 5173,
      strictPort: true, // the API allows exactly this origin: never drift to 5174
      proxy: {
        '/api': { target: env.VITE_API_TARGET || 'http://127.0.0.1:8000' },
        '/media': { target: env.VITE_API_TARGET || 'http://127.0.0.1:8000' }, // unit photos and videos
      },
    },
    test: {
      environment: 'jsdom', // a fake browser: document, location, events — React components render in it
      setupFiles: ['./src/test/setup.ts'],
      restoreMocks: true,
      projects: [
        // npm test → every *.test.ts(x). The playground is yours, run on demand: npm run playground
        { extends: true, test: { name: 'unit', include: ['src/**/*.test.{ts,tsx}'] } },
        {
          extends: true,
          test: { name: 'playground', include: ['src/playground.play.ts'], silent: false, disableConsoleIntercept: true },
        },
      ],
    },
  }
})
