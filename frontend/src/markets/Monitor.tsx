import { useState } from 'react'
import { ArrowRight, ArrowUpRight, Radio, Settings2 } from 'lucide-react'
import { Badge, Spark, day } from '../ui'
import type { Signal, Stock } from '../types'
import { Change, Pager, rupees, SearchStock, signed, Stage, StockName, Watch } from './Shared'
import { defaults, entryModes, matchStock, signalClock, sortStocks, type MarketsProps } from './stocks'

const size = 12

function Execution({ data, navigate }: MarketsProps) {
  const { mode, start_time, end_time } = data.config.entry
  return <section className="panel mk-execution">
    <div className="mk-flex">
      <Radio size={18} className={data.playing || data.mode === 'live' ? 'positive' : 'muted'}/>
      <b>{data.time} IST</b>
      <span className="muted">{data.mode === 'live' ? 'FYERS' : data.cursor === data.length ? 'Replay complete' : data.playing ? 'Replaying' : 'Paused'}</span>
    </div>
    <div>{entryModes[String(mode)]} <span className="muted">· {start_time}–{end_time}</span></div>
    <button className="mk-link" onClick={() => navigate('paper')}>
      {data.halted ? 'Trading halted' : data.auto ? 'Auto paper trading on' : 'Manual paper trading'} <ArrowUpRight size={14}/>
    </button>
    <button className="btn" onClick={() => navigate('strategy')}><Settings2 size={15}/>Entry rules</button>
  </section>
}

function SignalBadge({ status }: { status: string }) {
  return <span className="mk-signal-status" data-status={status}>{status}</span>
}

function Quote({ stock: s, signal, data, navigate, trade, watch }: MarketsProps & { stock: Stock; signal?: Signal }) {
  const { min_rvol, buffer_pct, mode, max_distance_pct } = data.config.entry
  const held = data.positions.some(p => p.symbol === s.symbol)
  const trigger = s.pivot * (1 + Number(buffer_pct) / 100)
  const over = trigger && s.price / trigger - 1
  const cap = s.pivot * (1 + Number(max_distance_pct) / 100)
  const progress = Math.min(100, (s.rvol / (Number(min_rvol) || 1)) * 100)
  return <section className="panel mk-monitor-card">
    <div className="mk-flex">
      <Badge symbol={s.symbol}/>
      <StockName stock={s} navigate={navigate}/>
      <span className="mk-fill"/>
      <Watch data={data} watch={watch} symbol={s.symbol}/>
    </div>
    <div className="mk-tick">
      <div><strong>{rupees(s.price)}</strong><Change value={s.change}/></div>
      <Spark points={s.spark} stroke={s.change >= 0 ? 'var(--green)' : 'var(--red)'}/>
    </div>
    <div className="mk-flex">
      <Stage status={s.status}/>{signal && <SignalBadge status={signal.status}/>}
    </div>
    <dl className="mk-facts">
      <div><dt>Trigger</dt><dd>{rupees(trigger)}</dd></div>
      <div>
        <dt>Price vs. trigger</dt>
        <dd className={!trigger ? '' : s.price > cap ? 'negative' : over >= 0 ? 'positive' : ''}>
          {trigger ? signed(100 * over) : '—'}
        </dd>
      </div>
      <div><dt>Relative volume</dt><dd>{s.rvol.toFixed(2)}×{mode !== 'advance' && <span className="muted"> / {min_rvol}×</span>}</dd></div>
    </dl>
    {mode !== 'advance' && <span className="mk-progress">
      <i style={{ width: progress + '%', background: progress === 100 ? 'var(--green)' : 'var(--accent)' }}/>
    </span>}
    <p>{signal?.reason || s.reasons[0] || s.status}</p>
    <div className="mk-flex">
      <button className="mk-link" onClick={() => navigate('analysis', s.symbol)}>Analysis <ArrowRight size={14}/></button>
      <span className="mk-fill"/>
      <button className="btn small" onClick={() => trade(s.symbol, held ? 'SELL' : 'BUY')}>
        {held ? 'Paper sell' : 'Paper trade'}
      </button>
    </div>
  </section>
}

