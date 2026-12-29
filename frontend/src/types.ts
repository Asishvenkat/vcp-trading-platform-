import type { Ledger } from './ledger'
export interface Bar {
  time: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  rvol: number
  spread: number
}
export interface Stock {
  symbol: string
  name: string
  sector: string
  price: number
  change: number
  status:
    | 'Rejected'
    | 'Developing VCP'
    | 'Valid VCP'
    | 'Near breakout'
    | 'Breakout detected'
    | 'Invalidated pattern'
  score: number
  rs: number
  pivot: number
  distance: number
  atr: number
  swing_low: number
  traded_value: number
  contractions: { start: string; end: string; depth: number }[]
  reasons: string[]
  ma50: number
  ma150: number
  ma200: number
  rvol: number
  volume: number
  spark: number[]
  entry: number
  stop: number
  target: number
}
export interface Analysis {
  stock: Stock
  history: Bar[]
  intraday: Bar[]
}
export interface Signal {
  id: string
  pivot: number
  entry: number
  mode: string
  expires: string
  symbol: string
  time: string
  price: number
  rvol: number
  status: string
  reason: string
}
export interface Snapshot extends Ledger {
  mode: 'demo' | 'live' | 'replay'
  feed_status: string
  demo_universe: string[]
  user: string
  date: string
  time: string
  cursor: number
  speed: number
  playing: boolean
  stocks: Stock[]
  watchlist: string[]
  signals: Signal[]
  auto: boolean
  halted: boolean
  last_scan: string
  config: Record<string, Record<string, number | string | boolean>>
}
