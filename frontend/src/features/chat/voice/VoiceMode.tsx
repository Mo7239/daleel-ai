// The voice screen ("كلّم دليل"), like ChatGPT's voice mode: over the chat (blurred behind it), one big microphone.
// Hold it (or the space bar) and talk; let go and it's sent. No words are shown here — the customer listens:
//
//   ready      the microphone, "دوس مطوّل واتكلم"
//   holding    the rings follow the voice, a timer up to the limit (a minute); sliding off the button cancels
//   thinking   the microphone shakes while the words are read (Cohere), Daleel answers, and its voice is made
//   speaking   Daleel's logo in place of the microphone, rings leaving it; "وقّف الصوت". Then ready again
//   a reply with units: after it's spoken, "شوف الـ N وحدات" closes the screen at the cards (they aren't read)
//
// Every message — the customer's (labelled "صوت") and Daleel's — goes into the chat like a typed one, so the chat
// shows it all after X, and the team sees the same conversation. Nothing that goes wrong blocks typing: a short
// line says what happened, and "كمّل كتابة" / "اقرا الرد في الشات" close the screen.
import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent } from 'react'

import { Icon } from '@/components/ui/Icon'
import { Logo } from '@/components/ui/Logo'
import { isApiError, type ChatApi, type ChatReply, type VoiceStatus } from '@/lib/api'
import { cx } from '@/lib/cx'

import { BrowserPlayer, BrowserRecorder, RecorderError, type Player, type Recorder } from './engine'
import { fetchSpeech } from './speech'

const MIN_SECONDS = 0.5 // a shorter press is a slip: never sent
const NO_SPEECH = 'مسمعناش كلام. دوس مطوّل وانت بتتكلم، وقرّب من المايك.'
const BUSY = 'الصوت عليه ضغط دلوقتي.'
const NO_DALEEL = 'مقدرناش نوصل لدليل دلوقتي، جرّب تاني.'
const NO_VOICE = 'مقدرناش نطلّع الصوت المرة دي'

type Phase = 'ready' | 'holding' | 'thinking' | 'speaking' | 'off'

/** A line under the microphone: what went wrong, and the way out (if any). */
type Notice = { tone: 'late' | 'warn' | 'faint'; text: string; action?: 'type' | 'read' }

/** Input: the voice calls, what the screen may offer, the chat's send (with voice: true), and how to leave. */
type Props = {
  api: Pick<ChatApi, 'transcribe' | 'requestSpeech' | 'speech' | 'speechAudio'>
  status: VoiceStatus
  send: (text: string) => Promise<ChatReply | null> // the reply, or null when the turn failed
  onSpoken: (messageId: number) => void // the chat offers "اسمعه تاني" under that reply
  onClose: () => void
  onShowUnits: () => void // close at the cards of the last reply
  recorder?: Recorder // tests pass fakes; the site uses the browser's microphone and speaker
  player?: Player
  pollMs?: number
}

