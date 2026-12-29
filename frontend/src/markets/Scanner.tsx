import { Fragment, useRef, useState } from 'react'
import {
  ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronRight, ListFilter, Plus, ScanLine, Settings2,
} from 'lucide-react'
import type { Stock } from '../types'
import { Change, Pager, price, Reasons, rupees, Score, SearchStock, signed, Stage, StockName, Watch } from './Shared'
import {
  columns, defaults, matchStock, sortStocks, stageNames, stages,
  type MarketsProps, type SortField, type StockFilters,
} from './stocks'

const pageSize = 20
const tips: Partial<Record<SortField, string>> = {
  score: 'VCP score out of 100',
  rs: 'Relative strength percentile',
  rvol: 'Relative volume',
  distance: 'Positive below the pivot, negative above it',
}

function RowDetails({ stock, navigate, trade }: Pick<MarketsProps, 'navigate'|'trade'> & { stock: Stock }) {
  const levels = [
    ['Pivot', rupees(stock.pivot)], ['Entry', rupees(stock.entry)],
    ['To pivot', stock.pivot ? signed(stock.distance) : '—'], ['RS', stock.rs.toFixed(1)],
    ['RVOL', stock.rvol.toFixed(2) + '×'], ['Volume', stock.volume.toLocaleString('en-IN')],
    ['Contractions', stock.contractions.map(c => c.depth.toFixed(1) + '%').join(' → ') || '—'],
  ]
  return <div className="mk-details">
    <div>
      <div className="mk-flex">
        <b>{stock.name}</b><Stage status={stock.status}/><Score value={stock.score}/>
      </div>
      <Reasons stock={stock}/>
      <dl className="mk-breakdown">{levels.map(([name, value]) =>
        <div key={name}><dt>{name}</dt><dd>{value}</dd></div>
      )}</dl>
    </div>
    <div className="mk-flex">
      <button className="btn" onClick={() => navigate('analysis', stock.symbol)}>View chart</button>
      <button className="btn primary" onClick={() => trade(stock.symbol)}>Paper trade</button>
    </div>
  </div>
}

function FilterFields({ filters, update, stocks }: {
  filters: StockFilters; update: (f: Partial<StockFilters>) => void; stocks: Stock[]
}) {
  const sectors = [...new Set(stocks.map(stock => stock.sector))].sort()
  return <div className="mk-criteria">
    <label>
      Sector
      <select value={filters.sector} onChange={e => update({ sector: e.target.value })}>
        <option value="">All sectors</option>
        {sectors.map(sector => <option key={sector}>{sector}</option>)}
      </select>
    </label>
    {(['minScore', 'minRS'] as const).map(field =>
      <label key={field}>
        {field === 'minRS' ? 'Minimum RS' : 'Minimum score'}
        <input type="number" min="0" max="100" placeholder="0" value={filters[field] || ''}
          onChange={e => update({ [field]: Math.max(0, Math.min(100, Number(e.target.value))) })}/>
      </label>
    )}
    <button className="btn" onClick={() => update(defaults)}>Clear filters</button>
  </div>
}

