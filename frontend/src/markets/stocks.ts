import type { Snapshot, Stock } from '../types'

export interface MarketsProps {
  page: string
  symbol: string
  data: Snapshot
  navigate: (page: string, symbol?: string) => void
  watch: (symbol: string) => void
  trade: (symbol: string, side?: 'BUY'|'SELL') => void
  scan: () => void
}

export const stages = {
  'Breakout detected': 'Breakout',
  'Near breakout': 'Near breakout',
  'Valid VCP': 'Valid VCP',
  'Developing VCP': 'Developing',
  'Invalidated pattern': 'Invalidated',
  'Rejected': 'Rejected',
} as const
export const stageNames = Object.keys(stages) as Stock['status'][]

export const columns = {
  symbol: 'Stock', price: 'Price (₹)', change: 'Change', score: 'Score',
  status: 'Pattern', pivot: 'Pivot (₹)', distance: 'To pivot', rs: 'RS', rvol: 'RVOL',
} as const
export type SortField = keyof typeof columns
export type StockFilters = {
  stage: Stock['status'] | ''
  sector: string
  minScore: number
  minRS: number
  search: string
}
export const defaults: StockFilters = { stage: '', sector: '', minScore: 0, minRS: 0, search: '' }

export function matchStock(s: Stock, f: StockFilters) {
  const text = f.search.trim().toLowerCase()
  return (!f.stage || f.stage === s.status)
    && (!f.sector || f.sector === s.sector)
    && s.score >= f.minScore && s.rs >= f.minRS
    && (!text || (s.symbol + ' ' + s.name + ' ' + s.sector).toLowerCase().includes(text))
}

export function sortStocks(stocks: Stock[], field: SortField, ascending: boolean) {
  return [...stocks].sort((a, b) => {
    const order = stageNames.indexOf(a.status) - stageNames.indexOf(b.status)
    if ((field === 'pivot' || field === 'distance') && (!a.pivot || !b.pivot)) {
      return Number(!a.pivot) - Number(!b.pivot) || b.score - a.score
    }
    const gap = field === 'status' ? order : field === 'symbol'
      ? a.symbol.localeCompare(b.symbol) : a[field] - b[field]
    return (ascending ? gap : -gap) || order || b.score - a.score || a.symbol.localeCompare(b.symbol)
  })
}

export const entryModes: Record<string, string> = {
  advance: 'Stop-limit',
  realtime: 'Price + volume',
  close: '5-minute close',
}

export function signalClock(text: string) {
  return text?.includes('T') ? text.slice(11, 16) : text?.slice(0, 5) || '—'
}
