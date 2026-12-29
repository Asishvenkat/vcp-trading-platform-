import { useState } from 'react'
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react'
import type { Snapshot, Stock } from '../types'
import { Catalog } from './Catalog'
import { Change, Pager, rupees, SearchStock, signed, tone } from './Shared'
import { defaults, matchStock, type MarketsProps } from './stocks'

const size = 60

function meanChange(stocks: Stock[]) {
  return stocks.reduce((acc, stock) => acc + stock.change, 0) / stocks.length
}

function Breadth({ data }: { data: Snapshot }) {
  const { stocks } = data
  const up = stocks.filter(s => s.change > 0).length
  const down = stocks.filter(s => s.change < 0).length
  const stats = [
    { label: 'Advancing', icon: ArrowUpRight, value: up, tone: 'green' },
    { label: 'Unchanged', icon: Minus, value: stocks.length - up - down, tone: 'muted' },
    { label: 'Declining', icon: ArrowDownRight, value: down, tone: 'red' },
  ]
  return <section className="panel mk-breadth">
    <div>
      <h3>Market breadth <small>{stocks.length} stocks</small></h3>
      <div className="mk-meter">
        {stats.map(s => <span key={s.label} style={{ width: (100 * s.value / stocks.length) + '%', background: 'var(--' + s.tone + ')' }}/>)}
      </div>
      <div className="mk-totals">{stats.map(({ label, icon: Icon, value, tone }) =>
        <span key={label}><Icon size={16} color={'var(--' + tone + ')'}/><b>{value}</b> {label}</span>
      )}</div>
    </div>
    <div><span>Equal-weight return</span><strong><Change value={meanChange(stocks)}/></strong></div>
    <div><span>Above 200 DMA</span><strong>{stocks.filter(s => s.ma200 > 0 && s.price > s.ma200).length} <small>/ {stocks.length}</small></strong></div>
    <Catalog rules={data.config.scanner}/>
  </section>
}

function Sectors({ stocks, sector, choose }: { stocks: Stock[]; sector: string; choose: (s: string) => void }) {
  const grouped = new Map<string, Stock[]>()
  for (const s of stocks) {
    if (!grouped.has(s.sector)) grouped.set(s.sector, [])
    grouped.get(s.sector)!.push(s)
  }
  const sectors = [...grouped].map(([name, list]) => ({ name, change: meanChange(list) })).sort((a, b) => b.change - a.change)
  const max = Math.max(...sectors.map(s => Math.abs(s.change)), 0.01)
  return <section className="panel mk-sectors">
    <h3>Sector returns</h3>
    <p>Equal-weighted · Select to filter</p>
    <div>{sectors.map(({ name, change }) =>
      <button key={name} aria-pressed={sector === name} onClick={() => choose(sector === name ? '' : name)}>
        <span>{name}</span>
        <span className="mk-sector-bar"><i className={tone(change)} style={{
          width: 50 * Math.abs(change) / max + '%', [change < 0 ? 'right' : 'left']: '50%',
        }}/></span>
        <Change value={change}/>
      </button>
    )}</div>
  </section>
}

export function Market({ data, navigate }: MarketsProps) {
  const [sector, setSector] = useState('')
  const [search, setSearch] = useState('')
  const [index, setIndex] = useState(0)
  const [sort, setSort] = useState('Change')
  const stocks = data.stocks.filter(s => matchStock(s, { ...defaults, search, sector }))
  stocks.sort((a, b) => sort === 'Change' ? b.change - a.change
    : sort === 'Sector' ? a.sector.localeCompare(b.sector) || b.change - a.change : a.symbol.localeCompare(b.symbol))
  const visible = stocks.slice(size * index, size * (index + 1))
  const choose = (s: string) => { setSector(s); setIndex(0) }
  if (!data.stocks.length) return <p className="panel mk-blank">No market data yet.</p>
  return <>
    <Breadth data={data}/>
    <div className="mk-map">
      <section className="panel mk-heat">
        <div className="mk-toolbar">
          <h3>{sector || 'NSE'} heatmap</h3>
          <div className="mk-fill"/>
          <SearchStock term={search} change={s => { setSearch(s); setIndex(0) }}/>
          <select value={sort} aria-label="Sort heatmap" onChange={e => { setSort(e.target.value); setIndex(0) }}>
            <option>Change</option><option>Sector</option><option>Symbol</option>
          </select>
        </div>
        <div className="mk-tiles">{visible.map(s => {
          const color = s.change > 0 ? 'green' : s.change < 0 ? 'red' : 'muted'
          const weight = Math.min(76, Math.round(14 + Math.abs(s.change) * 19))
          return <button key={s.symbol} onClick={() => navigate('analysis', s.symbol)}
            title={s.name + ' · ' + s.sector + ' · ' + rupees(s.price)}
            style={{ background: 'color-mix(in srgb, var(--mk-' + color + ') ' + weight + '%, var(--panel))' }}>
            <b>{s.symbol}</b><span>{signed(s.change)}</span>
          </button>
        })}</div>
        {!stocks.length && <div className="mk-blank">No matches in {sector || 'this universe'}.
          <button className="btn" onClick={() => { choose(''); setSearch('') }}>Clear filters</button>
        </div>}
        <div className="mk-foot">
          {sector ? <button className="mk-link" onClick={() => choose('')}>Show all sectors</button> : <span>Change from prior close</span>}
          <Pager total={stocks.length} index={index} size={size} onChange={setIndex}/>
        </div>
      </section>
      <Sectors stocks={data.stocks} sector={sector} choose={choose}/>
    </div>
  </>
}
