import { fileURLToPath } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, type Plugin } from 'vite'

// The team dashboard: its own site on its own port (5174), its own page (staff.html), its own sign-in — the
// customer site (vite.config.ts, 5173) never ships it. Both share src/components and src/lib.
//   npx vite --config vite.staff.config.ts            the dev server: http://localhost:5174
//   npx vite build --config vite.staff.config.ts      the build: dist/team/ (staff.html is its page; build it after
//                                                     the customer site, whose build empties dist/)
// Like the customer site, /api goes through this server, so the staff refresh cookie stays first-party; the API
// must list http://localhost:5174 in API__ALLOWED_ORIGINS.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_API_TARGET || 'http://127.0.0.1:8000'
  return {
    plugins: [react(), tailwindcss(), staffPage()],
    // its own pre-bundled dependencies: sharing node_modules/.vite with the customer site made each dev server
    // re-bundle them on start and pull the files out from under the other (a blank customer page)
    cacheDir: 'node_modules/.vite-staff',
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: {
      port: 5174,
      strictPort: true, // the API allows exactly this origin
      proxy: { '/api': { target }, '/media': { target } },
    },
    build: {
      outDir: 'dist/team', // under dist/: ignored by git like the customer build
      rollupOptions: { input: fileURLToPath(new URL('./staff.html', import.meta.url)) },
    },
  }
})

/** Every page address of the dev server (/, /team, /login ...) answers with staff.html, never the customer site's
 *  index.html; the dashboard's router then shows the right page. /api and /media (a unit's video opened in a tab)
 *  go on to the API. */
function staffPage(): Plugin {
  return {
    name: 'daleel-staff-page',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const page = req.headers.accept?.includes('text/html') && !req.url?.startsWith('/api') && !req.url?.startsWith('/media')
        if (page) req.url = '/staff.html'
        next()
      })
    },
  }
}
