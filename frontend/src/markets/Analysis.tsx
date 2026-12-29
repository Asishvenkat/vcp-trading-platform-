import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowLeft, ArrowUpRight, CircleAlert, RefreshCw } from 'lucide-react'
import { api } from '../api'
import { signed as signedMoney } from '../ui'
import type { Analysis, Stock } from '../types'
import { PriceChart } from './Chart'
import { Change, Reasons, rupees, Score, signed, Stage, Watch } from './Shared'
import type { MarketsProps } from './stocks'

function Technicals({ stock }: { stock: Stock }) {
  const indicators = [
    ['50 DMA', rupees(stock.ma50)], ['150 DMA', rupees(stock.ma150)], ['200 DMA', rupees(stock.ma200)],
    ['ATR', rupees(stock.atr)], ['Swing low', rupees(stock.swing_low)],
    ['Avg. traded value', stock.traded_value ? '₹' + (stock.traded_value / 1e7).toFixed(2) + ' Cr' : '—'],
  ]
  return <section className="panel mk-technical">
    <h3>Technical indicators</h3>
    <dl className="mk-facts">{indicators.map(([key, value]) =>
      <div key={key}><dt>{key}</dt><dd>{value}</dd></div>
    )}</dl>
  </section>
}

function Contractions({ stock }: { stock: Stock }) {
  const max = Math.max(1, ...stock.contractions.map(c => c.depth))
  return <section className="panel mk-contractions">
    <h3>Contractions <small>{stock.contractions.length}</small></h3>
    {!stock.contractions.length && <p className="muted">No confirmed swing pairs.</p>}
    {stock.contractions.map((c, i) =>
      <div className="mk-leg" key={c.start}>
        <b>C{i + 1}</b>
        <div>
          <small>{c.start} → {c.end}</small>
          <div><i style={{ width: (100 * c.depth / max) + '%' }}/></div>
        </div>
        <span>{c.depth.toFixed(1)}%</span>
      </div>
    )}
  </section>
}

export function AnalysisPage({ data, symbol, navigate, trade, watch }: MarketsProps) {
  const query = useQuery({
    queryKey: ['stock', data.mode, symbol, data.date, data.cursor, data.last_scan, data.mode === 'live' ? data.revision : 0],
    queryFn: ({ signal }) => api<Analysis>('/stocks/' + encodeURIComponent(symbol), { signal }),
    placeholderData: keepPreviousData,
    gcTime: data.mode === 'live' ? 0 : 60_000, retry: 1,
  })
  if (query.isPending) return <p role="status" className="panel mk-blank">Loading {symbol} candles…</p>
  if (query.isError) return <div role="alert" className="panel mk-blank">
    <CircleAlert size={20}/>{query.error.message}
    <div className="mk-flex">
      <button className="btn" onClick={() => query.refetch()}><RefreshCw size={15}/>Retry</button>
      <button className="btn" onClick={() => navigate('scanner')}>Open scanner</button>
    </div>
  </div>

  const { history } = query.data
  // A reset or a quote racing the snapshot can leave a newer tape cached.
  // Never plot bars beyond the clock visible to the operator.
  const intraday = query.data.intraday.length > data.cursor
    ? query.data.intraday.slice(0, data.cursor) : query.data.intraday
  const stock = data.stocks.find(s => s.symbol === symbol) ?? query.data.stock
  const position = data.positions.find(p => p.symbol === symbol)
  const { pivot, contractions } = stock
  const { entry, stop, target } = position ?? stock
  const levels = [
    ['Pivot', rupees(pivot)], ['Entry', rupees(entry)], ['Stop-loss', rupees(stop)], ['Target', rupees(target)],
  ]
  const stats = [
    ['VCP score', <Score value={stock.score}/>], ['Relative strength', stock.rs.toFixed(1)],
    ['Relative volume', stock.rvol.toFixed(2) + '×'], ['To pivot', pivot ? signed(stock.distance) : '—'],
  ] as const
  return <>
    <div className="mk-title">
      <button className="btn icon" title="Open scanner" aria-label="Open scanner"
        onClick={() => navigate('scanner')}><ArrowLeft size={16}/></button>
      <div>
        <div className="mk-flex"><h1>{symbol}</h1><Stage status={stock.status}/></div>
        <p className="muted">{stock.name} · NSE · {stock.sector}</p>
      </div>
      <div className="mk-fill"/>
      <div className="mk-quote">
        <b>{rupees(stock.price)}</b><Change value={stock.change}/>
      </div>
      <Watch symbol={symbol} watch={watch} data={data}/>
      <button className="btn primary" onClick={() => trade(symbol, position ? 'SELL' : 'BUY')}>
        {position ? 'Paper sell' : 'Paper trade'} <ArrowUpRight size={16}/>
      </button>
    </div>
    <div className="mk-analysis">
      <PriceChart {...{ history, intraday, pivot, contractions, entry, stop, target }}/>
      <section className="panel mk-setup">
        <h3>{position ? 'Open position' : 'Projected levels'}</h3>
        {position && <p>{position.qty} shares <span className={position.unrealized < 0 ? 'negative' : 'positive'}>
          {signedMoney(position.unrealized)}
        </span></p>}
        <dl className="mk-facts">
          {levels.map(([key, value]) => <div key={key}>
            <dt><i data-level={key}/>{key}</dt><dd>{value}</dd>
          </div>)}
        </dl>
        <h3>VCP metrics</h3>
        <dl className="mk-facts">
          {stats.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
        </dl>
        <button className="mk-link" onClick={() => navigate('strategy')}>View entry rules <ArrowUpRight size={14}/></button>
      </section>
    </div>
    <div className="mk-breakout">
      <section className="panel mk-verdict">
        <h3>Scan findings</h3>
        <Reasons stock={stock}/>
      </section>
      <Contractions stock={stock}/>
      <Technicals stock={stock}/>
    </div>
  </>
}
