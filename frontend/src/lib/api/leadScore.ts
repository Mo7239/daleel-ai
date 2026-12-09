// The ML lead score (batches L2–L3): /api/v1/staff/lead-score. Shapes mirror backend services/lead_score.py.
// A probability is 0–1 (the chance of reserving or buying within 30 days, calibrated); SHAP contributions are in the
// model's log-odds: the average lead's `bias` plus every contribution is the lead's own `raw_log_odds`.
import type { ApiClient } from './client'

export type LeadBand = 'hot' | 'warm' | 'cold'
export const BAND_AR: Record<LeadBand, string> = { hot: 'ساخن', warm: 'دافي', cold: 'بارد' }

export type TestNumbers = { pr_auc: number; roc_auc: number; recall_top10: number; precision_top10: number; brier: number | null }
export type BandNumbers = { band: LeadBand; label_ar: string; share: number; buy_rate: number; buyers_caught: number }
export type ModelVersionRow = { version: string; trained_at: string; active: boolean; fit_to_use: boolean; on_disk: boolean; model: TestNumbers | null; rule: TestNumbers | null }

export type LeadModelPage = {
  active: ModelVersionRow | null
  horizon_days: number | null
  data: {
    source: string
    customers: number
    buyers: number
    days: number
    rows: Record<'train' | 'tune' | 'test', number>
    positives: Record<'train' | 'tune' | 'test', number>
  } | null
  compared: Partial<Record<'rule' | 'logistic' | 'model' | 'ceiling', TestNumbers>>
  bands: BandNumbers[]
  rule_hot: BandNumbers | null
  calibration: { predicted: number; observed: number; n: number }[]
  importance: { feature: string; label_ar: string; mean_abs_shap: number }[]
  report_md: string | null
  versions: ModelVersionRow[]
  last_run: string | null
  scored_now: Record<LeadBand, number>
}

export type LeadScoreRun = { version: string; scored: number; written: number; bands: Record<LeadBand, number>; at: string }

export type ScoredLead = {
  lead_id: string
  customer_id: string
  name: string
  project_code: string
  probability: number
  band: LeadBand
  band_ar: string
  reasons_for: string[]
  reasons_against: string[]
  scored_at: string
  version: string
}

export type ShapRow = { feature: string; label_ar: string; value: number | null; contribution: number }
export type Explained = { probability: number; bias: number; raw_log_odds: number; features: ShapRow[] }
export type LeadStory = { latest: ScoredLead | null; history: { at: string; probability: number; band: LeadBand }[]; explained: Explained | null }
export type CustomerScore = { leads: LeadStory[] }

export function leadScoreApi(api: ApiClient) {
  return {
    page: (signal?: AbortSignal) => api.get<LeadModelPage>('/staff/lead-score', { auth: true, signal }),
    activate: (version: string) => api.post<ModelVersionRow>(`/staff/lead-score/versions/${encodeURIComponent(version)}/activate`, undefined, { auth: true }),
    run: () => api.post<LeadScoreRun>('/staff/lead-score/run', undefined, { auth: true }),
    leads: (band: LeadBand | null, limit = 200, signal?: AbortSignal) => api.get<ScoredLead[]>(`/staff/lead-score/leads?limit=${limit}${band ? `&band=${band}` : ''}`, { auth: true, signal }),
    customer: (id: string, signal?: AbortSignal) => api.get<CustomerScore>(`/staff/lead-score/customers/${id}`, { auth: true, signal }),
  }
}
