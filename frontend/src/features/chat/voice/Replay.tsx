// "اسمعه تاني" under a reply that was spoken in the voice screen. Its voice is kept on the server for a week: then
// it plays at once; after that it's made again (the same wait as the first time, shown as "بجهّز الصوت…").
import { useEffect, useRef, useState } from 'react'

import { Icon } from '@/components/ui/Icon'
import { cx } from '@/lib/cx'

import { BrowserPlayer, type Player } from './engine'
import { fetchSpeech, type SpeechApi } from './speech'

/** Input: the voice calls, the reply's message id; a player for tests. */
type Props = { api: SpeechApi; messageId: number; player?: Player }

export function Replay({ api, messageId, player: givenPlayer }: Props) {
  const [player] = useState<Player>(() => givenPlayer ?? new BrowserPlayer())
  const [state, setState] = useState<'idle' | 'loading' | 'playing' | 'failed'>('idle')
  const work = useRef<AbortController | null>(null)
  useEffect(
    () => () => {
      work.current?.abort()
      player.stop()
    },
    [player],
  )

  const toggle = async () => {
    if (state === 'playing' || state === 'loading') {
      work.current?.abort()
      player.stop()
      setState('idle')
      return
    }
    const ctrl = new AbortController()
    work.current = ctrl
    setState('loading')
    try {
      const wav = await fetchSpeech(api, messageId, ctrl.signal)
      setState('playing')
      await player.play(wav)
      if (!ctrl.signal.aborted) setState('idle')
    } catch {
      if (!ctrl.signal.aborted) setState('failed')
    }
  }

  return (
    <button
      type="button"
      onClick={() => void toggle()}
      className={cx(
        'mt-2 inline-flex h-[34px] cursor-pointer items-center gap-2 rounded-full border px-3 ps-1.5 text-[12.5px]',
        state === 'playing' ? 'border-bronze/45 text-bronze' : 'border-line-strong text-soft',
      )}
    >
      <span aria-hidden className="grid size-6 place-items-center rounded-full bg-bronze/12 text-bronze">
        {state === 'loading' ? (
          <span className="size-3 animate-spin rounded-full border-2 border-bronze/25 border-t-bronze motion-reduce:animate-none" />
        ) : (
          <Icon name={state === 'playing' ? 'close' : 'play'} size={12} />
        )}
      </span>
      {state === 'loading' ? 'بجهّز الصوت…' : state === 'playing' ? 'وقّف' : state === 'failed' ? 'الصوت مش متاح دلوقتي' : 'اسمعه تاني'}
    </button>
  )
}
