// The admin's "المؤشرات" (/api/v1/staff/insights). Shapes mirror backend services/insights.py, snake_case as sent.
// Every number is a count, a sum or a median of what the system recorded; money is in EGP.
import type { ApiClient } from './client'
import type { UnitStatus } from './units'

export type InsightsPeriod = 'today' | '7d' | '30d' | '90d' | 'month'
export type Tone = 'good' | 'watch' | 'info'

export type Kpi = {
  key: string
  label_ar: string
  value: number
  unit_ar: string | null
  money: boolean
  delta_pct: number | null // vs the period before, of the same length (null: nothing to compare with)
  good_when_up: boolean
  spark: number[] // one point a day, today last
  hint_ar: string | null
}
export type Headline = { tone: Tone; text_ar: string; link: string | null; weight: number }
export type DayPoint = { day: string; values: Record<string, number> }
export type Slice = { key: string; label_ar: string; count: number; value: number }
export type StockRow = { key: string; label_ar: string; group_ar: string; available: number; reserved: number; sold: number }
export type Progress = { key: string; label_ar: string; total: number; taken: number; construction_pct: number | null }
export type DemandRow = { key: string; label_ar: string; demand: number; supply: number }
export type UnitInterest = { code: string; label_ar: string; status: UnitStatus; views: number; favorites: number; asks: number; score: number }
export type StaleUnit = { code: string; label_ar: string; days_listed: number; views: number }
// from the ML lead score when it has scored (`probability`, the model's reasons), else from clear signals
export type HotCustomer = { customer_id: string; name: string; score: number; signals_ar: string[]; last_seen: string | null; probability?: number | null }

export type Insights = {
  period: InsightsPeriod
  period_ar: string
  since: string
  until: string
  generated_at: string
  demo: boolean
  has_demo: boolean
  kpis: Kpi[]
  headlines: Headline[]
  sales: {
    daily: DayPoint[] // sold · reserved · value
    by_type: Slice[]
    by_phase: Progress[]
    sold_m2_egp: number | null
    available_m2_egp: number | null
    per_month: number
    months_left: number | null
  }
  inventory: {
    buildings: StockRow[]
    markets: StockRow[]
    available_value_egp: number
    price_updating: number
    price_requests_pending: number
    stale: StaleUnit[]
  }
  customers: {
    funnel: { steps: Slice[]; worst_from: string | null; worst_to: string | null; worst_drop_pct: number | null }
    daily_new: DayPoint[]
    channels: Slice[]
    demand_types: DemandRow[]
    demand_budgets: DemandRow[]
    filters: Slice[]
    top_units: UnitInterest[]
    cold_units: UnitInterest[]
    hot: HotCustomer[]
    hot_source?: 'model' | 'rules'
  }
  agent: {
    daily: DayPoint[] // conversations · messages
    conversations: number
    messages_per_conversation: number | null
    handoff_rate_pct: number | null
    reasons: Slice[] // value = share of the requests, %
    tools: Slice[]
    no_source: number
    led_to_viewing: number
    voice_messages: number
    median_reply_s: number | null
  }
  team: {
    open_requests: number
    late_requests: number
    median_claim_min: number | null
    closed: number
    agreed: number
    viewings: DayPoint[] // attended · no_show
    support_threads: number
    support_waiting: number
    support_first_reply_min: number | null
    offers_sent: number
    offer_recipients: number
    offer_clicks: number
    overdue_reminders: number
    leaders: Slice[]
  }
}

export function insightsApi(api: ApiClient) {
  return {
    overview: (period: InsightsPeriod, demo: boolean, signal?: AbortSignal) =>
      api.get<Insights>(`/staff/insights?period=${period}${demo ? '&demo=true' : ''}`, { auth: true, signal }),
  }
}

export type InsightsApi = ReturnType<typeof insightsApi>
