import { useState, useId } from 'react'
import { AreaChart, Area, CartesianGrid, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts'
import {
  ArrowRight,
  ArrowUpRight,
  BriefcaseBusiness,
  ChartNoAxesCombined,
  ChevronRight,
  CircleDollarSign,
  Plus,
  Radar,
  Wallet,
  Zap,
} from 'lucide-react'
import {
  Badge,
  Button,
  color,
  day,
  Delta,
  Empty,
  money,
  num,
  pct,
  signed,
  Spark,
  stamp,
  type Props,
} from './ui'
import type { Mark } from './ledger'

const periods: Record<string, number> = {
  '1D': 1,
  '1W': 7,
  '1M': 31,
  '3M': 93,
  '6M': 184,
  '1Y': 366,
  All: 0,
}
export function EquityChart({
  points,
  title = 'Portfolio performance',
  initial = '6M',
  compact = false,
}: {
  points: Mark[]
  title?: string
  initial?: string
  compact?: boolean
}) {
  const [period, setPeriod] = useState(initial)
  const id = useId().replace(/:/g, '')
  const end = Date.parse(points.at(-1)?.time.slice(0, 10) ?? '')
  const marks = points.filter(
    (p) => !periods[period] || end - Date.parse(p.time.slice(0, 10)) < periods[period] * 86400000,
  )
  // Keep intraday marks when an account only has one session. Aggregating
  // that session into its final point incorrectly reports zero P&L.
  const singleSession = marks[0]?.time.slice(0, 10) === marks.at(-1)?.time.slice(0, 10)
  const timeLabel = (time: string) =>
    singleSession && time.includes('T') ? time.slice(11, 16) : day(time)
  const filtered = singleSession
    ? marks
    : marks.filter((p, i) => p.time.slice(0, 10) !== marks[i + 1]?.time.slice(0, 10))
  const hi = Math.max(...filtered.map((v) => v.equity)),
    lo = Math.min(...filtered.map((v) => v.equity))
  const delta = (filtered.at(-1)?.equity || 0) - (filtered[0]?.equity || 0)
  const rise = (100 * delta) / (filtered[0]?.equity || 1)
  const spread = Math.max(hi - lo, hi * 0.001, 1)
  const ticks = Array.from({ length: 5 }, (_, i) => lo + spread * (i * 0.29 - 0.08))
  const tick = (n: number) =>
    Math.abs(n) >= 1e5 ? '₹' + (n / 1e5).toFixed(spread < 4000 ? 3 : 2) + 'L' : money(n, 0)
  return (
    <section className={'panel curve-panel ' + (compact ? 'compact' : '')}>
      <div className="panel-title">
        <h2>{title}</h2>
        <div className="segmented">
          {Object.keys(periods).map((t) => (
            <button type="button" key={t} aria-pressed={t === period} onClick={() => setPeriod(t)}>
              {t}
            </button>
          ))}
        </div>
      </div>
      {filtered.length > 0 ? (
        <>
          <div className="curve-number row">
            <strong>{money(filtered.at(-1)!.equity)}</strong>
            <Delta value={rise} />
            <span className={'curve-gain ' + color(delta)}>{signed(delta)}</span>
          </div>
          <div className="curve">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={filtered} margin={{ left: 0, right: 10, bottom: 0, top: 6 }}>
                <defs>
                  <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--line)" stopOpacity={0.34} />
                    <stop offset="100%" stopColor="var(--line)" stopOpacity={0.01} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="var(--border)" vertical={false} strokeDasharray="4 4" />
                <XAxis
                  dataKey="time"
                  tickFormatter={timeLabel}
                  axisLine={false}
                  tickLine={false}
                  tickMargin={12}
                  minTickGap={24}
                  interval="preserveStartEnd"
                  tick={{ fontSize: 11, fill: 'var(--muted)' }}
                />
                <YAxis
                  domain={[ticks[0], ticks[4]]}
                  ticks={ticks}
                  width={68}
                  tickMargin={10}
                  tickFormatter={tick}
                  axisLine={false}
                  tickLine={false}
                  tick={{ fontSize: 11, fill: 'var(--muted)' }}
                />
                <Tooltip
                  cursor={{ stroke: 'var(--muted)', strokeDasharray: '3 3' }}
                  labelFormatter={(s) => stamp(String(s))}
                  formatter={(n) => [money(Number(n)), 'Equity']}
                  contentStyle={{
                    background: 'var(--raised)',
                    borderColor: 'var(--border)',
                    borderRadius: 9,
                    fontSize: 12,
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="equity"
                  stroke="var(--line)"
                  strokeWidth={2.4}
                  activeDot={{ strokeWidth: 2, r: 5 }}
                  dot={(p) =>
                    p.index === filtered.length - 1 ? (
                      <circle
                        key={p.index}
                        cx={p.cx}
                        cy={p.cy}
                        r={4.5}
                        stroke="var(--panel)"
                        strokeWidth={1.8}
                        fill="var(--line)"
                      />
                    ) : (
                      <g key={p.index} />
                    )
                  }
                  fill={'url(#' + id + ')'}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </>
      ) : (
        <Empty>No equity history yet.</Empty>
      )}
    </section>
  )
}

export function Positions({
  data,
  navigate,
  trade,
  short = false,
  holdings = false,
}: Props & { short?: boolean; holdings?: boolean }) {
  const positions = data.positions.filter((p) => !holdings || p.opened_at.slice(0, 10) < data.date)
  return (
    <section className="panel table-panel">
      <div className="panel-title">
        <h2>
          {holdings ? 'Delivery holdings' : 'Open positions'}{' '}
          <span className="count">{positions.length}</span>
        </h2>
        {short ? (
          <button className="link" onClick={() => navigate('positions')}>
            View all <ArrowRight />
          </button>
        ) : (
          <Button
            variant="outline"
            size="sm"
            disabled={!data.stocks.length}
            onClick={() => trade(data.stocks[0].symbol)}
          >
            <Plus />
            Paper order
          </Button>
        )}
      </div>
      {positions.length ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Stock</th>
                <th>Qty</th>
                <th>Avg. price</th>
                <th>LTP</th>
                {!short && <th>Value</th>}
                <th>P&amp;L</th>
                <th>Return</th>
                <th>Stop-loss</th>
                <th>Target</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {positions.slice(0, short ? 5 : undefined).map((p) => (
                <tr key={p.id}>
                  <td>
                    <button className="symbol-link" onClick={() => navigate('analysis', p.symbol)}>
                      <Badge symbol={p.symbol} />
                      {p.symbol}
                    </button>
                  </td>
                  <td>{p.qty}</td>
                  <td>{money(p.entry)}</td>
                  <td>{money(p.price)}</td>
                  {!short && <td>{money(p.qty * p.price)}</td>}
                  <td className={color(p.unrealized)}>{signed(p.unrealized)}</td>
                  <td className={color(p.unrealized)}>
                    {pct((100 * p.unrealized) / (p.entry * p.qty))}
                  </td>
                  <td>{money(p.stop)}</td>
                  <td>{money(p.target)}</td>
                  <td>
                    {short ? (
                      <button
                        className="btn icon ghost"
                        aria-label={'Inspect ' + p.symbol}
                        onClick={() => navigate('analysis', p.symbol)}
                      >
                        <ChevronRight />
                      </button>
                    ) : (
                      <Button size="sm" variant="outline" onClick={() => trade(p.symbol, 'SELL')}>
                        Exit
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>
          {holdings
            ? 'Overnight positions will appear here.'
            : 'No open positions. Place a paper order or wait for a breakout.'}
        </Empty>
      )}
    </section>
  )
}

export function Stats({ data, navigate }: Props) {
  const s = data.summary
  const points = data.metrics.equity_curve.map((p) => p.equity)
  const today = data.metrics.equity_curve
    .filter((p) => p.time.startsWith(data.date))
    .map((p) => p.equity)
  const gain = s.equity - s.capital
  const cards = [
    {
      title: 'Total equity',
      icon: Wallet,
      amount: money(s.equity),
      tone: 'var(--line)',
      to: 'analytics',
      detail: (
        <>
          <span className={color(gain)}>{pct((gain / s.capital) * 100)}</span> all time
        </>
      ),
      points: points.slice(-52),
    },
    {
      title: 'Day’s P&L',
      icon: ChartNoAxesCombined,
      amount: signed(s.day_pnl),
      tone: s.day_pnl >= 0 ? 'var(--green)' : 'var(--red)',
      to: 'paper',
      detail: (
        <>
          <span className={color(s.day_pnl)}>
            {pct((100 * s.day_pnl) / (s.equity - s.day_pnl || 1))}
          </span>{' '}
          today
        </>
      ),
      points: today,
      sign: color(s.day_pnl),
    },
    {
      title: 'Available cash',
      icon: CircleDollarSign,
      amount: money(s.cash),
      to: 'holdings',
      tone: 'var(--blue)',
      detail: <>{num((s.cash / (s.equity || 1)) * 100, 1)}% of equity</>,
      bar: (s.cash / (s.equity || 1)) * 100,
    },
    {
      title: 'Open positions',
      icon: BriefcaseBusiness,
      amount: (
        <>
          {data.positions.length} <small>/ {data.config.risk.max_positions}</small>
        </>
      ),
      to: 'positions',
      tone: 'var(--amber)',
      detail: <>{num(s.exposure_pct, 1)}% exposure</>,
      bar: (100 * data.positions.length) / Number(data.config.risk.max_positions),
    },
  ]
  return (
    <div className="stats">
      {cards.map(({ title, icon: Icon, amount, to, detail, tone, points, bar, sign }) => (
        <button className="panel stat" key={title} onClick={() => navigate(to)}>
          <span className="stat-title">
            <span style={{ color: tone }}>
              <Icon />
            </span>
            {title}
          </span>
          <strong className={sign}>{amount}</strong>
          <span className="stat-detail">{detail}</span>
          {points ? (
            <Spark points={points} stroke={tone} />
          ) : (
            <span className="microbar">
              <i style={{ background: tone, width: Math.min(bar!, 100) + '%' }} />
            </span>
          )}
        </button>
      ))}
    </div>
  )
}
export default function Overview(props: Props) {
  const { data, navigate } = props
  const list = data.watchlist.map((s) => data.stocks.find((x) => x.symbol === s)!).filter(Boolean)
  return (
    <>
      <Stats {...props} />
      <div className="overview-grid">
        <EquityChart points={data.metrics.equity_curve} />
        <section className="panel favorites">
          <div className="panel-title">
            <h2>
              VCP watchlist <span className="count">{list.length}</span>
            </h2>
            <button className="link" onClick={() => navigate('watchlist')}>
              View all <ArrowRight />
            </button>
          </div>
          {list.length ? (
            <div className="favorite-list">
              {list.slice(0, 5).map((s) => (
                <button key={s.symbol} onClick={() => navigate('analysis', s.symbol)}>
                  <Badge symbol={s.symbol} />
                  <span className="ticker">
                    {s.symbol}
                    <small>{s.name}</small>
                  </span>
                  <Spark points={s.spark} stroke={s.change >= 0 ? 'var(--green)' : 'var(--red)'} />
                  <span className="quote">
                    {money(s.price)}
                    <small className={color(s.change)}>{pct(s.change)}</small>
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <Empty>Star stocks from the scanner to track them here.</Empty>
          )}
        </section>
      </div>
      <Positions {...props} short />
      <div className="overview-grid equal">
        <section className="panel">
          <div className="panel-title">
            <h2>
              <Radar /> Top setups
            </h2>
            <button className="link" onClick={() => navigate('scanner')}>
              Scan stocks <ArrowUpRight />
            </button>
          </div>
          {!data.stocks.length && <Empty>Waiting for market data.</Empty>}
          {[...data.stocks]
            .sort((a, b) => b.score - a.score)
            .slice(0, 4)
            .map((s) => (
              <button key={s.symbol} className="list-row" onClick={() => navigate('analysis', s.symbol)}>
                <b>{s.symbol}</b>
                <span className="muted">{s.status}</span>
                <strong>{num(s.score, 0)} / 100</strong>
              </button>
            ))}
        </section>
        <section className="panel">
          <div className="panel-title">
            <h2>
              <Zap /> Breakout signals
            </h2>
            <button className="link" onClick={() => navigate('signals')}>
              View all <ArrowRight />
            </button>
          </div>
          {data.signals.length ? (
            data.signals.slice(0, 4).map((s) => (
              <button key={s.id} className="list-row" onClick={() => navigate('analysis', s.symbol)}>
                <b>{s.symbol}</b>
                <span className="muted">{stamp(s.time)}</span>
                <strong>{s.status}</strong>
              </button>
            ))
          ) : (
            <Empty>
              {data.mode === 'live' ? 'No breakouts yet.' : 'Play the session to detect breakouts.'}
            </Empty>
          )}
        </section>
      </div>
    </>
  )
}
