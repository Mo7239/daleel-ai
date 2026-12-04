import { describe, expect, it } from 'vitest'

import { parseBlock, readSse } from './sse'

function streamOf(...chunks: string[]) {
  const bytes = new TextEncoder()
  return new ReadableStream<Uint8Array>({
    start(c) {
      for (const chunk of chunks) c.enqueue(bytes.encode(chunk))
      c.close()
    },
  })
}

async function all(body: ReadableStream<Uint8Array>) {
  const out = []
  for await (const e of readSse(body)) out.push(e)
  return out
}

describe('readSse', () => {
  it('reads events split across chunks, skips pings and bad JSON, handles CRLF', async () => {
    const events = await all(
      streamOf('event: status\r\ndata: {"key":"a","te', 'xt":"بدوّر"}\r\n\r\n: ping\n\n', 'event: status\ndata: {broken\n\n', 'event: reply\ndata: {"ok":true}'),
    )
    expect(events).toEqual([
      { event: 'status', data: { key: 'a', text: 'بدوّر' } },
      { event: 'reply', data: { ok: true } },
    ])
  })

  it('a block without data is nothing; several data lines are joined', () => {
    expect(parseBlock('event: x')).toBeNull()
    expect(parseBlock('data: [1,\ndata: 2]')).toEqual({ event: 'message', data: [1, 2] })
  })
})
