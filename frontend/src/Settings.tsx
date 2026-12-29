import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, Save } from 'lucide-react'
import { api, post } from './api'
import { Button, Empty, stamp, type Props } from './ui'
import { daysBefore, feedLabels, initialSymbols, parseSymbols, todayIST } from './feed'
import type { Snapshot } from './types'
import { Safety } from './Trading'
import { entryModes } from './markets/stocks'

const names: Record<string, string> = {
  capital: 'Starting capital (₹)',
  stop_mode: 'Stop method',
  stop_pct: 'Fixed stop (%)',
  atr_multiple: 'ATR multiple',
  trailing_pct: 'Trailing stop (%)',
  target_pct: 'Target (%)',
  partial_at_pct: 'Partial profit at (%)',
  partial_sell_pct: 'Partial size (%)',
  breakeven_at_pct: 'Move to entry at (%)',
  risk_pct: 'Risk per trade (%)',
  max_trade_pct: 'Capital per trade (%)',
  max_positions: 'Position limit',
  max_daily_loss_pct: 'Daily loss limit (%)',
  max_daily_trades: 'Daily entry limit',
  max_exposure_pct: 'Exposure limit (%)',
  cooldown_minutes: 'Loss cooldown (min)',
  cost_model: 'Charges',
  brokerage_bps: 'Brokerage (bps)',
  brokerage_cap: 'Brokerage cap (₹)',
  stt_bps: 'Delivery STT (bps)',
  exchange_bps: 'Exchange fees (bps)',
  sebi_bps: 'SEBI fees (bps)',
  stamp_bps: 'Stamp duty (bps)',
  gst_pct: 'GST (%)',
  dp_charge: 'DP charge (₹)',
  stt_buy_bps: 'Flat STT on buys (bps)',
  stt_sell_bps: 'Flat STT on sells (bps)',
  latency_seconds: 'Ticket latency (seconds)',
  execution_delay_ms: 'Desk execution delay (ms)',
  expenses_bps: 'Transaction costs (bps)',
  slippage_bps: 'Slippage (bps)',
  participation_pct: 'Max volume share (%)',
  mode: 'Entry strategy',
  health: 'Broker health',
  prepare: 'Prepare watchlist',
  start: 'Start monitoring',
  stop: 'Stop monitoring',
  history: 'Refresh history',
  scan: 'Full scan',
  watchlist: 'Next watchlist',
  report: 'Daily report',
}
type Schema = Record<
  string,
  Record<
    string,
    {
      enum?: string[]
      type: string
      minimum?: number
      maximum?: number
      title: string
      description?: string
      default: string | number | boolean
    }
  >
