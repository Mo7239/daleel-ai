import { describe, expect, it } from 'vitest'

import { encodeWav, SPEECH_RATE } from './wav'

describe('encodeWav', () => {
  it('writes a 16 kHz mono 16-bit WAV the API accepts, loud parts clipped to the range', async () => {
    const samples = new Float32Array([0, 0.5, -0.5, 1, -1, 2, -2])
    const wav = encodeWav(samples, SPEECH_RATE)
    expect(wav.type).toBe('audio/wav')
    const view = new DataView(await wav.arrayBuffer())
    const text = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(at + i)))
    expect([text(0), text(8), text(12), text(36)]).toEqual(['RIFF', 'WAVE', 'fmt ', 'data'])
    expect(view.getUint16(20, true)).toBe(1) // PCM
    expect(view.getUint16(22, true)).toBe(1) // mono
    expect(view.getUint32(24, true)).toBe(16_000)
    expect(view.getUint16(34, true)).toBe(16)
    expect(view.getUint32(40, true)).toBe(samples.length * 2)
    const pcm = [...Array(samples.length).keys()].map((i) => view.getInt16(44 + i * 2, true))
    expect(pcm).toEqual([0, 16383, -16384, 32767, -32768, 32767, -32768])
  })
})