export function Monitor(props: MarketsProps) {
  const { data, navigate } = props
  const [view, setView] = useState('Setups')
  const [search, setSearch] = useState('')
  const [index, setIndex] = useState(0)
  const watched = new Set(data.watchlist)
  const signals = new Map(data.signals.filter(s => s.time.startsWith(data.date)).map(s => [s.symbol, s]))
  const relevant = data.stocks.filter(s => {
    if (view === 'Watchlist') return watched.has(s.symbol)
    return view === 'All stocks' || ['Valid VCP', 'Near breakout', 'Breakout detected'].includes(s.status) || signals.has(s.symbol)
  })
  const stocks = sortStocks(relevant.filter(s => matchStock(s, { ...defaults, search })), 'status', true)
  const current = Math.max(0, Math.min(index, Math.ceil(stocks.length / size) - 1))
  const visible = stocks.slice(current * size, (current + 1) * size)
  return <>
    <Execution {...props}/>
    <div className="mk-flex">
      <div className="mk-tabs" role="group" aria-label="Monitor list">
        {['Setups', 'Watchlist', 'All stocks'].map(name =>
          <button key={name} aria-pressed={view === name} onClick={() => { setView(name); setIndex(0) }}>{name}</button>
        )}
      </div>
      <SearchStock term={search} change={s => { setSearch(s); setIndex(0) }}/>
      <span className="mk-fill"/>
      <button className="mk-link" onClick={() => navigate('signals')}>{signals.size} signals today <ArrowRight size={15}/></button>
    </div>
    {!visible.length && <div className="panel mk-blank">
      No matching stocks in this list.
      <button className="btn" onClick={() => { setSearch(''); setView('All stocks'); setIndex(0) }}>Show all stocks</button>
    </div>}
    <div className="mk-monitor">{visible.map(s =>
      <Quote key={s.symbol} stock={s} signal={signals.get(s.symbol)} {...props}/>
    )}</div>
    <Pager total={stocks.length} index={current} size={size} onChange={setIndex}/>
  </>
}

function SignalRow({ signal: s, navigate, trade }: Pick<MarketsProps, 'navigate'|'trade'> & { signal: Signal }) {
  return <div className="mk-signal">
    <button className="mk-flex" onClick={() => navigate('analysis', s.symbol)} aria-label={'Analyze ' + s.symbol}>
      <Badge symbol={s.symbol}/>
      <span><b>{s.symbol}</b><small>{day(s.time)} · {signalClock(s.time)} IST</small></span>
    </button>
    <dl className="mk-breakdown">
      <div><dt>Entry</dt><dd>{rupees(s.entry)}</dd></div>
      <div><dt>Pivot</dt><dd>{rupees(s.pivot)}</dd></div>
      <div><dt>RVOL</dt><dd>{s.rvol.toFixed(2)}×</dd></div>
      <div><dt>Strategy</dt><dd>{entryModes[s.mode]}</dd></div>
    </dl>
    <div>
      <SignalBadge status={s.status}/>
      <p>{s.reason}{s.status === 'Active' && ' · Expires ' + signalClock(s.expires) + ' IST'}</p>
    </div>
    <div>{s.status === 'Active'
      ? <button className="btn primary small" onClick={() => trade(s.symbol)}>Paper trade</button>
      : <button className="mk-link" onClick={() => navigate('analysis', s.symbol)}>Chart <ArrowUpRight size={14}/></button>}
    </div>
  </div>
}

export function Signals(props: MarketsProps) {
  const { data, navigate } = props
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [index, setIndex] = useState(0)
  const filtered = data.signals.filter(s => s.symbol.includes(search.toUpperCase().trim()) && (!status || s.status === status))
  const current = Math.max(0, Math.min(index, Math.ceil(filtered.length / size) - 1))
  const visible = filtered.slice(current * size, size * (current + 1))
  return <>
    <Execution {...props}/>
    <section className="panel">
      <div className="mk-toolbar">
        <SearchStock term={search} change={s => { setSearch(s); setIndex(0) }}/>
        <select aria-label="Signal status" value={status} onChange={e => { setStatus(e.target.value); setIndex(0) }}>
          <option value="">All statuses</option>
          {['Active', 'Filled', 'Expired', 'Failed', 'Rejected'].map(name => <option key={name}>{name}</option>)}
        </select>
        <div className="mk-fill"/>
        <button className="mk-link" onClick={() => navigate('orders')}>Order history <ArrowRight size={14}/></button>
      </div>
      {visible.map(s => <SignalRow {...props} signal={s} key={s.id}/>)}
      {!visible.length && <div className="mk-blank">
        {data.signals.length
          ? <>No signals match these filters.<button className="btn" onClick={() => { setSearch(''); setStatus('') }}>Clear filters</button></>
          : <>No breakouts yet. {data.mode !== 'live' && 'Advance the replay to evaluate setups.'}
            <button className="btn" onClick={() => navigate('monitor')}>Open monitor</button></>}
      </div>}
      <div className="mk-foot">
        <span>{data.signals.filter(s => s.status === 'Failed').length} failed breakouts</span>
        <Pager total={filtered.length} index={current} size={size} onChange={setIndex}/>
      </div>
    </section>
  </>
}
