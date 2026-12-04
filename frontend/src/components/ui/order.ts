// The style that orders an item inside a <Reveal> (Reveal.tsx): the 1st, 2nd ... rises a little later.
import type { CSSProperties } from 'react'

export const order = (i: number) => ({ '--i': i }) as CSSProperties
