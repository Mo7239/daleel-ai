// The unit's photos: a big one, the small ones beside it (the last shows "+3 صور"), arrows, a counter, and a
// full-screen view. Keyboard arrows and finger swipes work. Reading is right-to-left, so "next" is to the LEFT:
// the left arrow key and a swipe to the right both go forward, like turning the pages of an Arabic book.
import { useEffect, useRef, useState } from 'react'

import { Icon } from '@/components/ui/Icon'
import type { UnitPhoto } from '@/lib/api'
import { cx } from '@/lib/cx'

const THUMBS = 4
const SWIPE_PX = 40

/** Input: the photos (cover first) and the unit's title (for the images' descriptions). */
export function Gallery({ photos, title }: { photos: UnitPhoto[]; title: string }) {
  const [index, setIndex] = useState(0)
  const [full, setFull] = useState(false)
  const count = photos.length
  if (count === 0) return <NoPhotos />

  const go = (step: number) => setIndex((i) => (i + step + count) % count)
  const current = photos[index] ?? photos[0]!
  const alt = `${title}، صورة ${index + 1} من ${count}`
  const extra = count - THUMBS

  return (
    <div className="grid gap-2.5 lg:h-[470px] lg:grid-cols-[minmax(0,1fr)_170px] lg:grid-rows-[minmax(0,1fr)]">
      <Stage photo={current} alt={alt} index={index} count={count} onStep={go} onFull={() => setFull(true)} />

      {count > 1 && (
        <div className="grid grid-cols-4 gap-2.5 lg:grid-cols-1 lg:grid-rows-4">
          {photos.slice(0, THUMBS).map((p, i) => {
            const more = i === THUMBS - 1 && extra > 0
            return (
              <button
                key={p.card}
                type="button"
                aria-label={more ? `كل الصور (${count})` : `صورة ${i + 1}`}
                aria-pressed={i === index}
                onClick={() => (more ? (setIndex(i), setFull(true)) : setIndex(i))}
                className={cx(
                  'relative aspect-[4/3] cursor-pointer overflow-hidden rounded-xl border lg:aspect-auto',
                  i === index ? 'border-bronze outline-2 -outline-offset-2 outline-bronze' : 'border-line hover:border-line-strong',
                )}
              >
                <img src={p.card} alt="" loading="lazy" decoding="async" className="absolute inset-0 size-full object-cover" />
                {more && (
                  <span className="absolute inset-0 grid place-items-center bg-ink/60 text-sm">
                    <span>
                      <bdi dir="ltr">+{extra + 1}</bdi> صور
                    </span>
                  </span>
                )}
              </button>
            )
          })}
        </div>
      )}

      {full && <FullScreen photos={photos} title={title} index={index} onStep={go} onClose={() => setFull(false)} />}
    </div>
  )
}

function Stage({ photo, alt, index, count, onStep, onFull }: {
  photo: UnitPhoto
  alt: string
  index: number
  count: number
  onStep: (step: number) => void
  onFull: () => void
}) {
  const startX = useRef<number | null>(null)
  return (
    <div
      role="group"
      aria-roledescription="معرض صور"
      aria-label="صور الوحدة"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft') onStep(1)
        if (e.key === 'ArrowRight') onStep(-1)
      }}
      onPointerDown={(e) => (startX.current = e.clientX)}
      onPointerUp={(e) => {
        if (startX.current === null) return
        const dx = e.clientX - startX.current
        startX.current = null
        if (Math.abs(dx) > SWIPE_PX) onStep(dx > 0 ? 1 : -1)
      }}
      className="relative aspect-[16/10] touch-pan-y overflow-hidden rounded-2xl border border-line bg-surface outline-none select-none focus-visible:border-bronze-line lg:aspect-auto"
    >
      <img src={photo.large} alt={alt} decoding="async" draggable={false} className="absolute inset-0 size-full object-cover" />
      {count > 1 && (
        <>
          <Arrow side="start" label="الصورة اللي قبلها" onClick={() => onStep(-1)} />
          <Arrow side="end" label="الصورة اللي بعدها" onClick={() => onStep(1)} />
        </>
      )}
      <div className="absolute start-3.5 bottom-3.5 flex gap-2 text-[12.5px]">
        <span className="flex items-center gap-1.5 rounded-[9px] border border-line-strong bg-ink/70 px-2.5 py-1.5" aria-live="polite">
          <Icon name="photo" size={14} />
          {index + 1} / {count}
        </span>
        <button
          type="button"
          onClick={onFull}
          className="flex cursor-pointer items-center gap-1.5 rounded-[9px] border border-line-strong bg-ink/70 px-2.5 py-1.5 hover:bg-ink/90"
        >
          <Icon name="expand" size={14} />
          شاشة كاملة
        </button>
      </div>
    </div>
  )
}

function Arrow({ side, label, onClick }: { side: 'start' | 'end'; label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      onPointerDown={(e) => e.stopPropagation()} // a tap on an arrow is not the start of a swipe
      className={cx(
        'absolute top-1/2 grid size-10 -translate-y-1/2 cursor-pointer place-items-center rounded-full border border-line-strong bg-ink/60 hover:bg-ink/85',
        side === 'start' ? 'start-3.5' : 'end-3.5',
      )}
    >
      <Icon name={side === 'start' ? 'chevronStart' : 'chevronEnd'} />
    </button>
  )
}

/** The photos over the whole screen (the gallery size). Escape or the close button closes it; the arrow keys still work. */
function FullScreen({ photos, title, index, onStep, onClose }: {
  photos: UnitPhoto[]
  title: string
  index: number
  onStep: (step: number) => void
  onClose: () => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'ArrowLeft') onStep(1)
      if (e.key === 'ArrowRight') onStep(-1)
    }
    document.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [onClose, onStep])
  const photo = photos[index] ?? photos[0]!
  return (
    <div role="dialog" aria-modal="true" aria-label="كل الصور" className="fixed inset-0 z-50 flex flex-col bg-ink/96 backdrop-blur-sm">
      <div className="flex items-center justify-between px-4 py-3 text-sm text-soft sm:px-8">
        <span aria-live="polite">
          {index + 1} / {photos.length}
        </span>
        <button
          type="button"
          aria-label="اقفل"
          onClick={onClose}
          className="grid size-10 cursor-pointer place-items-center rounded-full border border-line-strong hover:bg-cream/8"
        >
          <Icon name="close" />
        </button>
      </div>
      <div className="relative min-h-0 flex-1 px-4 pb-6 sm:px-16">
        <img src={photo.large} alt={`${title}، صورة ${index + 1} من ${photos.length}`} className="size-full object-contain" />
        {photos.length > 1 && (
          <>
            <Arrow side="start" label="الصورة اللي قبلها" onClick={() => onStep(-1)} />
            <Arrow side="end" label="الصورة اللي بعدها" onClick={() => onStep(1)} />
          </>
        )}
      </div>
    </div>
  )
}

function NoPhotos() {
  return (
    <div className="grid aspect-[16/10] place-items-center rounded-2xl border border-line bg-[radial-gradient(120%_90%_at_70%_10%,rgb(212_162_108/0.18),transparent_60%),linear-gradient(170deg,#2a2119,#14120f_75%)] lg:aspect-auto lg:h-[470px]">
      <div className="text-center text-muted">
        <Icon name="building" size={52} strokeWidth={1.2} className="mx-auto text-bronze/50" />
        <p className="mt-3 text-sm">صور الوحدة جاية قريب</p>
      </div>
    </div>
  )
}
