import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ChevronRight, Database, ScanLine, Upload } from 'lucide-react'
import { api, post } from '../api'
import { Modal } from '../ui'
import type { Snapshot, Stock } from '../types'
import { Pager, rupees, SearchStock, Stage } from './Shared'
import type { Candle } from './series'
import { signalClock } from './stocks'

type Interval = '1d' | '5m'
type Instrument = {
  symbol: string; name: string; sector: string
  actions: Record<string, { price: number; volume: number }>
  intervals: Partial<Record<Interval, { count: number; latest: string }>>
}
type ImportReport = { accepted: number; duplicates: number; skipped: number }
type Quality = {
  start: string; end: string; latest: string | null; expected_latest: string | null
  expected: number; observed: number; missing_count: number; missing: string[]; stale: boolean
}
type Result = Pick<Stock, 'symbol'|'status'|'score'|'pivot'|'price'|'reasons'|'rs'> & { time: string }
type Rules = Snapshot['config']['scanner']

const inventoryKey = ['catalog']
const pageSize = 10
const examples = {
  universe: 'symbol,name,sector\nEXAMPLE,Example Ltd,Technology',
  '1d': 'symbol,time,open,high,low,close,volume\nEXAMPLE,2025-11-03,98,101,97,100,1200000\nEXAMPLE,2025-11-04,100,102,99,101,1350000',
  '5m': 'symbol,time,open,high,low,close,volume\nEXAMPLE,2025-11-04T09:20,100,101,99,100.5,23000\nEXAMPLE,2025-11-04T09:25,100.5,101,100,100.8,14000',
}

async function getInventory(signal: AbortSignal) {
  const records: Instrument[] = []
  for (;;) {
    const page = await api<{ items: Instrument[]; total: number }>(
      '/catalog?offset=' + records.length + '&limit=500', { signal },
    )
    records.push(...page.items)
    if (records.length >= page.total || !page.items.length) return records
  }
}

function UploadForm({ onImported }: { onImported: () => void }) {
  const client = useQueryClient()
  const [kind, setKind] = useState<Interval | 'universe'>('universe')
  const [csv, setCsv] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const upload = useMutation({
    mutationFn: async () => {
      const path = kind === 'universe' ? '/catalog/universe' : '/catalog/candles?interval=' + kind
      const body = file || csv
      if ((file || new Blob([csv])).size > 8 * 1024 * 1024) throw Error('CSV exceeds 8 MiB')
      return api<ImportReport>(path, { method: 'POST', body, headers: { 'Content-Type': 'text/csv' } })
    },
    onSuccess: () => client.invalidateQueries({ queryKey: inventoryKey }),
  })
  function edit(text: string) {
    upload.reset()
    setCsv(text)
    setFile(null)
    if (fileInput.current) fileInput.current.value = ''
  }
  return <form onSubmit={event => { event.preventDefault(); upload.mutate() }}>
    <fieldset disabled={upload.isPending}>
      <div className="mk-flex">
        <label>Dataset
          <select value={kind} onChange={e => { edit(''); setKind(e.target.value as typeof kind) }}>
            <option value="universe">NSE universe</option>
            <option value="1d">Daily candles</option>
            <option value="5m">5-minute candles</option>
          </select>
        </label>
        <label className="mk-fill">Upload UTF-8 CSV
          <input type="file" accept=".csv,text/csv" ref={fileInput} onChange={e => {
            upload.reset()
            setCsv('')
            setFile(e.target.files?.[0] ?? null)
          }}/>
        </label>
      </div>
      <p>{kind === 'universe' ? 'Import stocks first. An NSE equity list with SYMBOL, NAME OF COMPANY and SERIES also works.'
        : 'Use completed candles for imported symbols. ' + (kind === '1d' ? 'Date format YYYY-MM-DD.' : 'Use the five-minute close time in IST, e.g. 2025-11-04T09:20.')}</p>
      <label>Or paste CSV
        <textarea rows={5} spellCheck={false} placeholder={examples[kind]} value={csv} onChange={e => edit(e.target.value)}/>
      </label>
      <div className="mk-flex">
        <button type="button" className="mk-link" onClick={() => edit(examples[kind])}>Load example</button>
        <span className="mk-fill"/>
        <span className="muted">8 MiB · 50,000 rows max</span>
        <button className="btn primary" disabled={!file && !csv.trim()}><Upload size={15}/>{upload.isPending ? 'Importing…' : 'Import CSV'}</button>
      </div>
      <p>Matching symbols or candle timestamps are updated on import.</p>
    </fieldset>
    {upload.error && <p role="alert">{upload.error.message}</p>}
    {upload.data && <div className="mk-flex">
      <span className="positive" role="status">{upload.data.accepted} accepted · {upload.data.duplicates} duplicates · {upload.data.skipped} skipped</span>
      <button className="mk-link" type="button" onClick={onImported}>View instruments <ChevronRight size={14}/></button>
    </div>}
  </form>
}

