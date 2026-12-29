import StudyResults from './StudyResults'
import Operations from './Operations'
import { useState, useEffect } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { api, post } from './api'
import { Button, Empty } from './ui'
import './intelligence.css'
type Rule = { metric: string; frame: string; op: string; value: string | number }
type Group = { join: string; rules: Rule[] }
type Definition = {
  name: string
  active: boolean
  sector: string
  industry: string
  entry: Group[]
  exit: Group[]
  stop_pct: number
  target_pct: number
}
const rule = { metric: 'close', frame: 'bar', op: '>', value: 'open' }
const template: Definition = {
  name: 'Trend',
  active: true,
  sector: '',
  industry: '',
  entry: [{ join: 'AND', rules: [rule] }],
  exit: [{ join: 'AND', rules: [{ ...rule, op: '<' }] }],
  stop_pct: 2,
  target_pct: 6,
}
const metrics =
  'open close volume sma ma50 upper lower macd atr rsi adx turnover change vcp rs pivot cap_cr'.split(
    ' ',
  )
const split = (s: string) =>
  s
    .split(/[,\n]/)
    .map((x) => x.trim())
    .filter(Boolean)
type Bar = {
  time: string
  open: number
  close: number
  high: number
  low: number
  symbol: string
  sma: number
}
type Result = {
  finished?: boolean
  bars?: Bar[]
  runs?: {
    signals: { symbol: string; time: string; signal: string }[]
    orders: { symbol: string; time: string; filled: number }[]
  }[]
  as_of?: string
}
function Chart({ result: r }: { result: Result }) {
  const bars = r.bars?.filter((b) => b.symbol === r.bars?.[0].symbol).slice(-75) || []
  if (!bars.length) return null
  const max = Math.max(...bars.map((b) => b.high)),
    min = Math.min(...bars.map((b) => b.low))
  const y = (p: number) => 20 + (160 * (max - p)) / (max - min || 1)
  return (
    <div>
      <h3>
        {bars[0].symbol} · {r.as_of} · simulated
      </h3>
      <svg
        viewBox={'0 0 ' + Math.max(100, bars.length * 10) + ' 210'}
        width="100%"
        height="250"
        aria-label="Historical candlesticks with SMA20, entry or exit signals and simulated fills"
      >
        {bars.map((b, i) => {
          const x = i * 10 + 5,
            c = b.close >= b.open ? 'var(--green)' : 'var(--red)'
          const match = (a: { time: string; symbol: string }) =>
            a.time === b.time && a.symbol === b.symbol
          return (
            <g key={b.time}>
              <title>
                {b.time} · {b.close}
              </title>
              <path d={'M' + x + ' ' + y(b.high) + 'V' + y(b.low)} stroke={c} />
              <rect
                fill={c}
                x={x - 3}
                width="6"
                y={Math.min(y(b.open), y(b.close))}
                height={Math.max(1, Math.abs(y(b.open) - y(b.close)))}
              />
              {b.sma && <circle cx={x} cy={y(b.sma)} r="2" fill="var(--amber)" />}
              <text x={x - 3} y="195" fill="currentColor" fontSize="8">
                {r.runs?.[0].signals.find(match)?.signal[0]}
                {r.runs?.[0].orders.some((o) => match(o) && o.filled) ? '•' : ''}
              </text>
            </g>
          )
        })}
      </svg>
      <small>First stock and strategy · Gold SMA20 · B buy · S sell · • paper fill</small>
    </div>
  )
}
export default function Lab() {
  const lib = useQuery({
    queryKey: ['library'],
    queryFn: () =>
      api<{
        strategies: Record<string, Definition>
        versions: Record<string, Definition[]>
        lists: Record<string, string[]>
        thresholds: Record<string, Record<string, number>>
      }>('/lab/library'),
  })
  const history = useQuery({
    queryKey: ['studies'],
    queryFn: () => api<{ id: number; kind: string; stamp: string }[]>('/lab/history'),
  })
  const [d, set] = useState(template),
    [symbols, stocks] = useState(''),
    [start, from] = useState(''),
    [end, to] = useState(''),
    [interval, frame] = useState('1d'),
    [strategies, select] = useState('Momentum'),
    [capital, funds] = useState(1000000),
    [benchmark, bench] = useState(''),
    [slippage, cost] = useState(''),
    [holdout, cut] = useState(''),
    [cursor, step] = useState(1),
    [playing, play] = useState(false),
    [speed, delay] = useState(1000)
  const [output, show] = useState<Result>({})
  const mutation = useMutation({
    mutationFn: ([path, body]: [string, unknown]) =>
      body === undefined ? api<Result>('/lab/' + path) : post<Result>('/lab/' + path, body),
    onSuccess: (r) => {
      show(r || {})
      lib.refetch()
      history.refetch()
    },
    onError: () => play(false),
  })
  const run = (path: string, body?: unknown) => mutation.mutate([path, body])
  const range = { symbols: split(symbols), start, end, interval }
  const params = {
    ...range,
    capital,
    strategies: split(strategies),
    benchmark,
    slippage: split(slippage).map(Number),
    split: holdout,
  }
  const replay = (i: number) => {
    step(i)
    run('study', { ...params, split: '', cursor: i })
  }
  useEffect(() => {
    if (!playing || mutation.isPending) return
    const t = setTimeout(() => {
      if (output.finished || cursor >= 5000) play(false)
      else replay(cursor + 1)
    }, speed)
    return () => clearTimeout(t)
  })
  function groups(side: 'entry' | 'exit') {
    const update = (g: Group, index: number) =>
      set({ ...d, [side]: d[side].map((old, i) => (i === index ? g : old)) })
    return (
      <div>
        <h3>{side} · any matching group</h3>
        {d[side].map((g, i) => (
          <div className="panel" key={i}>
            <select
              aria-label="Group logic"
              value={g.join}
              onChange={(e) => update({ ...g, join: e.target.value }, i)}
            >
              <option>AND</option>
              <option>OR</option>
            </select>
            {g.rules.map((r, j) => (
              <div className="signalbar" key={j}>
                {(['frame', 'metric', 'op', 'value'] as const).map((k) => {
                  const change = (v: string) =>
                    update(
                      {
                        ...g,
                        rules: g.rules.map((a, n) =>
                          n === j
                            ? { ...r, [k]: k === 'value' && v !== '' && Number.isFinite(+v) ? +v : v }
                            : a,
                        ),
                      },
                      i,
                    )
                  return k === 'value' ? (
                    <input
                      aria-label="Value or indicator"
                      key={k}
                      list="metrics"
                      value={r.value}
                      onChange={(e) => change(e.target.value)}
                    />
                  ) : (
                    <select key={k} aria-label={k} value={r[k]} onChange={(e) => change(e.target.value)}>
                      {(k === 'metric'
                        ? metrics
                        : k === 'frame'
                          ? ['bar', 'higher']
                          : ['>', '<', '=']
                      ).map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  )
                })}
                <Button
                  variant="outline"
                  onClick={() =>
                    g.rules.length > 1
                      ? update({ ...g, rules: g.rules.filter((_, n) => j !== n) }, i)
                      : set({ ...d, [side]: d[side].filter((_, n) => i !== n) })
                  }
                >
                  Remove
                </Button>
              </div>
            ))}
            <Button onClick={() => update({ ...g, rules: [...g.rules, rule] }, i)}>Add condition</Button>
          </div>
        ))}
        <Button
          variant="outline"
          onClick={() => set({ ...d, [side]: [...d[side], { join: 'AND', rules: [rule] }] })}
        >
          Add group
        </Button>
      </div>
    )
  }
  return (
    <section className="intel">
      <p>
        Historical catalog · Paper simulations only · IST. Import instruments and candles in Market
        overview → Data catalog.
      </p>
      {lib.error?.message}
      {mutation.isPending ? (
        'Processing…'
      ) : mutation.error ? (
        <p role="alert">{mutation.error.message}</p>
      ) : null}
      <details className="panel">
        <summary>Strategy builder</summary>
        <datalist id="metrics">
          {metrics.map((m) => (
            <option key={m}>{m}</option>
          ))}
        </datalist>
        <div className="signalbar">
          <Button onClick={() => set(template)}>Trend template</Button>
          <Button
            onClick={() =>
              set({
                ...template,
                name: 'VCP',
                entry: [{ join: 'AND', rules: [{ ...rule, metric: 'vcp', value: 1 }] }],
              })
            }
          >
            VCP template
          </Button>
          {Object.values(lib.data?.strategies || {}).map((x) => (
            <Button
              key={x.name}
              onClick={() => {
                set(x)
                select(x.name)
              }}
            >
              {x.name}
            </Button>
          ))}
        </div>
        <div className="signalbar">
          {(['name', 'industry', 'sector', 'stop_pct', 'target_pct'] as const).map((k) => (
            <label key={k}>
              {k}
              <input
                value={d[k]}
                onChange={(e) =>
                  set({ ...d, [k]: k.endsWith('pct') ? +e.target.value : e.target.value })
                }
              />
            </label>
          ))}
          <label>
            Active
            <input
              type="checkbox"
              checked={d.active}
              onChange={(e) => set({ ...d, active: e.target.checked })}
            />
          </label>
        </div>
        <p>Higher uses the previous completed day for 5m or week for daily bars. Exit takes priority.</p>
        {groups('entry')}
        {groups('exit')}
        <div className="signalbar">
          <Button
            onClick={() => {
              run('strategy', d)
              select(d.name)
            }}
          >
            Save strategy
          </Button>
          <Button onClick={() => set({ ...d, name: d.name + ' copy' })}>Duplicate</Button>
          <Button variant="outline" onClick={() => run('strategy?remove=true', d)}>
            Delete strategy
          </Button>
        </div>
        {lib.data?.versions[d.name]?.map((v, i) => (
          <Button
            variant="outline"
            key={i}
            onClick={() =>
              set({
                ...template,
                ...Object.fromEntries(Object.entries(v).filter(([k]) => k !== 'removed')),
              })
            }
          >
            v{i + 1}
          </Button>
        ))}
      </details>
      <div className="panel">
        <h3>Historical research</h3>
        <details>
          <summary>Instrument master and dated fundamentals</summary>
          <Button onClick={() => run('master', {})}>Sync FYERS equity names</Button>
          <form
            className="signalbar"
            onSubmit={(e) => {
              e.preventDefault()
              const fields = Object.fromEntries(new FormData(e.currentTarget))
              run('profile', { ...fields, cap_cr: Number(fields.cap_cr) })
            }}
          >
            <label>
              Symbol
              <input required name="symbol" />
            </label>
            <label>
              Industry
              <input required name="industry" />
            </label>
            <label>
              Market cap ₹ crore
              <input type="number" step="any" required name="cap_cr" />
            </label>
            <label>
              Available on
              <input required type="date" name="as_of" />
            </label>
            <Button>Save profile</Button>
          </form>
        </details>
        <div className="signalbar">
          <label>
            NSE symbols
            <input value={symbols} onChange={(e) => stocks(e.target.value.toUpperCase())} />
          </label>
          <label>
            From
            <input type="date" value={start} onChange={(e) => from(e.target.value)} />
          </label>
          <label>
            Through
            <input type="date" value={end} onChange={(e) => to(e.target.value)} />
          </label>
          <select aria-label="Interval" value={interval} onChange={(e) => frame(e.target.value)}>
            <option>1d</option>
            <option>5m</option>
          </select>
          <Button onClick={() => run('sync', range)}>Sync FYERS</Button>
        </div>
        <div className="signalbar">
          <label>
            Strategies, comma separated
            <input value={strategies} onChange={(e) => select(e.target.value)} />
          </label>
          <label>
            Capital
            <input type="number" value={capital} onChange={(e) => funds(+e.target.value)} />
          </label>
          <label>
            Benchmark symbol
            <input value={benchmark} onChange={(e) => bench(e.target.value)} />
          </label>
          <label>
            Slippage sweep (bps)
            <input value={slippage} onChange={(e) => cost(e.target.value)} />
          </label>
          <label>
            Holdout
            <input type="date" value={holdout} onChange={(e) => cut(e.target.value)} />
          </label>
          <Button onClick={() => run('screen', params)}>Screen</Button>
          <Button onClick={() => run('study', params)}>Backtest</Button>
          <Button onClick={() => run('study', { ...params, split: '', folds: 4 })}>Four windows</Button>
        </div>
        <div className="signalbar">
          <Button
            onClick={() => {
              play(false)
              show({})
              replay(1)
            }}
          >
            Restart replay
          </Button>
          <Button onClick={() => play(!playing)}>{playing ? 'Pause' : 'Play'}</Button>
          <Button onClick={() => replay(cursor + 1)}>Next bar</Button>
          <label>
            Speed
            <select value={speed} onChange={(e) => delay(+e.target.value)}>
              <option value="1000">1×</option>
              <option value="500">2×</option>
            </select>
          </label>
        </div>
      </div>
      <Operations
        symbols={split(symbols)}
        choose={stocks}
        run={run}
        strategy={strategies}
        lists={lib.data?.lists || {}}
        thresholds={lib.data?.thresholds || {}}
      />
      <Chart result={output} />
      <StudyResults result={output} key={mutation.submittedAt} />
      <details className="panel" open>
        <summary>Results · simulated</summary>
        <pre className="signal-json" style={{ maxHeight: 420, overflow: 'auto' }}>
          {JSON.stringify(output, null, 2)}
        </pre>
      </details>
      <details className="panel">
        <summary>Recent studies</summary>
        {history.data?.length ? (
          history.data.map((x) => (
            <div key={x.id}>
              <button className="link" onClick={() => run('history/' + x.id)}>
                #{x.id} {x.kind} · {x.stamp}
              </button>
            </div>
          ))
        ) : (
          <Empty>No studies yet</Empty>
        )}
      </details>
    </section>
  )
}
