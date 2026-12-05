// A layout as the customer will see it (batch T3): its tour in a dialog almost the size of the screen.
import { useEffect, useState } from 'react'

import { TourView } from '@/components/tour/TourView'
import { Alert } from '@/components/ui/Alert'
import { isApiError, type Tour, type ToursApi } from '@/lib/api'

import { Modal } from '../Modal'

export function LayoutPreview({ api, project, layout, onClose }: { api: ToursApi; project: string; layout: string; onClose: () => void }) {
  const [tour, setTour] = useState<Tour | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const ctrl = new AbortController()
    api
      .preview(project, layout, ctrl.signal)
      .then(setTour)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب النموذج.'))
    return () => ctrl.abort()
  }, [api, project, layout])
  return (
    <Modal title={`معاينة ${layout} · زي ما العميل هيشوفه`} wide="screen" onClose={onClose}>
      <div className="mt-4">
        {error && <Alert>{error}</Alert>}
        {!tour && !error && <div className="h-[60vh] animate-pulse rounded-[22px] bg-surface" />}
        {tour && <TourView tour={tour} />}
      </div>
    </Modal>
  )
}
