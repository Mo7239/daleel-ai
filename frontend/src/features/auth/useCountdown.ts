// "تقدر تطلب كود تاني بعد 0:42". Counts down to a fixed moment (not "minus one every second"),
// so a phone that sleeps or a background tab still shows the right time when it wakes up.
import { useCallback, useEffect, useState } from 'react'

/** Output: seconds left (0 = allowed now), and restart(n) after a new code is sent. */
export function useCountdown(initialSeconds: number): { secondsLeft: number; restart: (seconds: number) => void } {
  const [endsAt, setEndsAt] = useState(() => Date.now() + initialSeconds * 1000)
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (now >= endsAt) return
    const timer = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(timer)
  }, [endsAt, now])

  const restart = useCallback((seconds: number) => {
    const start = Date.now()
    setNow(start)
    setEndsAt(start + seconds * 1000)
  }, [])

  return { secondsLeft: Math.max(0, Math.ceil((endsAt - now) / 1000)), restart }
}

/** 42 → "0:42", 75 → "1:15". */
export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}