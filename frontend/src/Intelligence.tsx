import { useState } from 'react'
import { useQuery, useMutation } from '@tanstack/react-query'
import { api, post } from './api'
import { Button, Empty, money, Modal } from './ui'
import './intelligence.css'

type Preference = {
  mode: string
  state: string
  rules: Record<string, string[] | number | boolean | string | null>
}
type Row = {
  id: number
  source: string
  origin: string
  symbol: string
  time: string
  original: string
  entry: number[]
  targets: number[]
  direction: string
  stop: number
  confidence: number
  mode: string
  status: string
  outcome: string
  failed: string[]
  checks: Record<string, { ok: boolean; actual: unknown; condition: string }>
  proposal?: { side: string; reference: number; stop: number; target: number }
  market: { provider?: string; price?: number }
  latest?: { price: number }
  exits: { pnl: number }[]
  notes: string
  deleted: boolean
  expired?: boolean
  edited: boolean
}
type Data = {
  sources: Record<string, Preference>
  dialogs: Record<string, string>
  connection: string
  stats: Record<string, { count: number; signals: number; last: string; text: string }>
  rows: Row[]
  schema: Record<string, { title: string; anyOf: { type: string }[] }>
  events: string[]
  options: string[]
  outbox: {
    read?: boolean
    severity?: string
    id: string
    message: string
    status: string
    attempts: number
    time: string
  }[]
  analytics: Record<string, Record<string, number | null>>
  positions: { symbol: string; qty: number; entry: number; stop: number; target: number }[]
  audit: { time: string; message: string }[]
}
const modes = ['Alert', 'Paper', 'Disabled']
const labels: Record<string, string> = {
  Alert: 'Alert only',
  Paper: 'Automatic paper trading',
  Proposal: 'Manual approval · preview only',
  Disabled: 'Disabled',
  Inherit: 'Use global preference',
}
const stamp = (s: string) => s.slice(0, 16).replace('T', ' ')
type Save = (path: string, value: unknown) => void