function Adjust({ item, onAdjusted }: { item: Instrument; onAdjusted: () => void }) {
  const client = useQueryClient()
  const [date, setDate] = useState('')
  const [price, setPrice] = useState('1')
  const [volume, setVolume] = useState('1')
  const save = useMutation({
    mutationFn: () => post('/catalog/adjust', {
      symbol: item.symbol, ex_date: date, price_factor: Number(price), volume_factor: Number(volume),
    }),
    onSuccess: () => {
      onAdjusted()
      return client.invalidateQueries({ queryKey: inventoryKey })
    },
  })
  function load(d: string) {
    save.reset()
    setDate(d)
    setPrice(String(item.actions[d]?.price ?? 1))
    setVolume(String(item.actions[d]?.volume ?? 1))
  }
  return <details>
    <summary>Corporate actions ({Object.keys(item.actions).length})</summary>
    <div className="mk-flex">
      {Object.entries(item.actions).map(([key, action]) =>
        <button key={key} className="btn small" onClick={() => load(key)}>
          {key} · Price ×{action.price} · Volume ×{action.volume}
        </button>
      )}
    </div>
    <p>Apply factors to prices and volume before the ex-date. For a 2-for-1 split use 0.5 and 2. Set both to 1 to remove an action. Raw data stays intact.</p>
    <form onSubmit={event => { event.preventDefault(); save.mutate() }}>
      <fieldset disabled={save.isPending}>
        <div className="mk-flex">
          <label>Ex-date<input type="date" required value={date} onChange={e => load(e.target.value)}/></label>
          <label>Price factor<input type="number" required step="any" min=".0001" max="10000" value={price}
            onChange={e => { save.reset(); setPrice(e.target.value) }}/></label>
          <label>Volume factor<input type="number" required step="any" min=".0001" max="10000" value={volume}
            onChange={e => { save.reset(); setVolume(e.target.value) }}/></label>
          <button className="btn" disabled={Number(price) === 1 && Number(volume) === 1 && !item.actions[date]}>
            {save.isPending ? 'Saving…' : item.actions[date] && Number(price) === 1 && Number(volume) === 1 ? 'Remove action' : 'Save action'}
          </button>
        </div>
      </fieldset>
    </form>
    {save.error && <p role="alert">{save.error.message}</p>}
    {save.isSuccess && <p className="positive" role="status">Adjustment updated.</p>}
  </details>
}

