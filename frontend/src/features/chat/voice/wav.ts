// The recording the API accepts: a WAV, 16 kHz, mono, 16-bit (what the speech model listens at — 32 KB a second,
// so a minute is ~2 MB). The browser records in its own format (webm/opus in Chrome and Edge, mp4 in Safari):
// decoded here, mixed to mono, resampled to 16 kHz, then written as WAV. No ffmpeg anywhere.

export const SPEECH_RATE = 16_000

/** Input: mono samples in [-1, 1] and their rate. Output: a 16-bit PCM WAV file. */
export function encodeWav(samples: Float32Array, rate: number): Blob {
  const data = samples.length * 2
  const view = new DataView(new ArrayBuffer(44 + data))
  const text = (at: number, s: string) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)))
  text(0, 'RIFF')
  view.setUint32(4, 36 + data, true)
  text(8, 'WAVE')
  text(12, 'fmt ')
  view.setUint32(16, 16, true) // the fmt chunk's size
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, rate, true)
  view.setUint32(28, rate * 2, true) // bytes per second
  view.setUint16(32, 2, true) // bytes per sample
  view.setUint16(34, 16, true) // bits per sample
  text(36, 'data')
  view.setUint32(40, data, true)
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]!))
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return new Blob([view.buffer], { type: 'audio/wav' })
}

/** Input: what MediaRecorder gave. Output: the same speech as a 16 kHz mono WAV, and its length in seconds. */
export async function toSpeechWav(recorded: Blob): Promise<{ wav: Blob; seconds: number }> {
  const context = new AudioContext()
  try {
    const decoded = await context.decodeAudioData(await recorded.arrayBuffer())
    const length = Math.max(1, Math.ceil(decoded.duration * SPEECH_RATE))
    const offline = new OfflineAudioContext(1, length, SPEECH_RATE) // one channel: the browser mixes to mono
    const source = offline.createBufferSource()
    source.buffer = decoded
    source.connect(offline.destination)
    source.start()
    const mono = await offline.startRendering()
    return { wav: encodeWav(mono.getChannelData(0), SPEECH_RATE), seconds: decoded.duration }
  } finally {
    void context.close()
  }
}
