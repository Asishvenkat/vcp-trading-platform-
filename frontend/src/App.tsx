import Reports, { Status } from './Reports'
import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import {
  Activity,
  AlarmClock,
  ArrowLeftRight,
  Bell,
  BookOpen,
  BriefcaseBusiness,
  CalendarDays,
  ChartCandlestick,
  ChartNoAxesCombined,
  Check,
  ChevronRight,
  CircleAlert,
  CircleHelp,
  ClipboardList,
  FlaskConical,
  Gauge,
  GitCompare,
  LayoutDashboard,
  ListFilter,
  Loader2,
  LogOut,
  Menu,
  Moon,
  PanelLeft,
  Pause,
  Play,
  Plug,
  Plus,
  Radio,
  RotateCcw,
  Search,
  Settings2,
  ShieldCheck,
  SkipForward,
  Star,
  Sun,
  Wallet,
  X,
  Zap,
} from 'lucide-react'
import { feedLabels } from './feed'
import type { Snapshot } from './types'
import { api, post } from './api'
import { Badge, Button, day, Modal, money, type Props, type Navigate } from './ui'
import Overview from './Overview'
import Trading, { OrderTicket } from './Trading'
import Settings from './Settings'

const Architecture = lazy(() => import('./Architecture'))
const Lab = lazy(() => import('./Lab'))
const Intelligence = lazy(() => import('./Intelligence'))
const intelligencePages = ['sources', 'live', 'rules', 'performance', 'execution', 'alerts', 'journal']
const Markets = lazy(() => import('./markets'))
const Research = lazy(() => import('./Research'))
const pages: Record<string, [string, typeof Star]> = {
  architecture: ['Architecture', BookOpen],
  reports: ['Reports and health', Activity],
  lab: ['Research Studio', FlaskConical],
  sources: ['Telegram Sources', Radio],
  live: ['Live Signals', Zap],
  rules: ['Signal Rules', ListFilter],
  performance: ['Source Analytics', ChartNoAxesCombined],
  execution: ['Execution Settings', ShieldCheck],
  alerts: ['Alerts', Bell],
  journal: ['Trading Journal', BookOpen],
  replay: ['Market Replay', Play],
  charts: ['Market Charts', ChartCandlestick],
  dashboard: ['Dashboard', LayoutDashboard],
  market: ['Market overview', ChartCandlestick],
  scanner: ['VCP scanner', ListFilter],
  watchlist: ['Watchlist', Star],
  monitor: ['Live monitor', Radio],
  signals: ['Breakout signals', Zap],
  paper: ['Paper trading', Wallet],
  orders: ['Orders', ClipboardList],
  positions: ['Positions', BriefcaseBusiness],
  holdings: ['Holdings', BookOpen],
  history: ['Trade history', ArrowLeftRight],
  strategy: ['Strategy', Settings2],
  risk: ['Risk management', ShieldCheck],
  backtest: ['Backtesting', FlaskConical],
  comparison: ['Strategy comparison', GitCompare],
  analytics: ['Analytics', ChartNoAxesCombined],
  broker: ['Broker settings', Plug],
  logs: ['System logs', Activity],
  notifications: ['Notifications', Bell],
  schedule: ['Schedule', AlarmClock],
  analysis: ['Stock analysis', Gauge],
}
const groups: [string, string[]][] = [
  ['Overview', ['dashboard', 'market', 'scanner', 'watchlist', 'monitor', 'signals', 'charts']],
  ['Signal Intelligence', ['sources', 'live', 'rules', 'performance']],
  ['Trading and Research', ['paper', 'orders', 'positions', 'history', 'journal', 'replay']],
  ['Strategy', ['lab', 'strategy', 'backtest', 'analytics', 'risk']],
  ['Configuration', ['execution', 'alerts', 'reports', 'architecture', 'broker']],
]
const marketPages = ['market', 'scanner', 'watchlist', 'monitor', 'signals', 'analysis']
const tradingPages = ['orders', 'positions', 'holdings', 'paper', 'history']
const researchPages = ['backtest', 'comparison', 'analytics']
const readPath = () => {
  const [p, s] = location.hash.replace(/^#\/?/, '').split('/')
  return {
    page: Object.hasOwn(pages, p) ? p : 'dashboard',
    symbol: s?.replace(/%26/gi, '&') || '',
  }
}
const useUI = create<{
  light: boolean
  collapsed: boolean
  menu: boolean
  toast: string
  error: boolean
}>(() => ({
  light: localStorage.theme === 'light',
  collapsed: false,
  menu: false,
  toast: '',
  error: false,
}))
let toastTimer = 0
export function toast(message: string, error = false) {
  useUI.setState({ toast: message, error })
  clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => useUI.setState({ toast: '' }), 4500)
}
function Login({ demo, onLogin }: { demo: boolean; onLogin: () => void }) {
  const [message, setMessage] = useState(''),
    [pending, setPending] = useState(false)
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPending(true)
    try {
      await post('/auth/login', { ...Object.fromEntries(new FormData(event.currentTarget)), demo })
      onLogin()
    } catch (e) {
      setMessage((e as Error).message)
    } finally {
      setPending(false)
    }
  }
  return (
    <main className="center-page">
      <form className="panel login" onSubmit={signIn}>
        <div className="brand">
          <img src="/mark.svg" alt="" />
          PivotFlow
        </div>
        <h1>{demo ? 'Paper trading desk' : 'Welcome back'}</h1>
        <p className="muted">
          {demo
            ? 'Explore VCP setups on a simulated NSE session. All trades use virtual capital.'
            : 'Sign in to your paper trading account.'}
        </p>
        {!demo && (
          <>
            <label>
              Username
              <input name="username" autoComplete="username" required />
            </label>
            <label>
              Password
              <input type="password" name="password" autoComplete="current-password" required />
            </label>
          </>
        )}
        {message && (
          <p role="alert" className="negative">
            {message}
          </p>
        )}
        <Button disabled={pending}>
          {demo ? 'Open demo' : 'Sign in'} <ChevronRight />
        </Button>
      </form>
    </main>
  )
}
function Loading() {
  return (
    <div className="empty">
      <Loader2 className="animate-spin" />
      Loading desk…
    </div>
  )
}
function Retry({ message }: { message: string }) {
  return (
    <div className="empty">
      <CircleAlert />
      {message}
      <Button variant="outline" onClick={() => location.reload()}>
        Try again
      </Button>
    </div>
  )
}

