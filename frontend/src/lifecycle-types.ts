import type { Check } from './types'

export type ExecutionInput = {
  request_key: string
  instrument_id: string
  plan_id?: number | null
  broker_execution_id?: string
  side: 'BUY' | 'SELL'
  execution_reason: string
  quantity: number
  price: string
  commission?: string
  transfer_fee?: string
  stamp_duty?: string
  other_fees?: string
  execution_time: string
  reference_price?: string
  source?: string
  notes?: string
  manual_initial_stop?: string
  manual_n?: string
}

export type Execution = ExecutionInput & {
  execution_id: number
  trade_id: number | null
  trade_date: string
  status: 'BOOKED' | 'RECONCILIATION_REQUIRED' | 'SUPERSEDED'
  replaces_id: number | null
  fees?: string
  violations?: string[]
  reconciliation_reason?: string
  price_deviation?: string | null
  quantity_deviation?: number | null
  fee_deviation?: string | null
  risk_deviation?: string | null
}

export type StopHistory = {
  old_stop: string | null
  new_stop: string
  method: string
  effective_at: string
  calculated_at: string
  reason: string
  source: string
}

export type Trade = {
  id: number
  symbol: string
  status: 'OPEN' | 'CLOSED' | 'RECONCILIATION_REQUIRED'
  opened_at: string
  closed_at: string | null
  quantity: number
  sellable: number | null
  average_cost: string | null
  remaining_basis: string
  current_price: string | null
  last_fill_price: string | null
  market_day: string | null
  market_source: string | null
  unrealized_pnl: string | null
  frozen_n: string | null
  current_n: string | null
  frozen_r0: string | null
  temporary_r0: string | null
  current_r: string | null
  stop: string | null
  units: { number: number; quantity: number; complete: boolean; gross: string; fees: string }[]
  next_add: string | null
  next_stop?: { price: string; method: string; effective_at: string } | null
  cost_risk: string | null
  remaining_cost_risk: string | null
  open_risk: string | null
  penetration: string | null
  max_stop_penetration: string
  stop_breached: boolean
  complete?: boolean
  reconciliation_pending?: boolean
  strategy: string | null
  net_pnl: string | null
  r_multiple: string | null
  holding_sessions: number
  holding_sessions_complete: boolean
  mae: string | null
  mfe: string | null
  max_open_risk: string
  max_cost_risk: string
  max_cash: string
  total_fees: string
  corporate_cash: string
  buy_amount: string
  add_count: number
  exit_reason: string
  estimation_limit: string
}

export type RiskEvent = {
  id: number
  trade_id: number | null
  kind: string
  detail: Record<string, unknown>
  recorded_at: string
  acknowledged_at: string | null
}

export type Review = {
  entry_logic: string; exit_reason: string; followed_rules?: boolean
  execution_issues: string; improvements: string
}

export type TradeDetail = Trade & {
  lots: { id: number; execution_id: number; day: string; quantity: number; remaining: number; price: string;
    sellable_on: string | null; fee: string; basis: string; unit: number }[]
  stops: StopHistory[]
  events: RiskEvent[]
  reviews: { id: number; data: Review; created_at: string }[]
  executions: Execution[]
}

export type AddPreview = {
  plan_id?: number; valid: boolean; entry: string; trigger: string; stop: string
  prior_quantity: number; shares: number; total_shares: number
  prior_cost: string; after_cost: string; cash_required: string
  prior_open_risk: string; open_risk: string; cost_risk: string; independent_cost_risk: string
  risk: string; checks: Check[]
}

export type CorporateAction = {
  id: number; trade_id: number; status: string
  data: { kind: string; source: string; announcement_date: string; record_date: string; ex_date: string;
    payment_date?: string; external_key: string; trade_id: number
    share_factor?: string; price_factor?: string; cash_amount?: string }
}