>
type Page = Props & { page: string }
function Configure(props: Page) {
  const { page, data, mutate, busy } = props
  const schema = useQuery({ queryKey: ['schema'], queryFn: () => api<Schema>('/schema') })
  const [config, set] = useState(data.config)
  const groups = page === 'risk' ? ['risk'] : ['entry', 'scanner']
  if (!schema.data) return <Empty>{schema.error?.message ?? 'Loading settings…'}</Empty>
  const update = (g: string, k: string, v: string | number | boolean) =>
    set((old) => ({ ...old, [g]: { ...old[g], [k]: v } }))
  return (
    <>
      {page === 'risk' && <Safety {...props} />}
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          const patch = Object.fromEntries(
            groups.map((g) => [
              g,
              Object.fromEntries(
                Object.entries(config[g]).map(([k, v]) => [
                  k,
                  ['integer', 'number'].includes(schema.data[g][k].type) ? Number(v) : v,
                ]),
              ),
            ]),
          )
          void mutate('/config', { ...data.config, ...patch }, 'Settings saved')
        }}
      >
        {groups.map((g) => (
          <section className="panel pad stack" key={g}>
            <div className="row spaced">
              <h2>
                {
                  {
                    entry: 'Breakout entry',
                    risk: 'Risk limits and execution',
                    scanner: 'VCP screening',
                  }[g]
                }
              </h2>
              <button
                className="link"
                type="button"
                onClick={() =>
                  set({
                    ...config,
                    [g]: Object.fromEntries(
                      Object.entries(schema.data[g]).map(([k, m]) => [k, m.default]),
                    ),
                  })
                }
              >
                Load defaults
              </button>
            </div>
            {g === 'risk' && (
              <p className="muted text-xs">
                Capital applies to the next empty account. New stops and targets apply to new entries.
                Set trailing, partial profit or break-even thresholds to zero to disable them. Gaps may
                increase losses.
              </p>
            )}
            <div className="fields">
              {Object.entries(config[g]).map(([k, v]) => {
                const meta = schema.data[g][k]
                const name = names[k] || meta.description || meta.title
                if (typeof v === 'boolean')
                  return (
                    <label className="form-check" key={k}>
                      <input
                        type="checkbox"
                        checked={v}
                        onChange={(e) => update(g, k, e.target.checked)}
                      />
                      {name}
                    </label>
                  )
                return (
                  <label key={k}>
                    {name}
                    {meta.enum ? (
                      <select value={v} onChange={(e) => update(g, k, e.target.value)}>
                        {meta.enum.map((x) => (
                          <option value={x} key={x}>
                            {entryModes[x] ??
                              (
                                {
                                  fixed: 'Fixed percentage',
                                  atr: 'ATR',
                                  swing: 'Swing low',
                                  delivery: 'Delivery charges',
                                  flat: 'Flat charges',
                                } as Record<string, string>
                              )[x] ??
                              x}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        required
                        type={k.endsWith('_time') ? 'time' : 'number'}
                        step={meta.type === 'integer' ? 1 : meta.type === 'string' ? 60 : 'any'}
                        min={meta.minimum}
                        max={meta.maximum}
                        value={v}
                        onChange={(e) => update(g, k, e.target.value)}
                      />
                    )}
                  </label>
                )
              })}
            </div>
            {g === 'risk' && (
              <div className="row wrap">
                <span className="muted">Fixed stop presets</span>
                {[0.5, 1, 2, 3].map((n) => (
                  <Button
                    variant="outline"
                    size="sm"
                    type="button"
                    key={n}
                    onClick={() => {
                      update(g, 'stop_mode', 'fixed')
                      update(g, 'stop_pct', n)
                    }}
                  >
                    {n}%
                  </Button>
                ))}
              </div>
            )}
          </section>
        ))}
        <div>
          <Button disabled={busy}>
            <Save />
            Save settings
          </Button>
        </div>
      </form>
    </>
  )
}
function FeedSettings({ data, mutate, busy }: Props) {
  const [mode, setMode] = useState<Snapshot['mode']>(data.mode)
  const [names, setNames] = useState(() => initialSymbols(data))
  const [error, setError] = useState('')
  const today = todayIST()
  const yesterday = daysBefore(today, 1)
  const weekday = new Date(yesterday).getUTCDay()
  const previousSession = daysBefore(yesterday, weekday === 0 ? 2 : weekday === 6 ? 1 : 0)
  const [date, setDate] = useState(data.mode === 'replay' ? data.date : previousSession)
  return (
    <form
      className="panel pad stack"
      onSubmit={(e) => {
        e.preventDefault()
        setError('')
        try {
          const symbols = mode === 'demo' ? [] : parseSymbols(names)
          void mutate(
            '/feed',
            { mode, symbols, ...(mode === 'replay' && { date }) },
            'Market data updated',
          )
        } catch (err) {
          setError((err as Error).message)
        }
      }}
    >
      <h2>Market data</h2>
      <p className="muted">
        {feedLabels[data.mode]} · {data.feed_status}
      </p>
      <div className="fields">
        <label>
          Data feed
          <select
            value={mode}
            onChange={(e) => {
              setMode(e.target.value as Snapshot['mode'])
              setError('')
            }}
          >
            <option value="demo">Demo · Synthetic NSE data</option>
            <option value="live">FYERS · Live quotes</option>
            <option value="replay">FYERS · Historical replay</option>
          </select>
        </label>
        {mode === 'replay' && (
          <label>
            Session date (IST)
            <input
              required
              type="date"
              max={yesterday}
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </label>
        )}
      </div>
      {mode !== 'demo' && (
        <>
          <label>
            NSE symbols (1–20, comma separated)
            <input
              required
              value={names}
              onChange={(e) => setNames(e.target.value)}
              spellCheck={false}
            />
          </label>
          <p className="muted text-xs">
            {mode === 'live'
              ? 'Uses today’s IST session and resumes the live-feed paper account across days and restarts.'
              : 'Starts a fresh paper account for this historical session.'}{' '}
            FYERS access is read-only. All trades are simulated.
          </p>
        </>
      )}
      {error && (
        <p role="alert" className="negative">
          {error}
        </p>
      )}
      <div>
        <Button disabled={busy || (mode === 'demo' && data.mode === 'demo')}>
          {busy ? 'Loading…' : 'Apply feed'}
        </Button>
      </div>
    </form>
  )
}

function Broker(props: Props) {
  const { data } = props
  const client = useQueryClient()
  const [health, set] = useState('')
  const [url, setUrl] = useState('')
  const [pending, wait] = useState(false)
  async function request(task: () => Promise<string>) {
    wait(true)
    try {
      set(await task())
    } catch (e) {
      set((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <section className="panel pad stack">
        <h2>Paper execution</h2>
        <p className="muted">
          All orders stay in the local simulator, including when FYERS supplies quotes. Real trading is
          disabled.
        </p>
        <div className="facts">
          <div>
            Execution<b>Paper only</b>
          </div>
          <div>
            Background jobs<b>{data.broker.queue}</b>
          </div>
          <div>
            Notifications<b>{data.broker.telegram ? 'In-app + Telegram' : 'In-app'}</b>
          </div>
        </div>
      </section>
      <FeedSettings key={data.mode + data.date} {...props} />
      <section className="panel pad stack">
        <h2>Provider connections</h2>
        <p className="muted">
          FYERS v3 is optional and read-only. Configure the client ID, secret and redirect URI on the
          server to use live quotes or historical sessions.
        </p>
        <div className="row wrap">
          {['mock', 'paper', 'fyers'].map((p) => (
            <Button
              disabled={pending}
              key={p}
              variant="outline"
              onClick={() =>
                request(
                  async () => (await api<{ message: string }>('/broker/health?provider=' + p)).message,
                )
              }
            >
              Check {p === 'fyers' ? 'FYERS' : p}
            </Button>
          ))}
          {data.broker.configured && (
            <Button
              onClick={() =>
                request(async () => {
                  setUrl((await post<{ url: string }>('/broker/auth')).url)
                  return 'Complete authorization within ten minutes.'
                })
              }
            >
              Authorize FYERS
            </Button>
          )}
        </div>
        {health && <p role="status">{health}</p>}
        {url && (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault()
              const body = Object.fromEntries(new FormData(e.currentTarget))
              setUrl('')
              void request(async () => {
                const result = await post<{ message: string }>('/broker/exchange', body)
                await client.invalidateQueries({ queryKey: ['desk'] })
                return result.message
              })
            }}
          >
            <a className="link" href={url} target="_blank" rel="noreferrer">
              Open FYERS sign-in
            </a>
            <p>Copy the authorization code and state from the registered redirect URL.</p>
            <label>
              Authorization code
              <input required name="code" type="password" autoComplete="off" />
            </label>
            <label>
              State
              <input required name="state" />
            </label>
            <Button>Connect data session</Button>
          </form>
        )}
      </section>
    </>
  )
}
export default function Settings(props: Page) {
  const { page, data, mutate, busy } = props
  const [schedule, setSchedule] = useState(data.schedule)
  const [search, filter] = useState('')
  const alerts = page === 'notifications'
  if (page === 'risk' || page === 'strategy') return <Configure {...props} />
  const entries = (alerts ? data.notifications : data.logs).filter((l) =>
    (l.kind + ' ' + l.message).toLowerCase().includes(search.toLowerCase()),
  )
  return (
    <>
      <div className="tabs">
        {['broker', 'schedule', 'notifications', 'logs'].map((p, i) => (
          <a key={p} aria-current={p === page ? 'page' : undefined} href={'#' + p}>
            {['Brokers', 'Schedule', 'Notifications', 'System logs'][i]}
          </a>
        ))}
      </div>
      {page === 'broker' ? (
        <Broker {...props} />
      ) : page === 'schedule' ? (
        <section className="panel pad stack">
          <h2>Exchange schedule · IST</h2>
          <p className="muted">
            Maintenance follows the exchange calendar. During market hours, quotes are reviewed every
            five minutes and developing setups every fifteen. Replay has its own clock.
          </p>
          <div className="fields">
            {Object.entries(schedule).map(([k, v]) => (
              <label key={k}>
                {names[k]}
                <input
                  type="time"
                  value={v}
                  onChange={(e) => setSchedule({ ...schedule, [k]: e.target.value })}
                />
              </label>
            ))}
          </div>
          <div>
            <Button disabled={busy} onClick={() => mutate('/schedule', schedule, 'Schedule saved')}>
              Save schedule
            </Button>
          </div>
        </section>
      ) : (
        <section className="panel table-panel">
          <div className="panel-title">
            <input
              placeholder="Filter events…"
              aria-label="Filter events"
              value={search}
              onChange={(e) => filter(e.target.value)}
            />
            {alerts && (
              <Button variant="outline" disabled={!data.unread} onClick={() => mutate('/read')}>
                <Bell />
                Mark all read
              </Button>
            )}
          </div>
          {entries.length ? (
            entries.map((l) => (
              <div className="list-row wrap" key={l.id}>
                <span className="link">{l.kind.replaceAll('_', ' ')}</span>
                <span className="flex-1 min-w-40">{l.message}</span>
                <time className="muted">{stamp(l.time)} IST</time>
              </div>
            ))
          ) : (
            <Empty>No events to show.</Empty>
          )}
        </section>
      )}
    </>
  )
}