export default function App() {
  const client = useQueryClient()
  const { light } = useUI()
  useEffect(() => {
    document.documentElement.dataset.theme = light ? 'light' : 'dark'
    localStorage.theme = light ? 'light' : 'dark'
  }, [light])
  const auth = useQuery({
    queryKey: ['auth'],
    queryFn: async () => {
      const status = await api<{ authenticated: boolean; demo: boolean }>('/auth')
      if (status.demo && !status.authenticated && !localStorage.signedOut) {
        await post('/auth/login', { demo: true })
        status.authenticated = true
      }
      return status
    },
    staleTime: Infinity,
    retry: false,
  })
  useEffect(() => {
    const end = () => {
      localStorage.signedOut = '1'
      client.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth' })
      void client.invalidateQueries({ queryKey: ['auth'] })
    }
    window.addEventListener('signed-out', end)
    return () => window.removeEventListener('signed-out', end)
  }, [client])
  if (auth.isPending) return <Loading />
  if (auth.isError) return <Retry message={auth.error.message} />
  if (!auth.data.authenticated)
    return (
      <Login
        demo={auth.data.demo}
        onLogin={() => {
          delete localStorage.signedOut
          void auth.refetch()
        }}
      />
    )
  return (
    <Desk
      logout={async () => {
        await post('/auth/logout')
        localStorage.signedOut = '1'
        client.removeQueries({ predicate: (q) => q.queryKey[0] !== 'auth' })
        location.hash = ''
        void auth.refetch()
      }}
    />
  )
}
function SearchStocks({ data, go }: { data: Snapshot; go: Navigate }) {
  const [filter, setFilter] = useState('')
  const matches = data.stocks
    .filter((s) => (s.symbol + ' ' + s.name).toLowerCase().includes(filter.toLowerCase()))
    .slice(0, 7)
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (matches.length) go('analysis', matches[0].symbol)
        }}
      >
        <input
          aria-label="Search stocks"
          placeholder="Search by symbol or company"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </form>
      <div className="matches">
        {matches.length ? (
          matches.map((s) => (
            <button className="list-row" key={s.symbol} onClick={() => go('analysis', s.symbol)}>
              <Badge symbol={s.symbol} />
              <b>{s.symbol}</b>
              <small className="muted">{s.name}</small>
              <span>{money(s.price)}</span>
            </button>
          ))
        ) : (
          <p className="muted">No matching stock.</p>
        )}
      </div>
    </>
  )
}
function Replay({ data, mutate, busy, navigate, reset }: Props & { reset: () => void }) {
  const ended = data.cursor === data.length
  return (
    <div className="replay">
      <span className="replay-clock">
        <CalendarDays size={15} />
        {day(data.date, true)} <b>{data.time} IST</b>
      </span>
      {data.mode === 'live' ? (
        <button className="link" onClick={() => navigate('broker')}>
          Feed settings
        </button>
      ) : (
        <div className="controller">
          <button
            className="play"
            disabled={busy}
            title={ended ? 'Restart session' : data.playing ? 'Pause replay' : 'Play replay'}
            aria-label={ended ? 'Restart session' : data.playing ? 'Pause replay' : 'Play replay'}
            onClick={() =>
              ended ? reset() : mutate('/replay', { action: data.playing ? 'pause' : 'play' })
            }
          >
            {ended ? (
              <RotateCcw />
            ) : data.playing ? (
              <Pause fill="currentColor" />
            ) : (
              <Play fill="currentColor" />
            )}
          </button>
          <span className="replay-label">
            {ended ? 'Complete' : data.playing ? 'Playing' : 'Replay'}
          </span>
          <select
            aria-label="Replay speed"
            value={data.speed}
            title="Five-minute candles per second"
            onChange={(e) => mutate('/replay', { action: 'speed', speed: Number(e.target.value) })}
          >
            {[1, 2, 5, 10].map((n) => (
              <option key={n} value={n}>
                {n}×
              </option>
            ))}
          </select>
          <button
            title="Step five minutes"
            aria-label="Step five minutes"
            disabled={ended || busy}
            onClick={() => mutate('/replay', { action: 'step' })}
          >
            <SkipForward />
          </button>
          <button title="Reset session" aria-label="Reset session" onClick={reset}>
            <RotateCcw />
          </button>
        </div>
      )}
    </div>
  )
}
function Desk({ logout }: { logout: () => void }) {
  const client = useQueryClient()
  const [{ page, symbol: requestedSymbol }, setPath] = useState(readPath)
  const [dialog, setDialog] = useState('')
  const [stock, setStock] = useState('')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [busy, setBusy] = useState(false)
  const { light, collapsed, menu, toast: message, error } = useUI()
  const [online, setOnline] = useState(false)
  const ref = useRef<HTMLElement>(null)
  const state = useQuery({
    queryKey: ['desk'],
    queryFn: ({ signal }) => api<Snapshot>('/state', { signal }),
    refetchInterval: online ? 30000 : 2500,
  })
  useEffect(() => {
    const refresh = () => {
      setPath(readPath())
      setDialog('')
      useUI.setState({ menu: false })
      window.scrollTo(0, 0)
      ref.current?.focus({ preventScroll: true })
    }
    const keys = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setDialog('search')
      }
      if (e.key === 'Escape') useUI.setState({ menu: false })
    }
    window.addEventListener('hashchange', refresh)
    window.addEventListener('keydown', keys)
    return () => {
      window.removeEventListener('hashchange', refresh)
      window.removeEventListener('keydown', keys)
    }
  }, [])
  useEffect(() => {
    let closed = false,
      timer = 0,
      socket: WebSocket
    function connect() {
      socket = new WebSocket(
        (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/stream',
      )
      socket.onopen = () => setOnline(true)
      socket.onmessage = (e) => {
        const rev = JSON.parse(e.data).revision
        const prev = client.getQueryData<Snapshot>(['desk'])
        if (prev && prev.revision !== rev) void client.invalidateQueries({ queryKey: ['desk'] })
      }
      socket.onclose = (e) => {
        setOnline(false)
        if (!closed && e.code !== 1008) timer = window.setTimeout(connect, 2200)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(timer)
      socket.close()
    }
  }, [client])
  const navigate: Navigate = (p, s) => {
    location.hash = p + (s ? '/' + s : '')
    setDialog('')
    useUI.setState({ menu: false })
  }
  const trade: Props['trade'] = (s, action = 'BUY') => {
    setStock(s)
    setSide(action)
    setDialog('trade')
  }
  const mutate: Props['mutate'] = async (path, body = {}, success) => {
    setBusy(true)
    try {
      await post(path, body)
      await client.invalidateQueries({ queryKey: ['desk'] })
      if (success) toast(success)
      return true
    } catch (e) {
      toast((e as Error).message, true)
      return false
    } finally {
      setBusy(false)
    }
  }
  if (state.isPending) return <Loading />
  if (!state.data) return <Retry message={state.error?.message ?? 'Cannot load paper account'} />
  const data = state.data
  const symbol = requestedSymbol || data.stocks[0]?.symbol
  const orderSymbol = data.stocks.find((s) => s.symbol === 'INFY')?.symbol ?? data.stocks[0]?.symbol
  const props = { data, navigate, trade, mutate, busy }
  const close = () => setDialog('')
  const active =
    page === 'analysis'
      ? 'scanner'
      : page === 'holdings'
        ? 'positions'
        : page === 'comparison'
          ? 'backtest'
          : page
  const navItem = (name: string) => {
    const [title, Icon] = pages[name]
    return (
      <a
        key={name}
        href={'#' + name}
        aria-current={active === name ? 'page' : undefined}
        title={title}
        onClick={() => useUI.setState({ menu: false })}
      >
        <Icon />
        <span>{title}</span>
        {name === 'signals' && data.signals.length > 0 && <small>{data.signals.length}</small>}
      </a>
    )
  }
  return (
    <div className={'app' + (collapsed ? ' collapsed' : '') + (menu ? ' menu-open' : '')}>
      {menu && (
        <button
          className="scrim"
          aria-label="Close menu"
          onClick={() => useUI.setState({ menu: false })}
        />
      )}
      <aside className="side">
        <a className="brand" href="#dashboard">
          <img src="/mark.svg" alt="" />
          <span>PivotFlow</span>
        </a>
        <nav>
          {groups.map(([title, items]) => (
            <div className="nav-group" key={title}>
              <h3>{title}</h3>
              {items.map(navItem)}
            </div>
          ))}
        </nav>
        <div className="side-bottom">
          <button
            onClick={() => setDialog('guide')}
            title={data.mode === 'live' ? 'Feed guide' : 'Replay guide'}
          >
            <CircleHelp />
            <span>{data.mode === 'live' ? 'Feed guide' : 'Replay guide'}</span>
          </button>
          <button onClick={() => navigate('broker')} title="Settings">
            <Settings2 />
            <span>Settings</span>
          </button>
          <button className="account" onClick={() => setDialog('user')}>
            <span className="avatar">
              {data.mode === 'demo' && data.user === 'Trader'
                ? 'DT'
                : data.user.slice(0, 2).toUpperCase()}
            </span>
            <span>
              {data.mode === 'demo' && data.user === 'Trader' ? 'Demo Trader' : data.user}
              <small>Paper account</small>
            </span>
            <ChevronRight />
          </button>
        </div>
      </aside>
      <div className="body">
        <header className="topbar">
          <button
            className="btn icon ghost collapse-action"
            aria-label="Toggle sidebar"
            onClick={() => useUI.setState({ collapsed: !collapsed })}
          >
            <PanelLeft />
          </button>
          <button
            className="btn icon ghost mobile-action"
            aria-label="Open menu"
            onClick={() => useUI.setState({ menu: true })}
          >
            <Menu />
          </button>
          <button className="search" aria-label="Find a stock" onClick={() => setDialog('search')}>
            <Search />
            <span>Search stocks…</span>
            <kbd>⌘ K</kbd>
          </button>
          <div className="right-actions">
            <button
              className={'paper-mode' + (data.halted ? ' halted' : '')}
              onClick={() => navigate('paper')}
            >
              <i />
              {data.halted ? 'Entries halted' : 'Paper trading'}
            </button>
            <span className="vline" />
            <button
              className="btn icon ghost"
              title="Toggle theme"
              aria-label="Toggle theme"
              onClick={() => useUI.setState({ light: !light })}
            >
              {light ? <Moon /> : <Sun />}
            </button>
            <button
              className="btn icon ghost bell"
              title="Notifications"
              aria-label="Notifications"
              onClick={() => navigate('notifications')}
            >
              <Bell />
              {data.unread > 0 && <i />}
            </button>
            <Button
              className="order-button"
              aria-label="New order"
              disabled={!orderSymbol}
              onClick={() => trade(orderSymbol)}
            >
              <Plus /> <span>New order</span>
            </Button>
          </div>
        </header>
        <main className="content" tabIndex={-1} ref={ref}>
          <div className="page-heading">
            <div>
              {page === 'analysis' ? (
                <button className="link" onClick={() => navigate('scanner')}>
                  Stock scanner <ChevronRight /> {symbol}
                </button>
              ) : (
                <h1>{pages[page][0]}</h1>
              )}
              <span className="demo-label">
                <i className={online ? 'online' : ''} />
                {feedLabels[data.mode]}
              </span>
            </div>
            <Replay {...props} reset={() => setDialog('reset')} />
          </div>
          {page !== 'broker' && data.mode !== 'demo' && data.feed_status && (
            <p className="muted small-text" role="status">
              {data.feed_status}
            </p>
          )}
          {state.isError && (
            <p className="warning">Connection interrupted. Displaying the last snapshot.</p>
          )}
          {data.halted && (
            <p className="warning">
              Emergency halt active. New entries are blocked.{' '}
              <button className="link" onClick={() => navigate('risk')}>
                Manage risk
              </button>
            </p>
          )}
          <Suspense key={data.mode} fallback={<Loading />}>
            {page === 'dashboard' ? (
              <>
                <Status compact />
                <Intelligence page="summary" />
                <Overview {...props} />
              </>
            ) : page === 'architecture' ? (
              <Architecture />
            ) : page === 'reports' ? (
              <Reports />
            ) : page === 'lab' ? (
              <Lab />
            ) : intelligencePages.includes(page) ? (
              <Intelligence key={page} page={page} />
            ) : page === 'replay' ? (
              <Overview {...props} />
            ) : page === 'charts' ? (
              <Markets
                {...props}
                page="analysis"
                symbol={symbol}
                scan={() => mutate('/scan')}
                watch={(s) => mutate('/watch/' + encodeURIComponent(s))}
              />
            ) : marketPages.includes(page) ? (
              <Markets
                {...props}
                page={page}
                symbol={symbol}
                scan={() => mutate('/scan', {}, 'VCP scan complete')}
                watch={(s) =>
                  mutate(
                    '/watch/' + encodeURIComponent(s),
                    {},
                    data.watchlist.includes(s) ? s + ' removed' : s + ' added to watchlist',
                  )
                }
              />
            ) : tradingPages.includes(page) ? (
              <Trading {...props} page={page} />
            ) : researchPages.includes(page) ? (
              <Research key={page} {...props} page={page} />
            ) : (
              <Settings {...props} key={page} page={page} />
            )}
          </Suspense>
          <footer>PivotFlow · {feedLabels[data.mode]} · Paper fills only</footer>
        </main>
      </div>
      {dialog === 'trade' && <OrderTicket {...props} stock={stock} initialSide={side} onClose={close} />}
      {dialog === 'search' && (
        <Modal title="Find a stock" onClose={close}>
          <SearchStocks data={data} go={navigate} />
        </Modal>
      )}
      {dialog === 'user' && (
        <Modal title="Paper account" onClose={close}>
          <p>
            {data.user} · {money(data.summary.equity)} equity
          </p>
          <Button variant="outline" onClick={() => navigate('broker')}>
            Broker settings
          </Button>
          <Button onClick={logout}>
            <LogOut />
            Sign out
          </Button>
        </Modal>
      )}
      {dialog === 'guide' && data.mode !== 'demo' && (
        <Modal title="Market data" onClose={close}>
          <p>
            {data.mode === 'live'
              ? 'FYERS supplies current quotes. Paper holdings persist across sessions. Replay controls are available on historical and demo data.'
              : 'Step through this historical session in five-minute intervals. Restarting the replay creates a fresh paper account.'}
          </p>
          <p>Orders stay in the simulator. Switch data feeds in broker settings.</p>
          <Button onClick={() => navigate('broker')}>Broker settings</Button>
        </Modal>
      )}
      {dialog === 'guide' && data.mode === 'demo' && (
        <Modal title="Replay guide" onClose={close}>
          <p>
            Replay 12 June 2026 on synthetic NSE prices. Each step represents five minutes. The speed
            controls how many steps play per second.
          </p>
          <p>
            Start with an empty account to see the whole session. Run the scanner and inspect RELIANCE.
            With default settings, auto trading enters on volume, takes partial profits and tracks a
            target. Watch HDFCBANK for a failed breakout.
          </p>
          <p className="muted">
            The sample portfolio includes example rotation trades and begins at 10:15 IST. New orders use
            simulated prices, slippage and expenses.
          </p>
          <Button onClick={() => setDialog('reset')}>Choose starting point</Button>
        </Modal>
      )}
      {dialog === 'reset' && data.mode !== 'live' && (
        <Modal title="Reset paper session?" onClose={close}>
          <p>
            This replaces the current paper ledger, positions, trade notes and alerts. Your watchlist and
            halt setting are preserved.
          </p>
          <Button
            onClick={async () => {
              if (await mutate('/replay', { action: 'empty' }, 'Replay reset to 09:15')) close()
            }}
          >
            Empty account · 09:15
          </Button>
          {data.mode === 'demo' && (
            <Button
              variant="outline"
              onClick={async () => {
                if (await mutate('/replay', { action: 'sample' }, 'Sample restored')) close()
              }}
            >
              Restore sample and defaults · 10:15
            </Button>
          )}
        </Modal>
      )}
      {message && (
        <div role="status" className={'toast panel ' + (error ? 'negative' : '')}>
          {error ? <CircleAlert /> : <Check className="positive" />}
          {message}
          <button onClick={() => useUI.setState({ toast: '' })} aria-label="Dismiss">
            <X />
          </button>
        </div>
      )}
    </div>
  )
}
