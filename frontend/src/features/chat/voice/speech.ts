// A reply's voice: ask the server to make it (a job — on a laptop GPU it takes ~25-50 s), wait until it's ready,
// then fetch the WAV. Used by the voice screen and by "اسمعه تاني" in the chat.
import type { ChatApi } from '@/lib/api'

export type SpeechApi = Pick<ChatApi, 'requestSpeech' | 'speech' | 'speechAudio'>

const POLL_MS = 1500
const GIVE_UP_MS = 5 * 60_000

/** Input: the reply's message id. Output: its WAV. Throws when the voice couldn't be made (or the wait was cut). */
export async function fetchSpeech(api: SpeechApi, messageId: number, signal?: AbortSignal, pollMs = POLL_MS): Promise<Blob> {
  let { state } = await api.requestSpeech(messageId, signal)
  const until = Date.now() + GIVE_UP_MS
  while (state !== 'ready') {
    if (state === 'failed' || state === 'none' || Date.now() > until) throw new Error(`speech ${state}`)
    await wait(pollMs, signal)
    state = (await api.speech(messageId, signal)).state
  }
  return api.speechAudio(messageId, signal)
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'))
    const timer = setTimeout(resolve, ms)
    signal?.addEventListener('abort', () => (clearTimeout(timer), reject(new DOMException('aborted', 'AbortError'))), { once: true })
  })
}