export function VoiceMode({ api, status, send, onSpoken, onClose, onShowUnits, recorder: givenRecorder, player: givenPlayer, pollMs }: Props) {
  const [recorder] = useState<Recorder>(() => givenRecorder ?? new BrowserRecorder())
  const [player] = useState<Player>(() => givenPlayer ?? new BrowserPlayer())
  const [phase, setPhase] = useState<Phase>(status.listen ? 'ready' : 'off')
  const [notice, setNotice] = useState<Notice | null>(status.listen ? null : { tone: 'warn', text: BUSY, action: 'type' })
  const [units, setUnits] = useState(0)
  const [elapsed, setElapsed] = useState(0)
  const phaseRef = useRef(phase)
  const rings = useRef<HTMLDivElement>(null)
  const work = useRef<AbortController | null>(null)
  const micButton = useRef<HTMLButtonElement>(null)
  const starting = useRef<Promise<void> | null>(null) // the microphone may still be opening when the button is let go

  const go = useCallback((next: Phase) => {
    phaseRef.current = next
    setPhase(next)
  }, [])

  useEffect(() => {
    micButton.current?.focus()
    return () => {
      work.current?.abort()
      recorder.release()
      player.stop()
    }
  }, [recorder, player])

  // holding: the timer, the rings following the voice, and the limit (let go by itself at max_seconds)
  useEffect(() => {
    if (phase !== 'holding') return
    const started = performance.now()
    let frame = 0
    const tick = () => {
      const seconds = (performance.now() - started) / 1000
      setElapsed(Math.floor(seconds))
      rings.current?.style.setProperty('--level', String(recorder.level()))
      if (seconds >= status.max_seconds) void release()
      else frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- release reads refs only
  }, [phase, recorder, status.max_seconds])

  const press = async () => {
    if (phaseRef.current === 'speaking') player.stop() // talking over Daleel: it stops and listens
    if (phaseRef.current !== 'ready' && phaseRef.current !== 'speaking') return
    setNotice(null)
    setUnits(0)
    setElapsed(0)
    go('holding')
    starting.current = recorder.start()
    try {
      await starting.current
    } catch (e) {
      go('off')
      setNotice(
        e instanceof RecorderError && e.reason === 'unsupported'
          ? { tone: 'late', text: 'المتصفح ده مش بيدعم التسجيل. جرّب Chrome أو Edge.', action: 'type' }
          : { tone: 'late', text: 'المتصفح مش مسموحله يستخدم المايك. اسمحله من علامة القفل جنب عنوان الموقع.' },
      )
    }
  }

  const cancel = () => {
    if (phaseRef.current !== 'holding') return
    go('ready')
    void starting.current?.then(() => recorder.cancel(), () => {})
  }

  const release = async () => {
    if (phaseRef.current !== 'holding') return
    go('thinking')
    const ctrl = new AbortController()
    work.current = ctrl
    try {
      await starting.current?.catch(() => {})
      const recording = await recorder.stop()
      if (recording.seconds < MIN_SECONDS) return done({ tone: 'faint', text: NO_SPEECH })
      let text: string
      try {
        text = (await api.transcribe(recording.wav, ctrl.signal)).text
      } catch (e) {
        if (ctrl.signal.aborted) return
        if (isApiError(e) && (e.code === 'no_speech' || e.status === 422)) return done({ tone: 'faint', text: e.message })
        if (isApiError(e) && e.status === 429) return done({ tone: 'warn', text: e.message })
        go('off')
        setNotice({ tone: 'warn', text: BUSY, action: 'type' })
        return
      }
      const reply = await send(text)
      if (ctrl.signal.aborted) return
      if (!reply) return done({ tone: 'warn', text: NO_DALEEL })
      setUnits(reply.cards.length)
      if (!status.speak) return done({ tone: 'warn', text: NO_VOICE, action: 'read' })
      let wav: Blob
      try {
        wav = await fetchSpeech(api, reply.message_id, ctrl.signal, pollMs)
      } catch {
        if (ctrl.signal.aborted) return
        return done({ tone: 'warn', text: NO_VOICE, action: 'read' })
      }
      onSpoken(reply.message_id)
      go('speaking')
      await player.play(wav)
      if ((phaseRef.current as Phase) === 'speaking') go('ready') // not stopped or talked over meanwhile
    } catch {
      if (!ctrl.signal.aborted) done({ tone: 'warn', text: NO_DALEEL })
    }
  }

  function done(next: Notice) {
    setNotice(next)
    go('ready')
  }

  const stopVoice = () => {
    player.stop()
    go('ready')
  }

  // the space bar works like the button (a computer), Escape closes
  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === 'Escape') return onClose()
    if (e.key === ' ' && !e.repeat) {
      e.preventDefault()
      void press()
    }
  }
  const onKeyUp = (e: ReactKeyboardEvent) => {
    if (e.key === ' ') {
      e.preventDefault()
      void release()
    }
  }

  const onPointerDown = (e: PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0) return
    e.currentTarget.releasePointerCapture?.(e.pointerId) // a finger sliding off the button must be noticed
    void press()
  }

  const listening = phase === 'holding'
  return (
    <div
      role="dialog"
      aria-modal
      aria-label="كلّم دليل"
      onKeyDown={onKeyDown}
      onKeyUp={onKeyUp}
      className="fixed inset-0 z-50 flex flex-col bg-ink/75 backdrop-blur-md select-none"
    >
      <div className="flex items-center justify-between px-5 pt-5 sm:px-7">
        <span className="flex items-center gap-2 rounded-full border border-line-strong bg-card/70 px-3.5 py-1.5 text-[13px] text-soft">
          <span aria-hidden className="size-[7px] rounded-full bg-bronze" />
          بتتكلم مع دليل
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="اقفل وارجع للشات"
          className="grid size-11 cursor-pointer place-items-center rounded-full border border-line-strong bg-card/70 text-cream hover:bg-card"
        >
          <Icon name="close" size={20} />
        </button>
      </div>

      <div className="flex flex-1 flex-col items-center justify-center gap-6 px-6">
        <div ref={rings} className="relative grid size-[230px] place-items-center" style={{ ['--level' as string]: '0' }}>
          <span aria-hidden className="absolute inset-0 rounded-full bg-[radial-gradient(circle,rgb(212_162_108/0.2),transparent_68%)]" />
          {listening && (
            <>
              <span
                aria-hidden
                className="absolute inset-[22px] rounded-full border-[3px] border-bronze/55 transition-transform duration-75"
                style={{ transform: 'scale(calc(1 + var(--level) * 0.28))' }}
              />
              <span
                aria-hidden
                className="absolute inset-[6px] rounded-full border-2 border-bronze/20 transition-transform duration-100"
                style={{ transform: 'scale(calc(1 + var(--level) * 0.4))' }}
              />
            </>
          )}
          {phase === 'speaking' && (
            <>
              <span aria-hidden className="absolute inset-[40px] animate-ring rounded-full border-2 border-bronze/50 motion-reduce:animate-none" />
              <span aria-hidden className="absolute inset-[40px] animate-ring rounded-full border-2 border-bronze/35 [animation-delay:0.8s] motion-reduce:animate-none" />
            </>
          )}

          {phase === 'speaking' ? (
            <span className="relative grid size-[140px] place-items-center rounded-full border-[1.5px] border-bronze/50 bg-[radial-gradient(circle_at_50%_38%,#2a2119,#14110d_70%)]">
              <Logo size={70} />
            </span>
          ) : (
            <button
              ref={micButton}
              type="button"
              disabled={phase === 'off' || phase === 'thinking'}
              onPointerDown={onPointerDown}
              onPointerUp={() => void release()}
              onPointerLeave={cancel}
              onPointerCancel={cancel}
              onContextMenu={(e) => e.preventDefault()}
              aria-label={phase === 'thinking' ? 'دليل بيرد' : 'دوس مطوّل واتكلم'}
              className={cx(
                'relative grid size-[140px] touch-none place-items-center rounded-full transition-transform',
                listening
                  ? 'scale-105 bg-linear-to-b from-[#e2b37f] to-bronze-deep text-on-bronze shadow-[0_30px_70px_-20px_rgb(212_162_108/0.5)]'
                  : 'cursor-pointer border-[1.5px] border-bronze/55 bg-card text-bronze shadow-[0_20px_60px_-25px_rgb(212_162_108/0.35)]',
                phase === 'thinking' && 'animate-shake cursor-wait motion-reduce:animate-none',
                phase === 'off' && 'cursor-not-allowed border-line-strong text-faint shadow-none',
              )}
            >
              <Icon name="mic" size={52} />
            </button>
          )}
        </div>

        <div className="flex min-h-[92px] flex-col items-center gap-3 text-center">
          {listening && (
            <p dir="ltr" className="text-[15px] font-semibold">
              {clock(elapsed)} <span className="font-normal text-faint">/ {clock(status.max_seconds)}</span>
            </p>
          )}
          {phase === 'ready' && !notice && units === 0 && <p className="text-[15px] font-semibold">دوس مطوّل واتكلم</p>}
          {notice && (
            <p
              role={notice.tone === 'faint' ? 'status' : 'alert'}
              className={cx('max-w-[360px] text-[14.5px] leading-7', notice.tone === 'late' ? 'text-late-text' : notice.tone === 'warn' ? 'text-warn-text' : 'text-faint')}
            >
              {notice.text}
            </p>
          )}
          <div className="flex flex-wrap justify-center gap-2.5">
            {phase === 'speaking' && (
              <Action icon="close" onClick={stopVoice}>
                وقّف الصوت
              </Action>
            )}
            {phase !== 'speaking' && phase !== 'holding' && phase !== 'thinking' && units > 0 && (
              <Action icon="building" bronze onClick={onShowUnits}>
                {units === 1 ? 'شوف الوحدة' : units === 2 ? 'شوف الوحدتين' : `شوف الـ ${units} وحدات`}
              </Action>
            )}
            {notice?.action === 'type' && (
              <Action icon="chat" bronze onClick={onClose}>
                كمّل كتابة
              </Action>
            )}
            {notice?.action === 'read' && (
              <Action icon="chat" bronze onClick={onClose}>
                اقرا الرد في الشات
              </Action>
            )}
          </div>
        </div>
      </div>

      <p className={cx('pb-6 text-center text-[12.5px] text-faint', !listening && 'invisible sm:visible')}>
        {listening ? 'سيب الزرار علشان تبعت · اسحب صباعك بعيد علشان تلغي' : 'على الكمبيوتر: اضغط مسافة مطوّل'}
      </p>
      <p className="sr-only" aria-live="polite">
        {phase === 'holding' ? 'بسمعك' : phase === 'thinking' ? 'دليل بيرد' : phase === 'speaking' ? 'دليل بيتكلم' : ''}
      </p>
    </div>
  )
}

function Action({ icon, bronze = false, onClick, children }: { icon: 'close' | 'building' | 'chat'; bronze?: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        'flex h-10 cursor-pointer items-center gap-2 rounded-full border bg-card/75 px-4 text-[13.5px]',
        bronze ? 'border-bronze/40 text-bronze' : 'border-line-strong text-soft',
      )}
    >
      <Icon name={icon} size={16} />
      {children}
    </button>
  )
}

/** 7 → "0:07" */
function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}
