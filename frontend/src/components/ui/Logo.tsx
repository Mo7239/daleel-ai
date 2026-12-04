import logoUrl from '@/assets/logo.png'

/** Input of <Logo>.
 *  size   — width = height in px. Site header: 36. Login page: 160+.
 *  framed — the bronze corner frame from the logo (Brand board: only on the page's MOST important element). */
type LogoProps = {
  size?: number
  framed?: boolean
  className?: string
}

/** Daleel's mark. The file has a black background: `mix-blend-lighten` melts it into whatever is behind it
 *  (the ink page, the glow of the login side). Don't put it INSIDE an element with a transform / filter /
 *  opacity animation: that starts a new layer where the page is invisible and the black square shows. */
export function Logo({ size = 36, framed = false, className = '' }: LogoProps) {
  const image = (
    <img
      src={logoUrl}
      alt="شعار دليل"
      width={size}
      height={size}
      className="block mix-blend-lighten select-none"
      draggable={false}
    />
  )
  if (!framed) return <span className={`inline-block ${className}`}>{image}</span>

  // physical left/right on purpose: the corners copy the logo itself, they must not flip with RTL
  const corner = Math.round(size * 0.28) // frame corners grow with the logo
  const gap = Math.round(size * 0.12)
  return (
    <span className={`relative inline-block ${className}`} style={{ padding: gap }}>
      <span
        aria-hidden
        className="absolute top-0 left-0 border-bronze-line border-t-[5px] border-l-[5px]"
        style={{ width: corner, height: corner }}
      />
      <span
        aria-hidden
        className="absolute right-0 bottom-0 border-bronze-line border-r-[5px] border-b-[5px]"
        style={{ width: corner, height: corner }}
      />
      {image}
    </span>
  )
}