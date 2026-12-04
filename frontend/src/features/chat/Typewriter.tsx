// Types a reply out with a blinking cursor, then tells the message it's done (its cards and quick replies appear
// only then). The markdown is rendered on every frame, so bold text and lists take shape as they're typed.
// Every assistant message uses it (animate=false: the whole text at once), so the text is never swapped for another
// element when typing ends.
import { useEffect, useRef, useState } from 'react'

import { Markdown } from './Markdown'
import { instantReplies, shownChars } from './reveal'

export function Typewriter({ text, animate, onDone }: { text: string; animate: boolean; onDone: () => void }) {
  const [instant] = useState(() => !animate || instantReplies())
  const [count, setCount] = useState(instant ? text.length : 0)
  const done = count >= text.length
  const doneRef = useRef(onDone)
  useEffect(() => {
    doneRef.current = onDone
  })

  useEffect(() => {
    if (instant) return
    const start = performance.now()
    let frame = 0
    const tick = (now: number) => {
      const next = shownChars(text.length, now - start)
      setCount(next)
      if (next < text.length) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [text, instant])

  useEffect(() => {
    if (done && animate) doneRef.current()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the typing ends
  }, [done])

  return (
    <div aria-busy={!done}>
      <Markdown text={done ? text : text.slice(0, count)} />
      {!done && <span aria-hidden className="ms-0.5 inline-block h-[18px] w-2 animate-pulse rounded-[2px] bg-bronze align-[-3px]" />}
    </div>
  )
}
