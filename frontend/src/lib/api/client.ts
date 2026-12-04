// The ONE way the page talks to the API. It owns the access token and keeps it alive:
//
//   memory only    the token is a private field — never localStorage (an XSS script can't read it there)
//   lazy restore   after a page reload the token is gone; the first request that needs it asks /refresh
//                  (the httpOnly cookie goes by itself) and continues
//   401 → refresh  a request rejected for an expired token refreshes ONCE and is sent again
//   single-flight  five requests failing together share ONE refresh: the API treats a refresh token used
//                  twice as stolen and ends the session (it forgives a 20 s overlap — we don't rely on it)
//   refresh_retry  another tab refreshed with the same cookie a moment ago: wait a little, ask again once
//
// A refresh that the API refuses (401/403) ends the session: listeners hear 'expired' (the router sends
// the user to /login). A refresh that can't reach the API, or a 5xx, does NOT end it — flaky Wi-Fi must not
// log people out.

import { ApiError, errorFromNetwork, errorFromResponse } from './errors'
import type { Access } from './types'

/** Which site this client serves: separate cookie, separate token audience, separate refresh endpoint. */
export type Site = 'web' | 'staff'

/** What listeners hear. 'expired' = the session died on its own (not a logout the user asked for). */
export type SessionEvent = 'signed-in' | 'signed-out' | 'expired'

/** Input of `new ApiClient(...)`. */
export type ClientOptions = {
  site: Site
  baseUrl?: string // default "/api/v1" (Vite proxies it to FastAPI in development)
  retryDelayMs?: number // wait before asking /refresh again after "refresh_retry"
}

/** Input of one request. */
export type RequestOptions = {
  body?: unknown // sent as JSON; a FormData (a file upload) is sent as multipart, a Blob (a recording) as its bytes
  auth?: boolean | 'optional' // true: needs the access token (Bearer). 'optional': sent when signed in, else the
  //                             request goes without it (a page anyone may see, shaped for a signed-in customer)
  captcha?: string | null // Turnstile token → X-Captcha-Token
  signal?: AbortSignal
  accept?: string // default "application/json"; a stream asks for "text/event-stream"
  keepalive?: boolean // the request may outlive the page (the last events, sent while the tab closes)
}

const REFRESH_PATH: Record<Site, string> = { web: '/auth/refresh', staff: '/staff/auth/refresh' }
const SESSION_ENDED = 'انتهت جلستك، ادخل تاني.'

export class ApiClient {
  readonly site: Site
  #base: string
  #retryDelayMs: number
  #token: string | null = null
  #refreshing: Promise<boolean> | null = null
  #listeners = new Set<(event: SessionEvent) => void>()

  constructor({ site, baseUrl = '/api/v1', retryDelayMs = 250 }: ClientOptions) {
    this.site = site
    this.#base = baseUrl
    this.#retryDelayMs = retryDelayMs
  }

  get signedIn(): boolean {
    return this.#token !== null
  }

  /** After login / verify / reset: keep the new access token. */
  setSession(access: Access): void {
    this.#token = access.access_token
    this.#emit('signed-in')
  }

  /** After logout: forget the token (the API already ended the session and cleared the cookie). */
  clear(): void {
    if (this.#token === null) return
    this.#token = null
    this.#emit('signed-out')
  }

  /** Returns the unsubscribe function (React effects call it on unmount). */
  subscribe(listener: (event: SessionEvent) => void): () => void {
    this.#listeners.add(listener)
    return () => this.#listeners.delete(listener)
  }

  get<T>(path: string, options: Omit<RequestOptions, 'body'> = {}): Promise<T> {
    return this.request<T>('GET', path, options)
  }

  post<T>(path: string, body?: unknown, options: Omit<RequestOptions, 'body'> = {}): Promise<T> {
    return this.request<T>('POST', path, { ...options, body })
  }

  async request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const response = await this.open(method, path, options)
    if (response.status === 204) return undefined as T
    return (await response.json()) as T
  }

