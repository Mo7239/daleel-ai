import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ApiError, type ChatReply, type SpeechState, type VoiceStatus } from '@/lib/api'
import { reply } from '@/test/chat'
import { card } from '@/test/units'

import type { Player, Recorder, Recording } from './engine'
import { VoiceMode } from './VoiceMode'

const READY: VoiceStatus = { listen: true, speak: true, max_seconds: 60 }
const HEARD = 'عاوز شقة تلات أوض في حدود ستة مليون'
const WAV = new Blob(['RIFF'], { type: 'audio/wav' })

/** A microphone that "records" `seconds` of speech. */
function fakeRecorder(seconds = 2): Recorder & { started: number; cancelled: number; released: boolean } {
  return {
    started: 0,
    cancelled: 0,
    released: false,
    async start() {
      this.started++
    },
    async stop(): Promise<Recording> {
      return { wav: WAV, seconds }
    },
    cancel() {
      this.cancelled++
    },
    level: () => 0.4,
    release() {
      this.released = true
    },
  }
}

/** A speaker that plays until the test ends it. */
function fakePlayer(): Player & { played: Blob[]; finish: () => void } {
  let end = () => {}
  return {
    played: [],
    play(wav) {
      this.played.push(wav)
      return new Promise<void>((resolve) => (end = resolve))
    },
    stop: () => end(),
    finish: () => end(),
  }
}

function fakeApi(over: { transcribe?: () => Promise<{ text: string; seconds: number }>; states?: SpeechState[] } = {}) {
  const states = [...(over.states ?? ['waiting', 'ready'])]
  return {
    transcribe: vi.fn(over.transcribe ?? (async () => ({ text: HEARD, seconds: 2 }))),
    requestSpeech: vi.fn(async (id: number) => ({ message_id: id, state: states.shift()! })),
    speech: vi.fn(async (id: number) => ({ message_id: id, state: states.shift() ?? 'ready' })),
    speechAudio: vi.fn(async () => WAV),
  }
}

function setup(props: { status?: VoiceStatus; api?: ReturnType<typeof fakeApi>; answer?: ChatReply | null; seconds?: number } = {}) {
  const api = props.api ?? fakeApi()
  const recorder = fakeRecorder(props.seconds)
  const player = fakePlayer()
  const send = vi.fn(async (_text: string) => (props.answer === undefined ? reply({ message_id: 7, text: 'عندي ليك شقة في عمارة B.' }) : props.answer))
  const onSpoken = vi.fn()
  const onClose = vi.fn()
  const onShowUnits = vi.fn()
  const view = render(
    <VoiceMode api={api} status={props.status ?? READY} send={send} onSpoken={onSpoken} onClose={onClose} onShowUnits={onShowUnits} recorder={recorder} player={player} pollMs={1} />,
  )
  const mic = () => screen.getByRole('button', { name: 'دوس مطوّل واتكلم' })
  return { ...view, api, recorder, player, send, onSpoken, onClose, onShowUnits, mic, user: userEvent.setup() }
}

describe('<VoiceMode />', () => {
  it('hold, talk, let go: sent as a voice message, Daleel speaks it, and no words are shown', async () => {
    const t = setup({ answer: reply({ message_id: 7, text: 'عندي ليك شقة في عمارة B.', cards: [card(), card({ code: 'B-418' }), card({ code: 'C-102' })] }) })
    expect(screen.getByRole('dialog', { name: 'كلّم دليل' })).toBeInTheDocument()
    expect(screen.getByText('دوس مطوّل واتكلم')).toBeInTheDocument()

    fireEvent.pointerDown(t.mic(), { button: 0 })
    expect(await screen.findByText('/ 1:00')).toBeInTheDocument() // the timer, up to the limit
    fireEvent.pointerUp(t.mic())

    await vi.waitFor(() => expect(t.player.played).toEqual([WAV]))
    expect(t.api.transcribe).toHaveBeenCalledWith(WAV, expect.any(AbortSignal))
    expect(t.send).toHaveBeenCalledWith(HEARD)
    expect(t.api.speech).toHaveBeenCalledWith(7, expect.any(AbortSignal)) // polled until ready
    expect(t.onSpoken).toHaveBeenCalledWith(7)
    expect(screen.getByRole('button', { name: 'وقّف الصوت' })).toBeInTheDocument()
    expect(screen.queryByText(HEARD)).not.toBeInTheDocument() // listening only: no words on this screen
    expect(screen.queryByText(/عمارة B/)).not.toBeInTheDocument()

    t.player.finish()
    await t.user.click(await screen.findByRole('button', { name: 'شوف الـ 3 وحدات' })) // the cards aren't read
    expect(t.onShowUnits).toHaveBeenCalled()
  })

  it('a slip, or sliding off the button, sends nothing', async () => {
    const t = setup({ seconds: 0.2 })
    fireEvent.pointerDown(t.mic(), { button: 0 })
    fireEvent.pointerUp(t.mic())
    expect(await screen.findByText(/مسمعناش كلام/)).toBeInTheDocument()
    expect(t.api.transcribe).not.toHaveBeenCalled()

    fireEvent.pointerDown(t.mic(), { button: 0 })
    await screen.findByText('/ 1:00')
    fireEvent.pointerLeave(t.mic())
    await vi.waitFor(() => expect(t.recorder.cancelled).toBe(1))
    expect(t.send).not.toHaveBeenCalled()
  })

  it('the space bar works like the button, Escape closes, and closing turns the microphone off', async () => {
    const t = setup()
    fireEvent.keyDown(t.mic(), { key: ' ' })
    await screen.findByText('/ 1:00')
    fireEvent.keyUp(screen.getByRole('dialog'), { key: ' ' })
    await vi.waitFor(() => expect(t.send).toHaveBeenCalledWith(HEARD))
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    expect(t.onClose).toHaveBeenCalled()
    t.unmount()
    expect(t.recorder.released).toBe(true)
  })

  it('busy voice: a way back to typing; no voice for the reply: read it in the chat', async () => {
    const busy = setup({ api: fakeApi({ transcribe: () => Promise.reject(new ApiError(503, 'voice_busy', 'الصوت عليه ضغط')) }) })
    fireEvent.pointerDown(busy.mic(), { button: 0 })
    await screen.findByText('/ 1:00')
    fireEvent.pointerUp(busy.mic())
    expect(await screen.findByText('الصوت عليه ضغط دلوقتي.')).toBeInTheDocument()
    await busy.user.click(screen.getByRole('button', { name: 'كمّل كتابة' }))
    expect(busy.onClose).toHaveBeenCalled()
    busy.unmount()

    const mute = setup({ api: fakeApi({ states: ['failed'] }) })
    fireEvent.pointerDown(mute.mic(), { button: 0 })
    await screen.findByText('/ 1:00')
    fireEvent.pointerUp(mute.mic())
    expect(await screen.findByText('مقدرناش نطلّع الصوت المرة دي')).toBeInTheDocument()
    expect(mute.send).toHaveBeenCalledWith(HEARD) // the reply is in the chat anyway
    expect(screen.getByRole('button', { name: 'اقرا الرد في الشات' })).toBeInTheDocument()
  })

  it('the month used up: the microphone is off from the start', () => {
    setup({ status: { ...READY, listen: false } })
    expect(screen.getByRole('button', { name: 'دوس مطوّل واتكلم' })).toBeDisabled()
    expect(screen.getByText('الصوت عليه ضغط دلوقتي.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'كمّل كتابة' })).toBeInTheDocument()
  })
})
