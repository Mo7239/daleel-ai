// Reads server-sent events from a fetch() body as they arrive. (EventSource can't send our Authorization header
// or a POST body, so the chat reads the stream itself.) The format, one event per blank-line-separated block:
//
//   event: status
//   data: {"key": "search_units", "text": "بدوّرلك على وحدات تناسبك…"}
//
//   : ping                       ← a comment (keeps proxies from closing a quiet connection): skipped

/** One event: its name and its data (the JSON text, parsed). */
export type SseEvent = { event: string; data: unknown }

/** Input: the response body. Output: its events, in order, as they arrive (a block split across chunks waits for
 *  its end). A block whose data isn't JSON is skipped: one bad line must not break the whole turn. */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, '\n')
      let end = buffer.indexOf('\n\n')
      while (end !== -1) {
        const parsed = parseBlock(buffer.slice(0, end))
        if (parsed) yield parsed
        buffer = buffer.slice(end + 2)
        end = buffer.indexOf('\n\n')
      }
      if (done) {
        const last = parseBlock(buffer)
        if (last) yield last
        return
      }
    }
  } finally {
    reader.releaseLock()
  }
}

export function parseBlock(block: string): SseEvent | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (line === '' || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  if (data.length === 0) return null
  try {
    return { event, data: JSON.parse(data.join('\n')) as unknown }
  } catch {
    return null
  }
}
