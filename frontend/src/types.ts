export type Instrument = {
  symbol: string; name: string; exchange: string; board: string; industry: string | null
  status: string; source: string
}
export type Account = {
  equity: string; cash: string; frozen: string; reserved: string; available: string
  drawdown: string | null; complete: boolean; risk_budget: string; remaining_portfolio_risk: string
  reserved_risk: string; position_risk: string; position_count: number | null; profile_id: number
}
export type Ledger = { id: number; kind: string; amount: string; created_at: string }
export type Portfolio = { position_risk: string; planned_risk: string; portfolio_limit: string; portfolio_utilization: string | null; industry_risk: Record<string, string> }
export type Bar = { day: string; open: string; close: string; low: string; high: string; volume: string | null }
export type Snapshot = { provider: string; adjustment: string; as_of: string; bars: Bar[] }
export type Metrics = {
  instrument: Instrument; date: string; expected_date: string | null; price: string; change: string | null
  atr: string | null; atr_period: number; atr_ratio: string | null; ma20: string | null; ma60: string | null
  prior_high20: string | null; prior_low20: string | null; provider: string; as_of: string
  complete: boolean; trading_status: string; adjustment: string
}
export type Watch = {
  id: number; symbol: string; instrument: Instrument; reason: string; entry_condition: string
  tags: string[]; note: string; created_at: string
}
export type Spec = {
  symbol: string; entry: string; lifecycle_trade_id?: number; trade_day?: string | null; risk_ratio?: string | null; mode: 'fixed' | 'turtle'
  stop_multiple?: string | null; add_interval?: string | null; max_units?: number | null
  strategy: string; tags?: string[]; entry_reason: string; exit_rule: string; target?: string | null
}
export type Check = { name: string; current: string | number | null; after: string | number | null; limit: string | number | null; status: 'BLOCK' | 'WARNING' | 'PASS'; reason: string }
export type Stage = {
  unit: number; price: string; quantity: number; total_shares: number; cash: string; average: string
  stop: string; cost_risk: string; open_risk: string; remaining_risk: string; checks: Check[]
}
export type Calculation = {
  valid: boolean; profile_id?: number; shares: number; stop?: string; risk?: string; risk_budget: string
  available_cash: string; equity: string; notional?: string; cash_required?: string; turtle_unit?: string
  buy_fee?: string
  sell_fee?: string; slippage?: string; per_share_risk?: string; risk_ratio?: string; symbol_ratio?: string
  checks: Check[]; add_path: Stage[]; limiting_factors: string[]; provider: string | null
  adjustment: string | null; as_of: string | null; trade_day: string
  indicators: Partial<Metrics>; instrument: Instrument
}
export type Plan = {
  id: number; symbol: string; status: 'DRAFT' | 'VALIDATED' | 'CANCELLED' | 'EXPIRED' | 'PARTIALLY_FILLED' | 'FILLED'
  reserved_cash: string; filled_quantity: number
  revision: number; profile_id: number; spec: Spec; profile_snapshot: Parameters
  validation_snapshot: Calculation | null; expires_at: string | null
}
export type Parameters = Record<string, string | number | Record<string, string>>
export type Profile = { id: number; previous_id: number | null; parameters: Parameters; reason: string; created_at: string }
