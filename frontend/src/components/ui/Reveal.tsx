// A block that rises into place when it scrolls into view (once), so a long page unfolds instead of standing still.
// Its children marked `reveal-item` (with style order(i) from ./order.ts) follow one after another. The look is in
// theme.css (.reveal); people who asked their system for less motion get it in place at once. Without
// IntersectionObserver (old browsers, the tests) the block is simply shown.
import { useEffect, useRef, useState, type ComponentProps } from 'react'

import { cx } from '@/lib/cx'

export function Reveal({ className, children, ...rest }: ComponentProps<'div'>) {
  const box = useRef<HTMLDivElement>(null)
  const [shown, setShown] = useState(() => typeof IntersectionObserver === 'undefined')
  useEffect(() => {
    const el = box.current
    if (shown || !el) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          setShown(true)
          observer.disconnect()
        }
      },
      { threshold: 0.12, rootMargin: '0px 0px -8% 0px' },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [shown])
  return (
    <div ref={box} data-shown={shown || undefined} className={cx('reveal', className)} {...rest}>
      {children}
    </div>
  )
}