  /** The raw response, after the token handling above — for a body read as it arrives (the chat's stream).
   *  Throws ApiError when the API refuses (4xx/5xx), so the caller only ever reads a successful body. */
  async open(method: string, path: string, options: RequestOptions = {}): Promise<Response> {
    const optional = options.auth === 'optional'
    const auth = optional ? this.#token !== null : options.auth === true // optional + no session: anonymous
    if (auth && this.#token === null && !(await this.refresh())) {
      throw new ApiError(401, 'unauthorized', SESSION_ENDED) // after a reload: no cookie, or a dead one
    }
    const sentWith = this.#token
    let response = await this.#send(method, path, options, auth)
    if (response.status === 401 && auth) {
      // someone else may have refreshed while this request was in flight: then just send it again
      const fresh = this.#token !== null && this.#token !== sentWith ? true : await this.refresh()
      if (fresh) response = await this.#send(method, path, options, true)
      else if (optional) response = await this.#send(method, path, options, false) // the session ended: as a visitor
      else throw new ApiError(401, 'unauthorized', SESSION_ENDED)
    }
    if (!response.ok) throw await errorFromResponse(response)
    return response
  }

  /** Get a new access token from the cookie. Shared by everyone asking at the same time.
   *  true = signed in now. false = no session (the API refused). Throws only when the API couldn't answer. */
  refresh(): Promise<boolean> {
    this.#refreshing ??= this.#refreshOnce().finally(() => {
      this.#refreshing = null
    })
    return this.#refreshing
  }

  async #refreshOnce(): Promise<boolean> {
    for (let attempt = 0; attempt < 2; attempt++) {
      let response: Response
      try {
        response = await fetch(this.#url(REFRESH_PATH[this.site]), { method: 'POST', credentials: 'include' })
      } catch (cause) {
        throw errorFromNetwork(cause) // offline: keep whatever session we have
      }
      if (response.ok) {
        const access = (await response.json()) as Access
        this.#token = access.access_token
        return true
      }
      if (response.status === 401 || response.status === 403) {
        const error = await errorFromResponse(response)
        if (error.code === 'refresh_retry' && attempt === 0) {
          await sleep(this.#retryDelayMs) // the other tab's new cookie is in the browser now
          continue
        }
        this.#end()
        return false
      }
      throw await errorFromResponse(response) // 429 / 5xx: the API is struggling, the session isn't dead
    }
    this.#end()
    return false
  }

  #end(): void {
    const hadSession = this.#token !== null
    this.#token = null
    if (hadSession) this.#emit('expired') // a guest with no cookie loading the page is not "expired"
  }

  #send(method: string, path: string, options: RequestOptions, auth: boolean): Promise<Response> {
    const headers = new Headers({ Accept: options.accept ?? 'application/json' })
    const form = options.body instanceof FormData
    const blob = options.body instanceof Blob
    if (blob) headers.set('Content-Type', (options.body as Blob).type || 'application/octet-stream')
    else if (options.body !== undefined && !form) headers.set('Content-Type', 'application/json') // the browser sets the multipart boundary itself
    if (auth && this.#token) headers.set('Authorization', `Bearer ${this.#token}`)
    if (options.captcha) headers.set('X-Captcha-Token', options.captcha)
    return fetch(this.#url(path), {
      method,
      headers,
      body: options.body === undefined ? undefined : form || blob ? (options.body as FormData | Blob) : JSON.stringify(options.body),
      credentials: 'include', // the refresh cookie on the auth endpoints (path-scoped by the API)
      signal: options.signal,
      keepalive: options.keepalive,
    }).catch((cause: unknown) => {
      throw errorFromNetwork(cause)
    })
  }

  #url(path: string): string {
    // absolute, so it also works outside a browser tab (tests run on Node's fetch)
    return new URL(this.#base + path, globalThis.location?.origin ?? 'http://localhost').toString()
  }

  #emit(event: SessionEvent): void {
    for (const listener of this.#listeners) listener(event)
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}
