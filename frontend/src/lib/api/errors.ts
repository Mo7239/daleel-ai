// Every failure the page can meet becomes ONE thing: ApiError, with an Arabic message ready to show.
// The API already sends {"error": {code, message_ar, retry_after_s?, attempts_left?, fields?}};
// anything else (no network, a proxy's HTML 502, a broken body) gets a safe Arabic message here.

/** The error body the API sends (backend/src/daleel/api/errors.py). */
type ErrorBody = {
  error: {
    code: string
    message_ar: string
    retry_after_s?: number
    attempts_left?: number
    fields?: string[]
  }
}

export const NETWORK_MESSAGE = 'مش قادرين نوصل للسيرفر. اتأكد من النت وجرّب تاني.'
export const UNKNOWN_MESSAGE = 'حصلت مشكلة مؤقتة، جرّب تاني كمان شوية.'

export class ApiError extends Error {
  readonly status: number // 0 = never reached the server
  readonly code: string // "bad_credentials", "rate_limited", "network" ...
  readonly retryAfterS?: number // 429: seconds to wait (also drives the countdown on the resend button)
  readonly attemptsLeft?: number // wrong code: tries left
  readonly fields?: string[] // 422 from the schema: which inputs were refused

  constructor(status: number, code: string, messageAr: string, extra: Partial<ErrorBody['error']> = {}) {
    super(messageAr) // .message IS the Arabic text the screen shows
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.retryAfterS = extra.retry_after_s
    this.attemptsLeft = extra.attempts_left
    this.fields = extra.fields
  }
}

export function isApiError(e: unknown, code?: string): e is ApiError {
  return e instanceof ApiError && (code === undefined || e.code === code)
}

/** Response that is not ok → ApiError. Never throws anything else. */
export async function errorFromResponse(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null)
  if (isErrorBody(body)) {
    const { code, message_ar, ...extra } = body.error
    return new ApiError(response.status, code, message_ar, extra)
  }
  return new ApiError(response.status, 'unexpected', UNKNOWN_MESSAGE)
}

/** fetch itself threw (offline, DNS, CORS) → ApiError with status 0. An abort stays an abort. */
export function errorFromNetwork(cause: unknown): Error {
  if (cause instanceof DOMException && cause.name === 'AbortError') return cause
  return new ApiError(0, 'network', NETWORK_MESSAGE)
}

function isErrorBody(body: unknown): body is ErrorBody {
  if (typeof body !== 'object' || body === null || !('error' in body)) return false
  const error = (body as { error: unknown }).error
  return (
    typeof error === 'object' &&
    error !== null &&
    typeof (error as { code?: unknown }).code === 'string' &&
    typeof (error as { message_ar?: unknown }).message_ar === 'string'
  )
}