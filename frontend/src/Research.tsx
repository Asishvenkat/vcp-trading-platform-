import { useState, type FormEvent } from 'react'
import { useMutation } from '@tanstack/react-query'
import { FlaskConical } from 'lucide-react'
import { post } from './api'
import { Button, color, money, num, pct, type Props } from './ui'
import { EquityChart } from './Overview'
import { Journal } from './Trading'
import type { Research as Result, Metrics } from './ledger'
import { entryModes } from './markets/stocks'

function Outcomes({ m }: { m: Metrics }) {
  const ratio = (x: number | null) => (x === null ? '—' : num(x))
  const values = {
    Return: pct(m.total_return_pct),
    CAGR: m.cagr_pct === null ? '—' : pct(m.cagr_pct),
    'Win rate': num(m.win_rate_pct) + '%',
    'Max drawdown': num(m.max_drawdown_pct) + '%',
    'Profit factor': ratio(m.profit_factor),
    'Sharpe ratio': ratio(m.sharpe),
    'Average profit': money(m.avg_profit),
    'Average loss': money(m.avg_loss),
    Expectancy: money(m.expectancy),
    'Reward / risk': ratio(m.risk_reward),
    'Loss streak': m.consecutive_losses,
    'Closed positions': m.trades,
  }
  return (
    <div className="facts">
      {Object.entries(values).map(([k, v]) => (
        <div key={k}>
          {k}
          <b>{v}</b>
        </div>
      ))}
    </div>
  )
}
function Report({ m }: { m: Metrics }) {
  return (
    <>
      <section className="panel pad">
        <Outcomes m={m} />
      </section>
      <EquityChart title="Equity curve" points={m.equity_curve} initial="All" />
      <section className="panel pad stack">
        <h2>Monthly returns</h2>
        <div className="facts">
          {m.monthly_returns.map((x) => (
            <div key={x.month}>
              {x.month}
              <b className={color(x.return_pct)}>{pct(x.return_pct)}</b>
            </div>
          ))}
        </div>
      </section>
    </>
  )
}
export default function Research({ page, data }: Props & { page: string }) {
  const compare = page === 'comparison'
  const [universe, set] = useState('all')
  const [chosen, choose] = useState(['RELIANCE', 'HDFCBANK', 'INFY'])
  const [index, pick] = useState(0)
  const run = useMutation({
    mutationFn: async (values: Record<string, string>) => {
      const { start, end, split, mode, stop_mode, capital, stop_pct, slippage_bps } = values
      const symbols =
        universe === 'all'
          ? data.stocks.map((s) => s.symbol)
          : universe === 'watch'
            ? data.watchlist
            : chosen
      if (!symbols.length) throw Error('Select at least one stock.')
      const results = []
      for (const name of compare ? Object.keys(entryModes) : [mode]) {
        const config = {
          ...data.config,
          entry: { ...data.config.entry, mode: name },
          risk: {
            ...data.config.risk,
            stop_mode,
            capital: +capital,
            stop_pct: +stop_pct,
            slippage_bps: +slippage_bps,
          },
        }
        const stats = await post<Result>('/backtest', {
          start,
          end,
          symbols,
          config,
          split: split || null,
        })
        results.push({ title: entryModes[name], stats })
      }
      return results
    },
  })
  const active = run.data?.[index]
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    pick(0)
    run.mutate(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>)
  }
  const risk = data.config.risk
  return (
    <>
      <div className="tabs">
        {['analytics', 'backtest', 'comparison'].map((p, i) => (
          <a href={'#' + p} key={p} aria-current={page === p ? 'page' : undefined}>
            {['Performance', 'Backtest', 'Compare strategies'][i]}
          </a>
        ))}
      </div>
      {page === 'analytics' ? (
        <>
          <p className="muted">
            Paper ledger including example trades, mark-to-market gains and estimated costs.
          </p>
          <Report m={data.metrics} />
        </>
      ) : (
        <>
          <form className="panel pad stack" onSubmit={submit}>
            <h2>
              <FlaskConical />
              {compare ? 'Compare all three entry rules' : 'Historical simulation'}
            </h2>
            <div className="fields">
              {['start', 'end', 'split'].map((name, i) => (
                <label key={name}>
                  {['From', 'Through', 'Holdout from (optional)'][i]}
                  <input
                    type="date"
                    required={i !== 2}
                    name={name}
                    min={data.range.start}
                    max={data.range.end}
                    defaultValue={['2025-01-01', data.range.end, ''][i]}
                  />
                </label>
              ))}
              <label>
                Universe
                <select value={universe} onChange={(e) => set(e.target.value)}>
                  <option value="all">All demo stocks</option>
                  <option value="watch">Watchlist</option>
                  <option value="custom">Choose stocks</option>
                </select>
              </label>
              {!compare && (
                <label>
                  Entry strategy
                  <select name="mode" defaultValue={String(data.config.entry.mode)}>
                    {Object.entries(entryModes).map(([k, v]) => (
                      <option value={k} key={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label>
                Stop method
                <select name="stop_mode" defaultValue={String(risk.stop_mode)}>
                  <option value="fixed">Fixed percentage</option>
                  <option value="atr">ATR</option>
                  <option value="swing">Swing low</option>
                </select>
              </label>
              {['capital', 'stop_pct', 'slippage_bps'].map((k, i) => (
                <label key={k}>
                  {['Virtual capital (₹)', 'Fixed stop (%)', 'Slippage (bps)'][i]}
                  <input
                    required
                    type="number"
                    name={k}
                    min={0}
                    step="any"
                    defaultValue={Number(risk[k])}
                  />
                </label>
              ))}
            </div>
            {universe === 'custom' && (
              <div className="row wrap">
                {data.stocks.map((s) => (
                  <label className="form-check" key={s.symbol}>
                    <input
                      type="checkbox"
                      checked={chosen.includes(s.symbol)}
                      onChange={(e) =>
                        choose(
                          e.target.checked
                            ? [...chosen, s.symbol]
                            : chosen.filter((v) => v !== s.symbol),
                        )
                      }
                    />
                    {s.symbol}
                  </label>
                ))}
              </div>
            )}
            <p className="muted text-xs">
              Uses saved scanner, sizing and cost settings on synthetic prices. The fixed universe may
              introduce survivorship bias. Results do not predict future returns.
            </p>
            <div>
              <Button disabled={run.isPending}>
                {run.isPending ? 'Simulating sessions…' : compare ? 'Run comparison' : 'Run backtest'}
              </Button>
            </div>
          </form>
          {run.error && <p className="warning">{run.error.message}</p>}
          {run.data && run.data.length > 1 && (
            <section className="panel scroll">
              <table>
                <thead>
                  <tr>
                    <th>Entry rule</th>
                    <th>Return</th>
                    <th>Win rate</th>
                    <th>Drawdown</th>
                    <th>Trades</th>
                    <th>Sharpe</th>
                  </tr>
                </thead>
                <tbody>
                  {run.data.map(({ title, stats }, i) => (
                    <tr key={title}>
                      <td>
                        <button className="link" onClick={() => pick(i)}>
                          {title}
                        </button>
                      </td>
                      <td>{pct(stats.total_return_pct)}</td>
                      <td>{stats.win_rate_pct}%</td>
                      <td>{num(stats.max_drawdown_pct)}%</td>
                      <td>{stats.trades}</td>
                      <td>{stats.sharpe ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {active && (
            <>
              <h2>
                {active.title} · {active.stats.start} to {active.stats.end}
              </h2>
              <p className="muted text-xs">{active.stats.disclosure}</p>
              <Report m={active.stats} />
              {active.stats.in_sample && (
                <section className="panel pad stack">
                  <h2>In sample</h2>
                  <Outcomes m={active.stats.in_sample} />
                </section>
              )}
              {active.stats.out_of_sample && (
                <section className="panel pad stack">
                  <h2>Out of sample</h2>
                  <Outcomes m={active.stats.out_of_sample} />
                </section>
              )}
              <section className="panel table-panel">
                <div className="panel-title">
                  <h2>Exit journal</h2>
                </div>
                <Journal trades={active.stats.journal} />
              </section>
            </>
          )}
        </>
      )}
    </>
  )
}
