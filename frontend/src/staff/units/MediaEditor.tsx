// A unit's photos and video, as they will be on the site: photos in order (the first is the cover), moved with the
// arrows, made the cover, taken out; more added (each one uploaded at once and shown while it goes up); the video
// uploaded or replaced — never just removed, a unit always has one. The parent keeps the result and saves it.
import { useRef, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { isApiError, type DeskPhoto, type DeskVideo, type UnitsDeskApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { MIN_PHOTOS } from './facts'

const PHOTO_TYPES = 'image/jpeg,image/png,image/webp'

type Props = {
  api: UnitsDeskApi
  photos: DeskPhoto[]
  video: DeskVideo | null
  maxPhotos: number
  maxImageMb: number
  maxVideoMb: number
  onChange: (photos: DeskPhoto[], video: DeskVideo | null) => void
  onBusy?: (busy: boolean) => void // uploads still going: the parent's save waits
}

/** "دقيقتين ونص" style is overkill here: "2:30". */
const length = (s?: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : null)

export function MediaEditor({ api, photos, video, maxPhotos, maxImageMb, maxVideoMb, onChange, onBusy }: Props) {
  const [uploading, setUploading] = useState(0)
  const [videoBusy, setVideoBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [watching, setWatching] = useState(false)
  const photoInput = useRef<HTMLInputElement>(null)
  const videoInput = useRef<HTMLInputElement>(null)
  const room = maxPhotos - photos.length

  const busy = (n: number, v: boolean) => onBusy?.(n > 0 || v)
  const addPhotos = async (files: File[]) => {
    const take = files.slice(0, room)
    const problems: string[] = files.length > room ? [`أقصى عدد ${maxPhotos} صور: اترفع أول ${room} بس.`] : []
    setErrors(problems)
    setUploading(take.length)
    busy(take.length, videoBusy)
    let current = photos
    for (const f of take) {
      try {
        if (f.size > maxImageMb * 1024 * 1024) throw new Error(`${f.name}: أكبر من ${maxImageMb} ميجا.`)
        const p = await api.uploadPhoto(f)
        if (!current.some((x) => x.key === p.key)) current = [...current, p]
        onChange(current, video)
      } catch (e) {
        problems.push(isApiError(e) ? `${f.name}: ${e.message}` : e instanceof Error ? e.message : `${f.name}: مترفعتش.`)
        setErrors([...problems])
      } finally {
        setUploading((n) => n - 1)
      }
    }
    busy(0, videoBusy)
  }
  const addVideo = async (f: File) => {
    setErrors([])
    if (f.size > maxVideoMb * 1024 * 1024) return setErrors([`الفيديو أكبر من ${maxVideoMb} ميجا.`])
    setVideoBusy(true)
    busy(uploading, true)
    try {
      onChange(photos, await api.uploadVideo(f))
    } catch (e) {
      setErrors([isApiError(e) ? e.message : 'الفيديو مترفعش. جرّب تاني.'])
    } finally {
      setVideoBusy(false)
      busy(uploading, false)
    }
  }
  const move = (i: number, to: number) => {
    const next = [...photos]
    const [p] = next.splice(i, 1)
    if (p) next.splice(to, 0, p)
    onChange(next, video)
  }

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">
          الصور{' '}
          <span className={cx('text-sm font-normal', photos.length < MIN_PHOTOS ? 'text-late-text' : 'text-muted')}>
            ({photos.length} من {maxPhotos}، أقل حاجة {MIN_PHOTOS}) · أول صورة هي الغلاف
          </span>
        </h2>
        {room > 0 && (
          <button type="button" onClick={() => photoInput.current?.click()} className="cursor-pointer text-sm text-bronze hover:underline">
            + ضيف صور
          </button>
        )}
        <input
          ref={photoInput}
          type="file"
          accept={PHOTO_TYPES}
          multiple
          hidden
          aria-label="ضيف صور"
          onChange={(e) => {
            const files = [...(e.target.files ?? [])]
            e.target.value = ''
            if (files.length) void addPhotos(files)
          }}
        />
      </div>
      {errors.length > 0 && (
        <Alert className="mt-3">
          {errors.map((m) => (
            <span key={m} className="block">
              {m}
            </span>
          ))}
        </Alert>
      )}

      <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
        {photos.map((p, i) => (
          <li key={p.key} className="relative overflow-hidden rounded-xl border border-line bg-ink">
            <img src={p.card} alt={`صورة ${i + 1}`} className="aspect-[4/3] w-full object-cover" />
            {i === 0 && <span className="absolute start-2 top-2 rounded-md bg-bronze px-2 py-0.5 text-[11.5px] font-semibold text-on-bronze">الغلاف</span>}
            <div className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-1 bg-ink/80 px-2 py-1.5 text-[12px]">
              <span className="flex gap-1">
                <button type="button" aria-label="قدّمها" disabled={i === 0} onClick={() => move(i, i - 1)} className="grid size-7 cursor-pointer place-items-center rounded bg-cream/10 hover:bg-cream/20 disabled:opacity-30">
                  <Icon name="chevronStart" size={14} />
                </button>
                <button type="button" aria-label="أخّرها" disabled={i === photos.length - 1} onClick={() => move(i, i + 1)} className="grid size-7 cursor-pointer place-items-center rounded bg-cream/10 hover:bg-cream/20 disabled:opacity-30">
                  <Icon name="chevronEnd" size={14} />
                </button>
                {i > 0 && (
                  <button type="button" onClick={() => move(i, 0)} className="cursor-pointer rounded bg-cream/10 px-1.5 hover:bg-cream/20">
                    خليها الغلاف
                  </button>
                )}
              </span>
              <button type="button" aria-label={`شيل صورة ${i + 1}`} onClick={() => onChange(photos.filter((x) => x.key !== p.key), video)} className="cursor-pointer px-1 text-late-text hover:underline">
                شيل
              </button>
            </div>
          </li>
        ))}
        {Array.from({ length: Math.max(0, uploading) }, (_, i) => (
          <li key={`up${i}`} className="grid aspect-[4/3] animate-pulse place-items-center rounded-xl border border-dashed border-line-strong text-sm text-muted">
            بترفع…
          </li>
        ))}
        {photos.length === 0 && uploading === 0 && (
          <li className="col-span-full">
            <button type="button" onClick={() => photoInput.current?.click()} className="w-full cursor-pointer rounded-xl border border-dashed border-line-strong px-4 py-10 text-sm text-muted hover:border-bronze/50 hover:text-cream">
              اختار من {MIN_PHOTOS} لـ {maxPhotos} صور للوحدة
            </button>
          </li>
        )}
      </ul>

      <div className={cx('mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-dashed px-4 py-3 text-sm', video ? 'border-line-strong' : 'border-late/40')}>
        <span>
          <span className="text-soft">الفيديو:</span>{' '}
          {videoBusy ? (
            <span className="text-muted">بيترفع…</span>
          ) : video ? (
            <button type="button" onClick={() => setWatching(true)} className="cursor-pointer text-muted underline-offset-4 hover:text-cream hover:underline">
              اتفرج {length(video.seconds) && <bdi dir="ltr">({length(video.seconds)})</bdi>}
            </button>
          ) : (
            <span className="text-late-text">لسه مترفعش</span>
          )}
        </span>
        <button type="button" disabled={videoBusy} onClick={() => videoInput.current?.click()} className="cursor-pointer text-bronze hover:underline disabled:opacity-50">
          {video ? 'غيّره' : 'ارفع الفيديو'}
        </button>
        <input
          ref={videoInput}
          type="file"
          accept="video/mp4"
          hidden
          aria-label="ارفع الفيديو"
          onChange={(e) => {
            const f = e.target.files?.[0]
            e.target.value = ''
            if (f) void addVideo(f)
          }}
        />
      </div>
      {watching && video && (
        <Modal title="فيديو الوحدة" onClose={() => setWatching(false)}>
          {/* eslint-disable-next-line jsx-a11y/media-has-caption -- a silent walk-through of the unit, no speech */}
          <video src={video.url} controls autoPlay playsInline className="mt-4 aspect-video w-full rounded-xl bg-ink" />
        </Modal>
      )}
      <p className="mt-2 text-[12px] text-faint">
        JPG أو PNG أو WebP لحد {maxImageMb} ميجا للصورة. فيديو MP4 واحد لحد 6 دقايق و{maxVideoMb} ميجا. الصور بتتصغّر لوحدها.
      </p>
    </div>
  )
}
