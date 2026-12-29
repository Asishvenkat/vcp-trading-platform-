import { useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle, ShieldAlert } from 'lucide-react'
import { post } from './api'
import type { Costs, Order, Position, Trade } from './ledger'
import { Badge, Button, color, Empty, Modal, money, signed, stamp, type Props } from './ui'
import { Positions, Stats } from './Overview'

const charges: Record<keyof Costs, string> = {
  brokerage: 'Brokerage',
  stt: 'STT',
  exchange: 'Exchange',
  sebi: 'SEBI',
  stamp: 'Stamp duty',
  gst: 'GST',
  dp: 'DP',
  other: 'Other',
  slippage: 'Slippage',
  spread: 'Spread',
}

export function CostDetails({ costs, total }: { costs?: Costs; total: number }) {
  if (!costs) return null
  return (
    <details className="small-text">
      <summary className="link">Cost breakdown · {money(total)} fees</summary>
      <div className="facts mt-3">
        {(Object.keys(charges) as (keyof Costs)[]).map((key) => (
          <div key={key}>
            {charges[key]}
            <b>{money(costs[key] ?? 0)}</b>
          </div>
        ))}
      </div>
      <p className="muted mt-2">Fill prices include spread and slippage. Fees are charged separately.</p>
    </details>
  )
}

