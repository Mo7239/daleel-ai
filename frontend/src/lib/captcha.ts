// Cloudflare Turnstile: loads the script ONCE for the whole app and exposes the tiny part of its API we use.
// The site key comes from VITE_TURNSTILE_SITE_KEY. Empty → captcha is off (local work with CAPTCHA__ENABLED=false):
// pages then send no token, and the API (with NoCaptcha) lets the request through.

const SCRIPT_URL = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

/** Input of turnstile.render(...) — only the options we use. */
export type TurnstileOptions = {
  sitekey: string
  callback: (token: string) => void
  'expired-callback'?: () => void // a token lives ~5 minutes
  'error-callback'?: () => void
  theme?: 'dark' | 'light' | 'auto'
  language?: string
  size?: 'normal' | 'flexible' | 'compact'
}

export type TurnstileApi = {
  render: (container: HTMLElement, options: TurnstileOptions) => string
  reset: (widgetId: string) => void
  remove: (widgetId: string) => void
}

declare global {
  interface Window {
    turnstile?: TurnstileApi
  }
}

export const turnstileSiteKey: string = import.meta.env.VITE_TURNSTILE_SITE_KEY ?? ''
export const captchaEnabled = turnstileSiteKey !== ''

let loading: Promise<TurnstileApi> | null = null

/** Resolves with window.turnstile once the script is ready. Shared by every widget on every page. */
export function loadTurnstile(): Promise<TurnstileApi> {
  if (window.turnstile) return Promise.resolve(window.turnstile)
  loading ??= new Promise<TurnstileApi>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = SCRIPT_URL
    script.async = true
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error('turnstile missing')))
    script.onerror = () => {
      loading = null // allow a retry (e.g. the network came back)
      script.remove()
      reject(new Error('turnstile script failed to load'))
    }
    document.head.appendChild(script)
  })
  return loading
}