export function Scanner({ data, page, watch, trade, navigate, scan }: MarketsProps) {
  const [filters, setFilters] = useState(defaults)
  const [showFilters, setShowFilters] = useState(false)
  const [sort, setSort] = useState<{ field: SortField; ascending: boolean }>({ field: 'score', ascending: false })
  const [expanded, setExpanded] = useState('')
  const [index, setIndex] = useState(0)
  const top = useRef<HTMLElement>(null)
  const watchOnly = page === 'watchlist'
  const watched = new Set(data.watchlist)
  const stocks = watchOnly ? data.stocks.filter(s => watched.has(s.symbol)) : data.stocks
  const matches = stocks.filter(s => matchStock(s, { ...filters, stage: '' }))
  const rows = sortStocks(matches.filter(s => !filters.stage || filters.stage === s.status), sort.field, sort.ascending)
  const current = Math.max(0, Math.min(index, Math.ceil(rows.length / pageSize) - 1))
  const visible = rows.slice(current * pageSize, (current + 1) * pageSize)
  const active = [filters.minRS, filters.minScore, filters.sector].filter(Boolean).length
  const update = (next: Partial<StockFilters>) => {
    setFilters({ ...filters, ...next })
    setIndex(0)
  }

  return <section className="panel mk-scanner" ref={top}>
    <div className="mk-toolbar">
      <SearchStock term={filters.search} change={search => update({ search })}/>
      <button className="btn" aria-expanded={showFilters} onClick={() => setShowFilters(!showFilters)}>
        <ListFilter size={16}/>Filters{active > 0 && ' (' + active + ')'}
      </button>
      <span className="mk-fill"/>
      {watchOnly
        ? <button className="btn primary" onClick={() => navigate('scanner')}><Plus size={16}/>Add stocks</button>
        : <>
          <button className="btn" onClick={() => navigate('strategy')}><Settings2 size={16}/>Scan rules</button>
          <button className="btn primary" onClick={scan}><ScanLine size={16}/>Run scan</button>
        </>}
    </div>
    {showFilters && <FilterFields filters={filters} update={update} stocks={data.stocks}/>}
    <div className="mk-stages" role="group" aria-label="VCP stage">
      <button aria-pressed={!filters.stage} onClick={() => update({ stage: '' })}>All <b>{matches.length}</b></button>
      {stageNames.map(stage => <button key={stage} aria-pressed={stage === filters.stage}
        onClick={() => update({ stage })}>
        {stages[stage]} <b>{matches.filter(s => s.status === stage).length}</b>
      </button>)}
    </div>
    <div className="mk-table-wrap">
      <table className="mk-table" aria-label={watchOnly ? 'Watched stocks' : 'Scan results'}>
        <thead><tr>
          <th aria-label="Watchlist"/>
          {(Object.keys(columns) as SortField[]).map(key => {
            const selected = sort.field === key
            const SortIcon = selected ? sort.ascending ? ArrowUp : ArrowDown : ArrowUpDown
            return <th key={key} data-field={key}
              aria-sort={!selected ? 'none' : sort.ascending ? 'ascending' : 'descending'}>
              <button onClick={() => {
                setSort({ field: key, ascending: selected ? !sort.ascending : ['symbol', 'distance', 'status'].includes(key) })
                setIndex(0)
              }} title={tips[key]}>
                {columns[key]}<SortIcon size={12}/>
              </button>
            </th>
          })}
          <th aria-label="Details"/>
        </tr></thead>
        <tbody>{visible.map(s => {
          const open = expanded === s.symbol
          return <Fragment key={s.symbol}>
            <tr data-open={open}>
              <td><Watch data={data} watch={watch} symbol={s.symbol}/></td>
              <td data-field="symbol"><StockName stock={s} navigate={navigate}/></td>
              <td data-field="price">{price(s.price)}</td>
              <td data-field="change"><Change value={s.change}/></td>
              <td data-field="score"><Score value={s.score}/></td>
              <td data-field="status"><Stage status={s.status}/></td>
              <td data-field="pivot">{price(s.pivot)}</td>
              <td data-field="distance">{s.pivot ? signed(s.distance) : '—'}</td>
              <td data-field="rs">{s.rs.toFixed(1)}</td>
              <td data-field="rvol">{s.rvol.toFixed(2)}×</td>
              <td>
                <button className="mk-open" aria-expanded={open} aria-label={'Details for ' + s.symbol}
                  onClick={() => setExpanded(open ? '' : s.symbol)}>
                  {open ? <ChevronDown size={16}/> : <ChevronRight size={16}/>}
                </button>
              </td>
            </tr>
            {open && <tr><td colSpan={11}><RowDetails stock={s} navigate={navigate} trade={trade}/></td></tr>}
          </Fragment>
        })}</tbody>
      </table>
    </div>
    {!visible.length && <div className="mk-blank">
      {watchOnly && !stocks.length
        ? <>Star a stock in the scanner to follow it here.<button className="btn" onClick={() => navigate('scanner')}>Open scanner</button></>
        : <>No stocks match these filters.<button className="btn" onClick={() => update(defaults)}>Clear filters</button></>}
    </div>}
    <div className="mk-foot">
      <span>{watchOnly ? 'Watchlist' : 'Last scan'} · {watchOnly ? data.time : data.last_scan} IST</span>
      <Pager total={rows.length} index={current} size={pageSize} onChange={value => {
        setIndex(value)
        top.current?.scrollIntoView?.({ block: 'start' })
      }}/>
    </div>
  </section>
}
