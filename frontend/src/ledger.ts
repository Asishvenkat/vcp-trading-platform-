export interface Position {
  id: string
  symbol: string
  qty: number
  entry: number
  price: number
  stop: number
  target: number
  opened_at: string
  unrealized: number
  partial: boolean
}
export type Costs = Record<
  'brokerage' | 'stt' | 'exchange' | 'sebi' | 'stamp' | 'gst' | 'dp' | 'other' | 'slippage' | 'spread',
  number
>
export interface Order {
  costs?: Costs
  submitted_at?: string
  due_at?: string
  delay_ms?: number
  submitted_quote?: number
  quote?: number
  id: string
  time: string
  symbol: string
  side: 'BUY' | 'SELL'
  qty: number
  filled: number
  price: number
  limit: number | null
  fees: number
  status: string
  reason: string
  source: string
}
export interface Trade {
  id: string
  time: string
  symbol: string
  entry: number
  exit: number
  qty: number
  pnl: number
  fees: number
  reason: string
  position_id: string
  opened_at: string
  closed: boolean
  notes: string
}
export interface Summary {
  costs?: Costs
  cash: number
  equity: number
  realized: number
  unrealized: number
  day_pnl: number
  exposure: number
  exposure_pct: number
  day_trades: number
  fees: number
  capital: number
}
export interface Mark {
  time: string
  equity: number
  drawdown_pct: number
}
export interface Metrics {
  total_return_pct: number
  cagr_pct: number | null
  win_rate_pct: number
  max_drawdown_pct: number
  profit_factor: number | null
  sharpe: number | null
  avg_profit: number
  avg_loss: number
  expectancy: number
  risk_reward: number | null
  consecutive_losses: number
  trades: number
  monthly_returns: { month: string; return_pct: number }[]
  equity_curve: Mark[]
}
export interface Research extends Metrics {
  in_sample: Metrics | null
  start: string
  end: string
  journal: Trade[]
  summary: Summary
  out_of_sample: Metrics | null
  disclosure: string
}
export interface Notice {
  id: string
  time: string
  kind: string
  message: string
  symbol?: string
}
export interface Ledger {
  summary: Summary
  metrics: Metrics
  positions: Position[]
  orders: Order[]
  trades: Trade[]
  notifications: Notice[]
  logs: Notice[]
  unread: number
  revision: number
  range: { start: string; end: string }
  length: number
  broker: { connected: boolean; configured: boolean; telegram: boolean; queue: string }
  schedule: Record<string, string>
}