function Editor({ data, id, save, rules }: { data: Data; id: string; save: Save; rules: boolean }) {
  const [pref, set] = useState(data.sources[id])
  const global = id === 'Global'
  return (
    <form
      className="panel"
      onSubmit={(e) => {
        e.preventDefault()
        save('/source/' + id, { mode: pref.mode, state: pref.state, rules: pref.rules })
      }}
    >
      {rules ? (
        <>
          <p>
            Demo defaults · Blank disables a condition. Unchecked overrides inherit global values. Risk
            limits can only tighten the desk limits.
          </p>
          <div className="rulegrid">
            {Object.entries(data.schema).map(([k, field]) => {
              const kind = field.anyOf[0].type
              const own = Object.hasOwn(pref.rules, k)
              const v = (own ? pref : data.sources.Global).rules[k]
              function update(value: Preference['rules'][string] | undefined) {
                const next = { ...pref.rules }
                if (value === undefined) delete next[k]
                else next[k] = value
                set({ ...pref, rules: next })
              }
              return (
                <div key={k}>
                  <label>
                    {!global && (
                      <input
                        type="checkbox"
                        checked={own}
                        onChange={(e) => update(e.target.checked ? v : undefined)}
                      />
                    )}
                    {field.title.replace('Pct', '%')}
                  </label>
                  {kind === 'boolean' ? (
                    <select
                      aria-label={field.title}
                      disabled={!own}
                      value={String(v ?? false)}
                      onChange={(e) => update(e.target.value === 'true')}
                    >
                      <option value="false">Off</option>
                      <option value="true">Required</option>
                    </select>
                  ) : (
                    <input
                      aria-label={field.title}
                      disabled={!own}
                      placeholder={
                        kind === 'array' ? 'Comma separated' : kind === 'string' ? 'HH:MM' : 'Off'
                      }
                      type={kind === 'integer' || kind === 'number' ? 'number' : 'text'}
                      step={kind === 'integer' ? 1 : 'any'}
                      value={Array.isArray(v) ? v.join(',') : String(v ?? '')}
                      onChange={(e) => {
                        const x = e.target.value
                        update(
                          !x
                            ? null
                            : kind === 'array'
                              ? x
                                  .toUpperCase()
                                  .split(',')
                                  .map((y) => y.trim())
                              : kind === 'string'
                                ? x
                                : Number(x),
                        )
                      }}
                    />
                  )}
                </div>
              )
            })}
          </div>
        </>
      ) : (
        <div className="signalbar">
          <label>
            Execution
            <select value={pref.mode} onChange={(e) => set({ ...pref, mode: e.target.value })}>
              {[...modes, ...(global ? [] : ['Inherit'])].map((m) => (
                <option key={m} value={m}>
                  {labels[m]}
                </option>
              ))}
              <option disabled>Manual real approval · unavailable</option>
              <option disabled>Automatic real trading · unavailable</option>
            </select>
          </label>
          {!global && (
            <label>
              Monitoring
              <select value={pref.state} onChange={(e) => set({ ...pref, state: e.target.value })}>
                {['Enabled', 'Paused', 'Disabled'].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </label>
          )}
        </div>
      )}
      <Button>Save {rules ? 'rules' : 'preference'}</Button>
    </form>
  )
}

function Feed({ data, save, journal }: { data: Data; save: Save; journal: boolean }) {
  const [filters, set] = useState<Record<string, string>>({})
  const [detail, open] = useState<number>()
  const selected = data.rows.find((r) => r.id === detail)
  const rows = data.rows.filter((r) =>
    Object.entries(filters).every(
      ([k, v]) =>
        !v ||
        (k === 'stock'
          ? r.symbol.includes(v.toUpperCase())
          : k === 'from'
            ? r.time.slice(0, 10) >= v
            : k === 'to'
              ? r.time.slice(0, 10) <= v
              : k === 'strategy'
                ? (r.source.startsWith('Strategy ') || r.source === 'VCP' || r.source === 'Manual'
                    ? r.source
                    : 'Telegram') === v
                : r[k as 'source' | 'status' | 'mode'] === v),
    ),
  )
  return (
    <>
      {!journal && (
        <form
          className="signalbar"
          onSubmit={(e) => {
            e.preventDefault()
            save('/manual', { text: new FormData(e.currentTarget).get('text') })
          }}
        >
          <input
            name="text"
            required
            maxLength={4096}
            aria-label="Research signal"
            placeholder="BUY INFY @ 1500 SL 1470 TGT 1560"
          />
          <Button>Analyze signal</Button>
        </form>
      )}
      <div className="signalbar">
        {Object.entries({
          source: [...new Set(data.rows.map((r) => r.source))],
          strategy: [
            'Telegram',
            'VCP',
            'Manual',
            ...Object.keys(data.sources).filter((x) => x.startsWith('Strategy ')),
          ],
          status: ['Review', 'Rejected', 'Qualified'],
          mode: modes,
          stock: [],
          from: [],
          to: [],
        }).map(([k, opts]) => (
          <label key={k}>
            {k}
            {['stock', 'from', 'to'].includes(k) ? (
              <input
                type={k === 'stock' ? 'text' : 'date'}
                onChange={(e) => set({ ...filters, [k]: e.target.value })}
              />
            ) : (
              <select onChange={(e) => set({ ...filters, [k]: e.target.value })}>
                <option value="">All</option>
                {opts.map((x) => (
                  <option key={x} value={x}>
                    {data.dialogs[x] || x}
                  </option>
                ))}
              </select>
            )}
          </label>
        ))}
      </div>
      {!rows.length ? (
        <Empty>No matching signals</Empty>
      ) : (
        <div className="panel">
          <table>
            <thead>
              <tr>
                {[
                  'Signal · IST',
                  'Source',
                  'Entry / Latest snapshot',
                  'Targets / SL',
                  'Confidence',
                  'Validation',
                  'Execution',
                  'Paper P&L',
                ].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    <button className="link" onClick={() => open(r.id)}>
                      {r.direction} {r.symbol || 'Review'} ↗
                    </button>
                    <small>
                      {stamp(r.time)} {r.deleted ? 'Deleted' : r.edited ? 'Edited' : ''}
                    </small>
                  </td>
                  <td>
                    {r.origin}
                    <small>{r.original.slice(0, 45)}</small>
                  </td>
                  <td>
                    {r.entry.join('–') || '—'} / {r.latest?.price ?? r.market.price ?? '—'}
                    <small>{r.market.provider || 'Unavailable'}</small>
                  </td>
                  <td>
                    {r.targets.join(', ') || '—'} / {r.stop ?? '—'}
                  </td>
                  <td>{r.confidence}%</td>
                  <td>
                    {r.status} {r.expired ? ' · Expired' : ''}
                    <small>{r.failed.join(', ')}</small>
                  </td>
                  <td>
                    {r.mode}
                    <small>{r.outcome}</small>
                  </td>
                  <td>{r.exits.length ? money(r.exits.reduce((a, t) => a + t.pnl, 0)) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {selected && (
        <Modal wide title={selected.symbol + ' · Signal details'} onClose={() => open(undefined)}>
          <p>{selected.original}</p>
          <form
            className="signalbar"
            onSubmit={(e) => {
              e.preventDefault()
              save('/notes/' + selected.id, { text: new FormData(e.currentTarget).get('note') })
              open(undefined)
            }}
          >
            <input name="note" aria-label="Journal note" required defaultValue={selected.notes} />
            <Button>Save note</Button>
          </form>
          {selected.proposal && (
            <p className="warning">
              Proposal only · {selected.proposal.side} {selected.symbol} at{' '}
              {money(selected.proposal.reference)} · Stop {money(selected.proposal.stop)} · Target{' '}
              {money(selected.proposal.target)} · Live unavailable
            </p>
          )}
          <h3>Validation · {selected.status}</h3>
          <div className="signal-checks">
            {Object.entries(selected.checks).map(([key, check]) => (
              <div key={key}>
                <strong className={check.ok ? 'positive' : 'negative'}>
                  {check.ok ? 'Pass' : 'Fail'}
                </strong>{' '}
                <span>{key}</span>{' '}
                <span>
                  {String(check.actual ?? 'Unavailable')} · {check.condition}
                </span>
              </div>
            ))}
          </div>
          <details open>
            <summary>Extraction and execution history</summary>
            <pre className="signal-json">{JSON.stringify(selected, null, 2)}</pre>
          </details>
        </Modal>
      )}
    </>
  )
}
export default function Intelligence({ page }: { page: string }) {
  const query = useQuery({
    queryKey: ['intelligence'],
    queryFn: () => api<Data>('/intelligence'),
    refetchInterval: 10000,
  })
  const [id, choose] = useState('Global')
  const mutation = useMutation({
    mutationFn: ([path, value]: [string, unknown]) =>
      post(path === '/read' ? '/lab/read' : '/intelligence' + path, value),
    onSuccess: () => query.refetch(),
  })
  const save: Save = (path, value) => mutation.mutate([path, value])
  const d = query.data
  if (!d) return <p>{query.error?.message || 'Loading signals…'}</p>
  if (page === 'summary')
    return d.outbox.length ? (
      <a className="link" href="#alerts">
        Signal alerts · {d.outbox[0].message}
      </a>
    ) : null
  const metrics = Object.keys(Object.values(d.analytics)[0] || {})
  return (
    <section className="intel">
      <p className="muted">
        Paper only · Real execution unavailable · FYERS snapshots and synthetic VCP replay are separate.
      </p>
      {mutation.isPending ? (
        'Processing…'
      ) : mutation.error ? (
        <p role="alert">{mutation.error.message}</p>
      ) : mutation.isSuccess ? (
        <p role="status">Saved</p>
      ) : null}
      {page === 'sources' && (
        <>
          <div className="signalbar">
            <b>Telegram · {d.connection}</b>
            <Button onClick={() => save('/reconnect', {})}>Reconnect</Button>
          </div>
          <p>
            Authorize your account on the server. Select a group or channel to start in Alert only mode.
          </p>
          {!Object.keys(d.dialogs).length && <Empty>No accessible groups or channels discovered</Empty>}
          {Object.entries(d.dialogs).map(([key, title]) => {
            const p = d.sources[key],
              stats = d.stats[key]
            return (
              <div className="panel" key={key}>
                <h3>
                  {title} · {key}
                </h3>
                {stats && (
                  <p>
                    {stats.count} messages · {stats.signals} signals · {stamp(stats.last)} IST ·{' '}
                    {stats.text}
                  </p>
                )}
                <div className="signalbar">
                  {p ? (
                    <>
                      <span>
                        {p.mode} · {p.state}
                      </span>
                      {['Enabled', 'Paused', 'Disabled', 'Removed'].map((s) => (
                        <Button
                          key={s}
                          disabled={s === p.state}
                          variant="outline"
                          onClick={() =>
                            save('/source/' + key, { mode: p.mode, rules: p.rules, state: s })
                          }
                        >
                          {s === 'Removed' ? 'Remove' : s}
                        </Button>
                      ))}
                    </>
                  ) : (
                    <Button onClick={() => save('/source/' + key, {})}>Monitor</Button>
                  )}
                </div>
              </div>
            )
          })}
        </>
      )}
      {['rules', 'execution'].includes(page) && (
        <>
          <label>
            Apply to
            <select value={id} onChange={(e) => choose(e.target.value)}>
              {Object.keys(d.sources).map((x) => (
                <option key={x} value={x}>
                  {d.dialogs[x] || x}
                </option>
              ))}
            </select>
          </label>
          <Editor key={id} id={id} data={d} save={save} rules={page === 'rules'} />
        </>
      )}
      {['live', 'journal'].includes(page) && (
        <>
          <Feed data={d} save={save} journal={page === 'journal'} />
          <h3>FYERS · Simulated positions</h3>
          {!d.positions.length && <Empty>No open positions</Empty>}
          {d.positions.map((p) => (
            <div className="panel" key={p.symbol}>
              {p.symbol} · {p.qty} shares × {money(p.entry)} · Stop {money(p.stop)} · Target{' '}
              {money(p.target)}
            </div>
          ))}
        </>
      )}
      {page === 'performance' && (
        <>
          <p>
            Observed counts use same-day FYERS samples. Other outcomes use closed paper positions ·
            Realized drawdown in ₹ · Historical simulations do not guarantee future returns.
          </p>
          {!metrics.length ? (
            <Empty>Waiting for signals</Empty>
          ) : (
            <>
              <div className="panel">
                <table>
                  <thead>
                    <tr>
                      <th>Source</th>
                      {metrics.map((m) => (
                        <th key={m}>{m}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(d.analytics).map(([k, v]) => (
                      <tr key={k}>
                        <td>{d.dialogs[k] || k}</td>
                        {metrics.map((m) => (
                          <td key={m}>{v[m] ?? '—'}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>Qualification rate</h3>
              {Object.entries(d.analytics).map(([k, v]) => (
                <label key={k}>
                  {d.dialogs[k] || k}
                  <progress max={v.total || 1} value={v.qualified || 0} />
                  {v.qualified} / {v.total}
                </label>
              ))}
            </>
          )}
        </>
      )}
      {page === 'alerts' && (
        <>
          <div className="rulegrid">
            {d.options.map((x) => (
              <label key={x}>
                <input
                  type="checkbox"
                  disabled={mutation.isPending}
                  checked={d.events.includes(x)}
                  onChange={(e) =>
                    save(
                      '/events',
                      e.target.checked ? [...d.events, x] : d.events.filter((y) => y !== x),
                    )
                  }
                />
                {x}
              </label>
            ))}
          </div>
          <h3>Delivery history</h3>
          <Button onClick={() => save('/read', {})}>Mark all read</Button>
          {!d.outbox.length && <Empty>No alerts yet</Empty>}
          {d.outbox.map((x) => (
            <div key={x.id}>
              {x.read ? '' : '● '}
              {x.severity} · {stamp(x.time)} · {x.message} · {x.status} ({x.attempts})
            </div>
          ))}
          <details>
            <summary>Recent activity</summary>
            {d.audit.map((a, i) => (
              <p key={i}>
                {stamp(a.time)} · {a.message}
              </p>
            ))}
          </details>
        </>
      )}
    </section>
  )
}
