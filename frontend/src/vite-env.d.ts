/// <reference types="vite/client" />

// The env variables the page reads (only VITE_* ones ever reach the browser — never put a secret here).
interface ImportMetaEnv {
  readonly VITE_TURNSTILE_SITE_KEY?: string // empty → no captcha widget (local work)
  readonly VITE_API_TARGET?: string // dev proxy target, default http://127.0.0.1:8000
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}