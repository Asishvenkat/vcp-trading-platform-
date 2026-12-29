import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, post } from './api'
import { Button } from './ui'
type Health = {
  preferences: { summary_time?: string; widgets?: string[]; timezone?: string }
  database: string
  telegram: string
  failed_jobs: number
  halted: boolean
  uptime_seconds: number
  last_sync: string
}
export function Status({ compact = false }: { compact?: boolean }) {
  const q = useQuery({
    queryKey: ['system'],
    queryFn: () => api<Health>('/lab/health'),
    refetchInterval: 30000,
  })
  const [error, warn] = useState('')
  if (!q.data) return <p>{q.error?.message || 'Checking system…'}</p>
  const d = q.data,
    p = d.preferences,
    keys = ['database', 'telegram', 'failed_jobs', 'halted', 'uptime_seconds', 'last_sync'] as const
  return (
    <div className="intel">
      <div className="signalbar">
        {(p.widgets || keys).map((k) => (
          <small key={k}>
            {k.replaceAll('_', ' ')} · {String(d[k as (typeof keys)[number]] ?? '—')}
          </small>
        ))}
      </div>
      <details className="panel" open={!compact}>
        <summary>System health and dashboard settings</summary>
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            try {
              const f = new FormData(e.currentTarget)
              await post('/lab/preferences', {
                summary_time: f.get('summary'),
                timezone: f.get('zone'),
                widgets: f.getAll('widget'),
              })
              await q.refetch()
              warn('Saved')
            } catch (err) {
              warn((err as Error).message)
            }
          }}
        >
          <div className="signalbar">
            {keys.map((k) => (
              <label key={k}>
                <input
                  name="widget"
                  type="checkbox"
                  value={k}
                  defaultChecked={!p.widgets || p.widgets.includes(k)}
                />
                {k}
              </label>
            ))}
          </div>
          <div className="signalbar">
            <label>
              Summary IST
              <input required type="time" name="summary" defaultValue={p.summary_time || '16:00'} />
            </label>
            <label>
              Display clock
              <select name="zone" defaultValue={p.timezone}>
                <option>Asia/Kolkata</option>
                <option>UTC</option>
              </select>
            </label>
            {new Date().toLocaleTimeString('en-IN', { timeZone: p.timezone || 'Asia/Kolkata' })}
            <Button>Save dashboard</Button>
            {error}
          </div>
        </form>
        <pre className="signal-json">{JSON.stringify(d, null, 2)}</pre>
      </details>
    </div>
  )
}
export default function Reports() {
  const [kind, report] = useState('signals'),
    [start, from] = useState(''),
    [end, to] = useState(''),
    [source, select] = useState(''),
    [rid, id] = useState('')
  const params = new URLSearchParams()
  if (start) params.set('start', start)
  if (end) params.set('end', end)
  if (source) params.set('source', source)
  if (rid) params.set('rid', rid)
  return (
    <section className="intel">
      <Status />
      <div className="panel">
        <h3>Download simulation reports</h3>
        <div className="signalbar">
          <label>
            Report
            <select value={kind} onChange={(e) => report(e.target.value)}>
              {'signals sources journal orders trades portfolio risk periods study replay'
                .split(' ')
                .map((k) => (
                  <option key={k}>{k}</option>
                ))}
            </select>
          </label>
          <label>
            From
            <input type="date" onChange={(e) => from(e.target.value)} />
          </label>
          <label>
            Through
            <input type="date" onChange={(e) => to(e.target.value)} />
          </label>
          <label>
            Source ID
            <input onChange={(e) => select(e.target.value)} />
          </label>
          {kind === 'study' && (
            <label>
              Study ID
              <input type="number" onChange={(e) => id(e.target.value)} />
            </label>
          )}
        </div>
        <p>
          Use a saved study ID for screens, archives and backtests. Date and source filters apply to
          matching event records. Portfolio and backtest summaries cover their full window.
        </p>
        <div className="signalbar">
          {['csv', 'xlsx', 'pdf'].map((f) => (
            <a
              className="link"
              key={f}
              href={'/api/lab/export/' + kind + '?fmt=' + f + '&' + params.toString()}
              download
            >
              {f.toUpperCase()}
            </a>
          ))}
        </div>
      </div>
    </section>
  )
}
