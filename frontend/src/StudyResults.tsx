import { useState } from 'react'
import { Button } from './ui'
type Mark = { equity: number; drawdown_pct: number }
type Stats = {
  equity_curve: Mark[]
  total_return_pct: number
  max_drawdown_pct: number
  win_rate_pct: number
  trades: number
  sharpe: number
  sortino: number
}
type Study = {
  id?: number
  rows?: Record<string, unknown>[]
  runs?: { strategy: string; risk: { slippage_bps: number }; metrics: Stats }[]
  metrics?: Stats
}
function Lines({ marks }: { marks: Mark[] }) {
  const values = marks.map((m) => m.equity)
  const lo = values.reduce((a, b) => Math.min(a, b), Infinity),
    hi = values.reduce((a, b) => Math.max(a, b), -Infinity),
    dd = marks.reduce((a, m) => Math.max(a, m.drawdown_pct), 1)
  if (!marks.length) return null
  return (
    <div>
      <p>Simulated equity (green) · drawdown % (red)</p>
      <svg
        width="100%"
        height="150"
        viewBox="0 0 800 150"
        preserveAspectRatio="none"
        aria-label="Simulated equity and drawdown"
      >
        <polyline
          fill="none"
          stroke="var(--green)"
          strokeWidth="2"
          points={marks
            .map((m, i) =>
              [(800 * i) / (marks.length - 1 || 1), 100 - (95 * (m.equity - lo)) / (hi - lo || 1)].join(
                ',',
              ),
            )
            .join(' ')}
        />
        <polyline
          fill="none"
          stroke="var(--red)"
          strokeWidth="2"
          points={marks
            .map((m, i) =>
              [(800 * i) / (marks.length - 1 || 1), 110 + (40 * m.drawdown_pct) / dd].join(','),
            )
            .join(' ')}
        />
      </svg>
    </div>
  )
}
export default function StudyResults({ result: data }: { result: unknown }) {
  const result = data as Study
  const [page, set] = useState(0)
  const rows = result.rows || []
  const keys = Object.keys(rows[0] || {}).filter((k) => typeof rows[0][k] !== 'object')
  const metrics = result.metrics || result.runs?.[0]?.metrics
  return (
    <>
      {result.runs && (
        <div className="panel">
          <table>
            <thead>
              <tr>
                {[
                  'Strategy',
                  'Slip bps',
                  'Return %',
                  'Max DD %',
                  'Closed',
                  'Win %',
                  'Sharpe',
                  'Sortino',
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.runs.map(({ strategy, risk, metrics: m }, i) => (
                <tr key={i}>
                  {[
                    strategy,
                    risk.slippage_bps,
                    m.total_return_pct,
                    m.max_drawdown_pct,
                    m.trades,
                    m.win_rate_pct,
                    m.sharpe,
                    m.sortino,
                  ].map((x, j) => (
                    <td key={j}>{x ?? '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {metrics && <Lines marks={metrics.equity_curve} />}
      {rows.length > 0 && (
        <div className="panel">
          <div className="signalbar">
            <Button disabled={!page} onClick={() => set(page - 1)}>
              Previous
            </Button>
            {rows.length} results
            <Button disabled={(page + 1) * 20 >= rows.length} onClick={() => set(page + 1)}>
              Next
            </Button>
          </div>
          <table>
            <thead>
              <tr>
                {keys.map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(20 * page, 20 * (page + 1)).map((r, i) => (
                <tr key={i}>
                  {keys.map((k) => (
                    <td key={k}>{String(r[k] ?? '—')}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result.id && (
        <a className="link" href={'/api/lab/export/study?rid=' + result.id} download>
          Export study #{result.id}
        </a>
      )}
    </>
  )
}
