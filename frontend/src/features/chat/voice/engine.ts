// The microphone and the speaker behind the voice screen. Interfaces first, so the screen can be tested with fakes
// (jsdom has no microphone); the browser versions below are what the site uses.
//
//   Recorder   asks for the microphone on the first press and keeps it open while the voice screen is open (no
//              permission pause before every message), records while the button is held, gives a 16 kHz WAV.
//              level() is how loud it is right now (0..1): the rings around the button follow it.
//   Player     plays a reply's WAV; resolves when it ends or is stopped.
import { toSpeechWav } from './wav'

/** Output of Recorder.stop(): the WAV the API accepts and how long it is. */
export type Recording = { wav: Blob; seconds: number }

/** Why recording couldn't start: the customer said no, or this browser can't record. */
export class RecorderError extends Error {
  readonly reason: 'denied' | 'unsupported'

  constructor(reason: 'denied' | 'unsupported') {
    super(reason)
    this.name = 'RecorderError'
    this.reason = reason
  }
}

export interface Recorder {
  start(): Promise<void> // throws RecorderError
  stop(): Promise<Recording>
  cancel(): void // nothing is kept
  level(): number
  release(): void // the voice screen closed: the microphone light goes off
}

export interface Player {
  play(wav: Blob): Promise<void>
  stop(): void
}

export class BrowserRecorder implements Recorder {
  #stream: MediaStream | null = null
  #context: AudioContext | null = null
  #analyser: AnalyserNode | null = null
  #samples: Uint8Array<ArrayBuffer> = new Uint8Array(512)
  #media: MediaRecorder | null = null
  #chunks: Blob[] = []

  async start(): Promise<void> {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') throw new RecorderError('unsupported')
    if (!this.#stream) {
      try {
        this.#stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        })
      } catch {
        throw new RecorderError('denied')
      }
      this.#context = new AudioContext()
      this.#analyser = this.#context.createAnalyser()
      this.#analyser.fftSize = 512
      this.#context.createMediaStreamSource(this.#stream).connect(this.#analyser)
    }
    void this.#context?.resume()
    this.#chunks = []
    this.#media = new MediaRecorder(this.#stream)
    this.#media.ondataavailable = (e) => {
      if (e.data.size > 0) this.#chunks.push(e.data)
    }
    this.#media.start(250)
  }

  stop(): Promise<Recording> {
    const media = this.#media
    this.#media = null
    if (!media || media.state === 'inactive') return Promise.resolve({ wav: new Blob(), seconds: 0 })
    return new Promise((resolve, reject) => {
      media.onstop = () => {
        const recorded = new Blob(this.#chunks, { type: media.mimeType })
        this.#chunks = []
        toSpeechWav(recorded).then(resolve, reject)
      }
      media.stop()
    })
  }

  cancel(): void {
    const media = this.#media
    this.#media = null
    this.#chunks = []
    if (media && media.state !== 'inactive') {
      media.onstop = null
      media.stop()
    }
  }

  level(): number {
    if (!this.#analyser) return 0
    this.#analyser.getByteTimeDomainData(this.#samples)
    let sum = 0
    for (const v of this.#samples) sum += ((v - 128) / 128) ** 2
    return Math.min(1, Math.sqrt(sum / this.#samples.length) * 5)
  }

  release(): void {
    this.cancel()
    this.#stream?.getTracks().forEach((t) => t.stop())
    void this.#context?.close()
    this.#stream = this.#context = this.#analyser = null
  }
}

export class BrowserPlayer implements Player {
  #audio: HTMLAudioElement | null = null
  #done: (() => void) | null = null

  play(wav: Blob): Promise<void> {
    this.stop()
    const url = URL.createObjectURL(wav)
    const audio = new Audio(url)
    this.#audio = audio
    return new Promise((resolve) => {
      const finish = () => {
        URL.revokeObjectURL(url)
        if (this.#audio === audio) this.#audio = null
        this.#done = null
        resolve()
      }
      this.#done = finish
      audio.onended = finish
      audio.onerror = finish
      audio.play().catch(finish) // a browser that refuses to play: the reply is still in the chat
    })
  }

  stop(): void {
    this.#audio?.pause()
    this.#done?.()
  }
}
