import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { Button, money } from './ui'
type Ticket = {
  qty: number
  symbol: string
  id: string
  status: string
  side: string
  limit: number | null
}
type Account = {
  paused: boolean
  summary: Record<string, number>
  reconciliation: { ok: boolean }
  tickets: Ticket[]
  metrics: { equity_curve: { equity: number; drawdown_pct: number }[] }
}
type Props = {
  run: (path: string, body?: unknown) => void
  symbols: string[]
  choose: (text: string) => void
  lists: Record<string, string[]>
  thresholds: Record<string, Record<string, number>>
  strategy: string
}
const blank = { id: '', symbol: '', side: 'BUY', qty: 1, limit: null }
export default function Operations({ run, symbols, choose, lists, thresholds, strategy }: Props) {
  const [name, set] = useState('Core'),
    [search, find] = useState(''),
    [at, schedule] = useState('10:00'),
    [ticket, edit] = useState<Ticket>({ ...blank, status: '' }),
    [source, chat] = useState(''),
    [file, select] = useState<File>(),
    [error, warn] = useState('')
  const portfolio = useQuery({
    queryKey: ['portfolio'],
    queryFn: () => api<Account>('/lab/portfolio'),
    refetchInterval: 5000,
  })
  const account = portfolio.data
  function send(action: string) {
    run('ticket', {
      id: ticket.id,
      side: ticket.side,
      symbol: ticket.symbol,
      qty: ticket.qty,
      limit: ticket.limit,
      action,
    })
  }
  const visible = symbols.filter((s) => s.includes(search.toUpperCase()))
  async function archive() {
    try {
      if (!file || file.size > 8e6) throw Error('Select a Telegram Desktop JSON export under 8 MB')
      const data = JSON.parse(await file.text())
      const start = (document.getElementById('archiveFrom') as HTMLInputElement).value,
        end = (document.getElementById('archiveTo') as HTMLInputElement).value
      if (!source || !data.id || ![String(data.id), '-' + data.id, '-100' + data.id].includes(source))
        throw Error('Chat ID does not match export')
      warn('')
      run('archive', { chat_id: data.id, source, start, end, messages: data.messages })
    } catch (e) {
      warn((e as Error).message)
    }
  }
  return (
    <>
      <details className="panel">
        <summary>Watchlists and schedules</summary>
        <div className="signalbar">
          {Object.keys(lists).map((k) => (
            <Button
              variant="outline"
              key={k}
              onClick={() => {
                set(k)
                choose(lists[k].join(','))
              }}
            >
              {k}
            </Button>
          ))}
        </div>
        <div className="signalbar">
          <label>
            List name
            <input value={name} onChange={(e) => set(e.target.value)} />
          </label>
          <label>
            Symbols
            <input
              value={symbols.join(',')}
              onChange={(e) => choose(e.target.value.toUpperCase())}
              onKeyDown={(e) => {
                if (e.key === ',') {
                  e.preventDefault()
                  const next = window.prompt('Add NSE symbol')
                  if (next) choose([...symbols, next.toUpperCase()].join(','))
                }
              }}
            />
          </label>
          <label>
            Find stock
            <input value={search} onChange={(e) => find(e.target.value)} />
          </label>
          <Button onClick={() => choose([...symbols].sort().join(','))}>Sort A–Z</Button>
          <Button onClick={() => run('lists', { name, symbols, above: thresholds[name] || {} })}>
            Save and inspect
          </Button>
        </div>
        <div className="signalbar">
          {visible.map((s, i) => (
            <div key={i}>
              <button className="link" onClick={() => choose(symbols.filter((x) => x !== s).join(','))}>
                {s} ×
              </button>{' '}
              <button
                onClick={() => {
                  const v = prompt('Alert above ₹ (0 removes)', String(thresholds[name]?.[s] || 0))
                  if (v === null) return
                  const above = { ...thresholds[name] }
                  if (+v > 0) above[s] = +v
                  else delete above[s]
                  run('lists', { name, symbols, above })
                }}
              >
                Alert {thresholds[name]?.[s]}
              </button>
            </div>
          ))}
        </div>
        <div className="signalbar">
          <label>
            Import one-column CSV
            <input
              type="file"
              accept=".csv"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                if (f)
                  choose(
                    (await f.text())
                      .toUpperCase()
                      .replace(/^SYMBOL\s*/, '')
                      .trim()
                      .split(/\s+/)
                      .join(','),
                  )
              }}
            />
          </label>
          <a
            className="link"
            download="watchlist.csv"
            href={
              'data:text/csv,' +
              encodeURIComponent('symbol\n' + symbols.filter((s) => /^[A-Z0-9]/.test(s)).join('\n'))
            }
          >
            Export CSV
          </a>
          <label>
            Daily scan IST
            <input type="time" value={at} onChange={(e) => schedule(e.target.value)} />
          </label>
          {[true, false].map((enabled) => (
            <Button
              key={String(enabled)}
              onClick={() => run('schedule', { strategy, watchlist: name, at, enabled })}
            >
              {enabled ? 'Schedule' : 'Stop'} {strategy}
            </Button>
          ))}
        </div>
        <p>
          Use a saved active strategy and list. Scans use stored daily bars. Refresh history before the
          scan.
        </p>
      </details>
      <details className="panel">
        <summary>Continuous paper account · FYERS</summary>
        {portfolio.error?.message}
        {account && (
          <>
            <div className="signalbar">
              {['cash', 'equity', 'exposure', 'realized', 'unrealized'].map((k) => (
                <strong key={k}>
                  {k} {money(account.summary[k])}
                </strong>
              ))}
            </div>
            <p>
              {account.reconciliation.ok ? 'Reconciled' : 'Ledger mismatch'} ·{' '}
              {account.paused ? 'Entries paused' : 'Entries enabled'} · Pending tickets require fresh
              FYERS quotes during market hours.
            </p>
            <div className="signalbar">
              <Button onClick={() => run('control/' + (account.paused ? 'resume' : 'pause'), {})}>
                {account.paused ? 'Resume' : 'Pause'} entries
              </Button>
              <Button
                disabled={!account.paused}
                onClick={() => {
                  if (confirm('Archive the current simulated account and reset?'))
                    run('control/reset', {})
                }}
              >
                Archive and reset
              </Button>
              <Button onClick={() => run('portfolio')}>Portfolio report</Button>
            </div>
            <div className="signalbar">
              <select
                aria-label="Side"
                value={ticket.side}
                onChange={(e) => edit({ ...ticket, side: e.target.value })}
              >
                <option>BUY</option>
                <option>SELL</option>
              </select>
              <label>
                Symbol
                <input
                  value={ticket.symbol}
                  onChange={(e) => edit({ ...ticket, symbol: e.target.value.toUpperCase() })}
                />
              </label>
              <label>
                Shares
                <input
                  type="number"
                  value={ticket.qty}
                  onChange={(e) => edit({ ...ticket, qty: +e.target.value })}
                />
              </label>
              <label>
                Limit · blank for market
                <input
                  type="number"
                  value={ticket.limit ?? ''}
                  onChange={(e) => edit({ ...ticket, limit: +e.target.value || null })}
                />
              </label>
              <Button onClick={() => send(ticket.id ? 'modify' : 'place')}>
                {ticket.id ? 'Modify' : 'Place'} paper ticket
              </Button>
              <Button variant="outline" onClick={() => edit({ ...blank, status: '' })}>
                Clear
              </Button>
            </div>
            {account.tickets.map((t) => (
              <p key={t.id}>
                {t.side} {t.qty} {t.symbol} · {t.status}{' '}
                {t.status === 'Pending' && (
                  <>
                    <button className="link" onClick={() => edit(t)}>
                      Edit
                    </button>{' '}
                    <button
                      className="link"
                      onClick={() =>
                        run('ticket', { id: t.id, symbol: t.symbol, qty: t.qty, action: 'cancel' })
                      }
                    >
                      Cancel
                    </button>
                  </>
                )}
              </p>
            ))}
          </>
        )}
      </details>
      <details className="panel">
        <summary>Historical Telegram research</summary>
        <p>
          Use only authorized Telegram Desktop exports for monitored groups. Historical analysis cannot
          place orders.
        </p>
        <div className="signalbar">
          <label>
            Chat ID
            <input value={source} onChange={(e) => chat(e.target.value)} />
          </label>
          <label>
            From
            <input id="archiveFrom" type="date" />
          </label>
          <label>
            Through
            <input id="archiveTo" type="date" />
          </label>
          <input
            type="file"
            aria-label="Telegram export"
            accept=".json"
            onChange={(e) => select(e.target.files?.[0])}
          />
          <Button onClick={archive}>Analyze archive</Button>
          <Button onClick={() => run('reliability')}>Compare archives</Button>
          {error}
        </div>
      </details>
    </>
  )
}
