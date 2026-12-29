import { ChevronLeft, ChevronRight, Search, Star, X } from 'lucide-react'
import type { Stock } from '../types'
import { stages, type MarketsProps } from './stocks'

const indian = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
export const price = (value: number) => value > 0 ? indian.format(value) : '—'
export const rupees = (value: number) => value > 0 ? '₹' + price(value) : '—'
export const signed = (change: number) => (change > 0 ? '+' : '') + change.toFixed(2) + '%'
export const tone = (value: number) => value > 0 ? 'positive' : value < 0 ? 'negative' : 'muted'

export function Change({ value }: { value: number }) {
  return <span className={tone(value)}>{signed(value)}</span>
}

export function Stage({ status }: { status: Stock['status'] }) {
  return <span className="mk-stage" data-stage={status} title={status}>{stages[status]}</span>
}

export function Score({ value }: { value: number }) {
  return <span className="mk-score" data-grade={value >= 80 ? 'high' : value >= 60 ? 'mid' : 'low'}>
    <span><i style={{ width: value + '%' }}/></span>{Math.round(value)}
  </span>
}

export function Watch({ symbol, data, watch }: Pick<MarketsProps, 'symbol'|'data'|'watch'>) {
  const active = data.watchlist.includes(symbol)
  const label = active ? 'Remove ' + symbol + ' from watchlist' : 'Add ' + symbol + ' to watchlist'
  return <button title={label} aria-label={label} aria-pressed={active} className="mk-star"
    onClick={() => watch(symbol)}>
    <Star size={16} fill={active ? 'currentColor' : 'none'}/>
  </button>
}

export function StockName({ stock, navigate }: { stock: Stock; navigate: MarketsProps['navigate'] }) {
  return <button className="mk-symbol" data-label={stages[stock.status]} onClick={() => navigate('analysis', stock.symbol)}
    aria-label={'Analyze ' + stock.symbol} title={stock.name + ' · ' + stock.sector}>
    <b>{stock.symbol}</b>
    <small>{stock.name}</small>
  </button>
}

export function SearchStock({ term, change }: { term: string; change: (value: string) => void }) {
  return <div className="mk-search">
    <Search size={15}/>
    <input aria-label="Search stocks" placeholder="Search stocks" value={term}
      onChange={e => change(e.target.value)}/>
    {term && <button aria-label="Clear search" onClick={() => change('')}><X size={14} /></button>}
  </div>
}

export function Reasons({ stock }: { stock: Stock }) {
  return <ul className="mk-reasons">
    {stock.reasons.map((r, i) => <li key={i}>{r}</li>)}
    {!stock.reasons.length && <li>{stock.status}</li>}
  </ul>
}

export function Pager({ total, index, size, onChange }: {
  total: number; index: number; size: number; onChange: (i: number) => void
}) {
  if (!total) return null
  return <div className="mk-pager">
    <span>{index * size + 1}–{Math.min(total, (index + 1) * size)} of {total}</span>
    {total > size && <>
      <button className="btn icon" aria-label="Previous page" disabled={index === 0}
        onClick={() => onChange(index - 1)}><ChevronLeft size={16}/></button>
      <button className="btn icon" aria-label="Next page" disabled={(index + 1) * size >= total}
        onClick={() => onChange(index + 1)}><ChevronRight size={16}/></button>
    </>}
  </div>
}
