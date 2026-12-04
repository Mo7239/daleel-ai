// Recording what a signed-in customer browses (the recommender's input). The provider is TrackerProvider.tsx; outside
// it (a card alone in a test) every call does nothing.
import { createContext, use } from 'react'

import type { TrackEvent } from '@/lib/api'

/** Output of useTracker(). Each call is safe for a visitor: nothing is recorded. */
export type Tracker = {
  track: (event: TrackEvent) => void
  flush: (keepalive?: boolean) => void // the unit page's last dwell, before the tab closes
}

export const TrackerContext = createContext<Tracker>({ track: () => {}, flush: () => {} })

export function useTracker(): Tracker {
  return use(TrackerContext)
}