function Inspect({ item, close, onAdjusted }: { item: Instrument; close: () => void; onAdjusted: () => void }) {
  const [interval, setResolution] = useState<Interval>(item.intervals['1d'] || !item.intervals['5m'] ? '1d' : '5m')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [raw, setRaw] = useState(false)
  const prefix = '/catalog/' + encodeURIComponent(item.symbol)
  const params = '?interval=' + interval + (start ? '&start=' + start : '') + (end ? '&end=' + end : '')
  const quality = useQuery({
    queryKey: [...inventoryKey, item.symbol, 'quality', params],
    queryFn: ({ signal }) => api<Quality>(prefix + '/quality' + params, { signal }), retry: false,
  })
  const bars = useQuery({
    queryKey: [...inventoryKey, item.symbol, 'bars', params, raw],
    queryFn: ({ signal }) => api<Candle[]>(prefix + '/candles' + params + '&limit=20&raw=' + raw, { signal }),
    retry: false,
  })
  const q = quality.data
  return <>
    <div className="mk-flex">
      <button className="btn icon" aria-label="Back to list" onClick={close}><ArrowLeft size={16}/></button>
      <h3>{item.symbol} <small>{item.name}</small></h3>
    </div>
    <div className="mk-flex">
      <label>Interval
        <select value={interval} onChange={e => setResolution(e.target.value as Interval)}>
          <option value="1d">Daily</option><option value="5m">5-minute</option>
        </select>
      </label>
      <label>Start date<input type="date" value={start} onChange={e => setStart(e.target.value)}/></label>
      <label>End date<input type="date" value={end} onChange={e => setEnd(e.target.value)}/></label>
      <button className="btn" onClick={() => { setStart(''); setEnd('') }}>Last 30 days</button>
    </div>
    {quality.isPending && <p role="status">Checking coverage…</p>}
    {quality.error && <p role="alert">{quality.error.message}</p>}
    {q && <div className="mk-quality">
      <p>{q.start} → {q.end} · {q.observed} of {q.expected} completed candles · <b className={q.stale ? 'negative' : 'positive'}>
        {q.stale ? 'Stale' : q.expected ? 'Up to date' : 'No sessions'}
      </b></p>
      <p>Latest {q.latest || '—'} · Expected {q.expected_latest || '—'}</p>
      {q.missing_count > 0 && <details>
        <summary>{q.missing_count} missing candles{q.missing_count > q.missing.length && ' · first 100 shown'}</summary>
        <p>{q.missing.join(', ')}</p>
      </details>}
    </div>}
    <Adjust item={item} onAdjusted={onAdjusted}/>
    <div className="mk-flex">
      <h3>Recent candles <small>{start ? 'Last 20 in range' : 'Last 20 available'}</small></h3>
      <div className="mk-fill"/>
      <div className="mk-tabs">
        <button aria-pressed={!raw} onClick={() => setRaw(false)}>Adjusted</button>
        <button aria-pressed={raw} onClick={() => setRaw(true)}>Raw</button>
      </div>
    </div>
    {bars.isPending && <p>Loading candles…</p>}
    {bars.error && <p role="alert">{bars.error.message}</p>}
    {bars.data && (bars.data.length ? <div className="mk-table-wrap">
      <table aria-label="Imported candles" className="mk-table">
        <thead><tr><th>Time (IST)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead>
        <tbody>{[...bars.data].reverse().map(c => <tr key={c.time}>
          <td>{c.time.replace('T', ' ')}</td>
          {[c.open, c.high, c.low, c.close].map((v, i) => <td key={i}>{v.toFixed(2)}</td>)}
          <td>{c.volume.toLocaleString('en-IN')}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>No candles for these dates. Check the latest available date in the instrument list.</p>)}
  </>
}

function List({ items, rules }: { items: Instrument[]; rules?: Rules }) {
  const [search, setSearch] = useState('')
  const [index, setIndex] = useState(0)
  const [symbol, setSymbol] = useState('')
  const [cutoff, setCutoff] = useState('')
  const scan = useMutation({
    mutationFn: () => post<Result[]>('/catalog/scan' + (cutoff ? '?as_of=' + cutoff : ''), rules),
  })
  const selected = items.find(i => i.symbol === symbol)
  const records = new Map(items.map(i => [i.symbol, i]))
  const source = rules ? scan.data ?? [] : items
  const filtered = source.filter(r => (r.symbol + ' ' + (records.get(r.symbol)?.name ?? '')).toLowerCase().includes(search.trim().toLowerCase()))
  const visible = filtered.slice(index * pageSize, (index + 1) * pageSize)
  if (selected) return <Inspect item={selected} onAdjusted={scan.reset} close={() => setSymbol('')}/>
  if (!items.length) return <p>Start by importing an NSE universe CSV.</p>
  return <>
    {rules && <>
      <p>Use saved VCP rules on adjusted daily candles up to the chosen date. Leave blank to include the latest completed session.</p>
      <div className="mk-flex">
        <label>As of<input type="date" value={cutoff} disabled={scan.isPending} onChange={e => { scan.reset(); setCutoff(e.target.value) }}/></label>
        <button className="btn primary" disabled={scan.isPending} onClick={() => { setIndex(0); scan.mutate() }}>
          <ScanLine size={16}/>{scan.isPending ? 'Scanning…' : 'Scan catalog'}
        </button>
      </div>
      {scan.error && <p role="alert">{scan.error.message}</p>}
    </>}
    {source.length > 0 && <>
      <div className="mk-flex">
        <SearchStock term={search} change={text => { setSearch(text); setIndex(0) }}/>
        <span className="mk-fill"/>
        <Pager index={index} size={pageSize} total={filtered.length} onChange={setIndex}/>
      </div>
      {!visible.length && <p>No matching instruments.</p>}
      {visible.map(row => <button key={row.symbol} className="mk-imported" onClick={() => setSymbol(row.symbol)}>
        <span><b>{row.symbol}</b><small>{records.get(row.symbol)?.name}</small></span>
        {'score' in row ? <div>
          <div className="mk-flex"><Stage status={row.status}/><b>{row.score}/100</b> RS {row.rs} · {rupees(row.price)} · Pivot {rupees(row.pivot)}</div>
          <small>{row.time} {row.reasons.join(' · ')}</small>
        </div> : <div>
          {(['1d', '5m'] as const).map(i => {
            const info = row.intervals[i]
            return <p key={i}>{i} · {info ? info.count + ' candles · ' + info.latest.slice(0, 10) + (i === '5m' ? ' ' + signalClock(info.latest) : '') : 'No data'}</p>
          })}
        </div>}
        <ChevronRight size={15}/>
      </button>)}
    </>}
  </>
}

function CatalogDialog({ rules }: { rules: Rules }) {
  const [tab, setTab] = useState('Import')
  const inventory = useQuery({ queryKey: inventoryKey, queryFn: ({ signal }) => getInventory(signal) })
  return <div className="mk mk-catalog">
    <p>Imported NSE data is for research only. The demo replay and paper portfolio stay separate.</p>
    <div className="mk-tabs" role="group" aria-label="Catalog tools">
      {['Import', 'Instruments', 'VCP scan'].map(t =>
        <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>
          {t}{t === 'Instruments' && inventory.data && ' (' + inventory.data.length + ')'}
        </button>)}
    </div>
    {tab === 'Import' ? <UploadForm onImported={() => setTab('Instruments')}/>
      : inventory.isPending ? <p>Loading instruments…</p>
        : inventory.isError ? <p role="alert">{inventory.error.message} <button className="mk-link" onClick={() => inventory.refetch()}>Retry</button></p>
          : <List key={tab} items={inventory.data} rules={tab === 'VCP scan' ? rules : undefined}/>}
  </div>
}

export function Catalog({ rules }: { rules: Rules }) {
  const [open, setOpen] = useState(false)
  return <>
    <button className="btn" onClick={() => setOpen(true)}><Database size={15}/>Data catalog</button>
    {open && <Modal wide title="Data catalog" onClose={() => setOpen(false)}><CatalogDialog rules={rules}/></Modal>}
  </>
}