export function OrderTicket({
  data,
  initialSide,
  stock,
  onClose,
  navigate,
}: Props & { initialSide: 'BUY' | 'SELL'; stock: string; onClose: () => void }) {
  const client = useQueryClient()
  const [symbol, setSymbol] = useState(stock)
  const [side, setSide] = useState(initialSide)
  const [qty, setQty] = useState('')
  const [limit, setLimit] = useState('')
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const [result, setResult] = useState<Order>()
  const [key] = useState(() => Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-'))
  const ticket = {
    symbol,
    side,
    qty: qty ? Number(qty) : null,
    limit: limit ? Number(limit) : null,
    client_id: key,
  }
  const s = data.stocks.find((s) => s.symbol === symbol)
  const preview = useQuery({
    queryKey: ['preview', data.mode, data.date, data.revision, ticket],
    queryFn: () =>
      post<{ order: Order; position: Position | null; cash: number }>('/orders/preview', ticket),
    enabled: !!s && !result && data.cursor > 0,
    retry: false,
    gcTime: 5000,
  })
  const estimate = preview.data
  const unavailable = data.mode === 'live' && (preview.isError || data.feed_status !== 'FYERS connected')
  if (!s && !result)
    return (
      <Modal title="Paper order" onClose={onClose}>
        <p>{symbol} is unavailable in the current feed.</p>
        <Button onClick={onClose}>Close</Button>
      </Modal>
    )
  const latest = result && (data.orders.find((o) => o.id === result.id) ?? result)
  const held = data.positions.find((p) => p.symbol === symbol)
  async function send(e: FormEvent) {
    e.preventDefault()
    setPending(true)
    try {
      const order = await post<Order>('/orders', ticket)
      setResult(order)
      await client.invalidateQueries({ queryKey: ['desk'] })
    } catch (err) {
      setMessage((err as Error).message)
    } finally {
      setPending(false)
    }
  }
  return (
    <Modal title="Paper order" onClose={onClose}>
      {latest ? (
        <>
          <h2
            className={latest.filled ? 'positive' : latest.status === 'Pending' ? 'muted' : 'negative'}
          >
            {latest.status} · {latest.symbol}
          </h2>
          <p>
            {latest.filled
              ? latest.side +
                ' ' +
                latest.filled +
                ' at ' +
                money(latest.price) +
                ' · ' +
                money(latest.fees) +
                ' fees'
              : latest.reason}
          </p>
          {latest.filled > 0 && <CostDetails costs={latest.costs} total={latest.fees} />}
          <Button
            onClick={() => {
              onClose()
              navigate('orders')
            }}
          >
            View orders
          </Button>
        </>
      ) : (
        <form onSubmit={send} className="stack">
          <div className="segmented">
            {(['BUY', 'SELL'] as const).map((v) => (
              <button type="button" key={v} aria-pressed={side === v} onClick={() => setSide(v)}>
                {v === 'BUY' ? 'Buy' : 'Sell'}
              </button>
            ))}
          </div>
          <label>
            Stock
            <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              {[...data.stocks]
                .sort((a, b) => a.symbol.localeCompare(b.symbol))
                .map((s) => (
                  <option key={s.symbol} value={s.symbol}>
                    {s.symbol} · {s.name}
                  </option>
                ))}
            </select>
          </label>
          <div className="row spaced">
            <span className="row">
              <Badge symbol={symbol} />
              {s && s.price > 0 ? money(s.price) : 'Awaiting quote'}
            </span>
            <span className="muted">{held?.qty ?? 0} held</span>
          </div>
          <label>
            Quantity
            <input
              type="number"
              min={1}
              step={1}
              value={qty}
              placeholder={side === 'BUY' ? 'Automatic risk sizing' : 'All held shares'}
              onChange={(e) => setQty(e.target.value)}
            />
          </label>
          <label>
            Limit price (₹)
            <input
              type="number"
              min={0.01}
              step={0.01}
              placeholder="Market"
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
            />
          </label>
          <div className="row spaced">
            <span className="muted">Available cash</span>
            {money(data.summary.cash)}
          </div>
          {estimate && (
            <div className="stack estimate">
              {estimate.order.filled ? (
                <>
                  <div className="row spaced">
                    <span>Estimated fill</span>
                    <b>
                      {estimate.order.filled} × {money(estimate.order.price)}
                    </b>
                  </div>
                  <div className="row spaced">
                    <span>Fees</span>
                    {money(estimate.order.fees)}
                  </div>
                  {side === 'BUY' && estimate.position && (
                    <div className="row spaced">
                      <span>Stop / target</span>
                      {money(estimate.position.stop)} / {money(estimate.position.target)}
                    </div>
                  )}
                  <div className="row spaced">
                    <span>Cash after order</span>
                    {money(estimate.cash)}
                  </div>
                </>
              ) : (
                <p className={estimate.order.status === 'Pending' ? 'muted' : 'negative'}>
                  Expected {estimate.order.status.toLowerCase()} order · {estimate.order.reason}
                </p>
              )}
            </div>
          )}
          {preview.error && <p className="negative">{preview.error.message}</p>}
          <p className="muted small-text">
            Paper execution on {data.mode === 'live' ? 'FYERS quotes' : 'replay prices'}.
            {Number(data.config.risk.execution_delay_ms) > 0 &&
              ' Orders wait for the first quote after the configured delay.'}{' '}
            Fees and slippage apply. Stops can fill below the trigger.
          </p>
          {!data.cursor && (
            <p className="warning">
              {data.mode === 'live'
                ? 'Waiting for a fresh quote.'
                : 'Step the replay once to see available liquidity.'}
            </p>
          )}
          {message && <p className="negative">{message}</p>}
          <Button disabled={pending || !s || !data.cursor || unavailable || (side === 'BUY' && data.halted)}>
            {side === 'BUY' ? 'Place paper buy' : 'Place paper sell'}
          </Button>
        </form>
      )}
    </Modal>
  )
}

export function Safety({ data, mutate, busy }: Props) {
  return (
    <div className="panel pad row wrap spaced">
      <div>
        <h2>
          <ShieldAlert />
          Emergency halt
        </h2>
        <p className="muted mt-1 text-xs">Block new entries and keep protective exits active.</p>
      </div>
      <Button
        disabled={busy}
        variant={data.halted ? 'outline' : 'destructive'}
        onClick={() =>
          mutate(
            '/controls',
            { halted: !data.halted },
            data.halted ? 'Entries resumed' : 'New entries blocked',
          )
        }
      >
        {data.halted ? 'Resume entries' : 'Halt entries'}
      </Button>
    </div>
  )
}
export function Journal({ trades, mutate }: { trades: Trade[]; mutate?: Props['mutate'] }) {
  const [edit, setEdit] = useState<Trade>()
  return (
    <>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                'Stock',
                'Entry date',
                'Exit date',
                'Qty',
                'Entry',
                'Exit',
                'Fees',
                'Net P&L',
                'Reason',
                ...(mutate ? ['Journal'] : []),
              ].map((t) => (
                <th key={t}>{t}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {trades.map((t) => (
              <tr key={t.id}>
                <td>{t.symbol}</td>
                <td>{stamp(t.opened_at)}</td>
                <td>{stamp(t.time)}</td>
                <td>{t.qty}</td>
                <td>{money(t.entry)}</td>
                <td>{money(t.exit)}</td>
                <td>{money(t.fees)}</td>
                <td className={color(t.pnl)}>{signed(t.pnl)}</td>
                <td>{t.reason}</td>
                {mutate && (
                  <td>
                    <button className="link" onClick={() => setEdit(t)}>
                      {t.notes ? 'View note' : 'Add note'}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!trades.length && <Empty>No exits in this period.</Empty>}
      {edit && mutate && (
        <Modal title={edit.symbol + ' · Trade journal'} onClose={() => setEdit(undefined)}>
          <textarea
            aria-label="Notes"
            rows={5}
            maxLength={1000}
            value={edit.notes}
            onChange={(e) => setEdit({ ...edit, notes: e.target.value })}
          />
          <Button
            onClick={async () => {
              if (await mutate('/trades/' + edit.id, { notes: edit.notes }, 'Note saved'))
                setEdit(undefined)
            }}
          >
            Save note
          </Button>
        </Modal>
      )}
    </>
  )
}
export default function Trading(props: Props & { page: string }) {
  const { page, data, mutate, navigate, busy } = props
  const [filter, setFilter] = useState('')
  const [audit, setAudit] = useState('')
  const orders = data.orders.filter(
    (o) =>
      !filter ||
      [o.symbol, o.status, o.source, o.reason, o.side]
        .join(' ')
        .toLowerCase()
        .includes(filter.toLowerCase()),
  )
  const trades = data.trades.filter((t) =>
    [t.symbol, t.reason, t.notes].join(' ').toLowerCase().includes(filter.toLowerCase()),
  )
  const s = data.summary
  return (
    <>
      <div className="tabs">
        {['paper', 'orders', 'positions', 'holdings', 'history'].map((p, i) => (
          <a key={p} href={'#' + p} aria-current={page === p ? 'page' : undefined}>
            {['Account', 'Orders', 'Positions', 'Holdings', 'Trade history'][i]}
          </a>
        ))}
      </div>
      {page === 'paper' && (
        <>
          <Stats {...props} />
          <section className="panel pad stack">
            <div className="row spaced wrap">
              <h2>Virtual account</h2>
              <Button
                variant="outline"
                onClick={async () => {
                  try {
                    const r = await post<{ ok: boolean; issues: string[] }>('/reconcile')
                    setAudit(
                      r.ok ? 'Cash, positions and P&L match the fill journal.' : r.issues.join(', '),
                    )
                  } catch (e) {
                    setAudit((e as Error).message)
                  }
                }}
              >
                <CheckCircle />
                Reconcile account
              </Button>
            </div>
            {audit && <p role="status">{audit}</p>}
            <div className="facts">
              {[
                ['Starting capital', money(s.capital)],
                ['Realised P&L', signed(s.realized)],
                ['Unrealised P&L', signed(s.unrealized)],
                ['Fees paid', money(s.fees)],
                ['Exposure', money(s.exposure)],
                ['Entries today', s.day_trades],
              ].map(([k, v]) => (
                <div key={k}>
                  {k}
                  <b>{v}</b>
                </div>
              ))}
            </div>
            <CostDetails costs={s.costs} total={s.fees} />
            {data.mode === 'demo' && (
              <p className="muted small-text">
                The sample includes historical rotation trades and overnight holdings. Reset to an empty
                account to isolate VCP execution.
              </p>
            )}
          </section>
          <section className="panel pad row spaced wrap">
            <div>
              <h2>Automatic paper entries</h2>
              <p className="muted small-text mt-1">
                Trade eligible signals across the active universe. Stops remain active in manual mode.
              </p>
            </div>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => mutate('/controls', { auto: !data.auto })}
            >
              {data.auto ? 'Switch to manual' : 'Enable auto entries'}
            </Button>
          </section>
          <Safety {...props} />
        </>
      )}
      {['positions', 'holdings', 'paper'].includes(page) ? (
        <Positions {...props} holdings={page === 'holdings'} />
      ) : (
        <section className="panel table-panel">
          <div className="panel-title">
            <h2>{page === 'orders' ? 'Paper orders' : 'Closed trades'}</h2>
            <input
              aria-label="Filter records"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter records…"
            />
          </div>
          {page === 'history' ? (
            <Journal trades={trades} mutate={mutate} />
          ) : orders.length ? (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      'Stock',
                      'Time',
                      'Side',
                      'Filled / Qty',
                      'Price',
                      'Fees',
                      'Status',
                      'Source',
                      'Reason',
                    ].map((t) => (
                      <th key={t}>{t}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {orders.map((o) => (
                    <tr key={o.id}>
                      <td>
                        <button className="symbol-link" onClick={() => navigate('analysis', o.symbol)}>
                          {o.symbol}
                        </button>
                      </td>
                      <td>{stamp(o.time)}</td>
                      <td className={o.side === 'BUY' ? 'positive' : 'negative'}>{o.side}</td>
                      <td>
                        {o.filled} / {o.qty || 'Auto'}
                      </td>
                      <td>{o.price ? money(o.price) : '—'}</td>
                      <td>
                        {o.filled && o.costs ? (
                          <details>
                            <summary className="link">{money(o.fees)}</summary>
                            {o.delay_ms !== undefined && <div>Delay {o.delay_ms} ms</div>}
                            {o.quote !== undefined && <div>Quote {money(o.quote)}</div>}
                            {(Object.keys(charges) as (keyof Costs)[]).map((key) => (
                              <div key={key}>
                                {charges[key]} {money(o.costs?.[key] ?? 0)}
                              </div>
                            ))}
                          </details>
                        ) : (
                          money(o.fees)
                        )}
                      </td>
                      <td>
                        <span
                          className={
                            'chip ' +
                            (o.filled ? 'positive' : o.status === 'Pending' ? 'muted' : 'negative')
                          }
                        >
                          {o.status}
                        </span>
                      </td>
                      <td>{o.source}</td>
                      <td>{o.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>No matching orders.</Empty>
          )}
        </section>
      )}
    </>
  )
}
