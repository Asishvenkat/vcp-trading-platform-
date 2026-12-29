import { type ReactNode, useId } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { ArrowDownRight, ArrowUpRight, Inbox, X } from 'lucide-react'
import type { Snapshot } from './types'
export { Button } from './components/ui/button'

export type Navigate = (page: string, symbol?: string) => void
export interface Props {
  data: Snapshot
  navigate: Navigate
  trade: (symbol: string, side?: 'BUY' | 'SELL') => void
  mutate: (path: string, body?: unknown, message?: string) => Promise<boolean>
  busy: boolean
}
export const num = (n: number, d = 2) =>
  n.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d })
export const money = (n: number, d = 2) => (n < 0 ? '−' : '') + '₹' + num(Math.abs(n), d)
export const signed = (n: number, d = 2) => (n > 0 ? '+' : '') + money(n, d)
export const pct = (n: number) => (n > 0 ? '+' : '') + num(n) + '%'
export const color = (n: number) => (n > 0 ? 'positive' : n < 0 ? 'negative' : 'muted')
export const day = (s: string, year = false) =>
  new Date(s.slice(0, 10) + 'T12:00').toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: year ? 'numeric' : undefined,
  })
export const clock = (s: string) => s.slice(11, 16)
export const stamp = (s: string) => day(s) + ' ' + clock(s)
export function Delta({ value }: { value: number }) {
  return (
    <span className={'delta ' + color(value)}>
      {value < 0 ? <ArrowDownRight /> : <ArrowUpRight />}
      {num(Math.abs(value))}%
    </span>
  )
}
export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <Inbox size={23} />
      {children}
    </div>
  )
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string
  children: ReactNode
  onClose: () => void
  wide?: boolean
}) {
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v) onClose()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className={'modal panel ' + (wide ? 'wide' : '')} aria-describedby={undefined}>
          <div className="row spaced">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className="btn icon ghost" aria-label="Close">
              <X />
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
export function Spark({
  points,
  stroke,
  fill = true,
}: {
  points: number[]
  stroke?: string
  fill?: boolean
}) {
  const id = useId().replace(/:/g, '')
  if (points.length < 2) return null
  const hi = Math.max(...points),
    lo = Math.min(...points)
  const path = points
    .map(
      (v, i) =>
        (i ? 'L' : 'M') +
        ((100 * i) / (points.length - 1)).toFixed(1) +
        ' ' +
        (30 - (27 * (v - lo)) / (hi - lo || 1)).toFixed(1),
    )
    .join(' ')
  const ink = stroke ?? (points.at(-1)! >= points[0] ? 'var(--green)' : 'var(--red)')
  return (
    <svg className="spark" viewBox="0 0 100 34" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={ink} stopOpacity={0.24} />
          <stop offset="100%" stopColor={ink} stopOpacity={0} />
        </linearGradient>
      </defs>
      {fill && <path d={path + 'L100 34H0Z'} fill={'url(#' + id + ')'} />}
      <path
        d={path}
        stroke={ink}
        vectorEffect="non-scaling-stroke"
        strokeWidth={1.7}
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
const colors: Record<string, string> = {
  RELIANCE: '#225ac5',
  TCS: '#675ada',
  HDFCBANK: '#185db0',
  INFY: '#0085be',
  TATAMOTORS: '#2473ae',
  LT: '#2871aa',
  ITC: '#3365b7',
  SBIN: '#09a3da',
  MARUTI: '#265ab8',
  AXISBANK: '#ad2661',
  WIPRO: '#7358bd',
  TITAN: '#097e89',
  ICICIBANK: '#ce5d20',
  KOTAKBANK: '#bb283a',
  SUNPHARMA: '#ec8530',
}
export function Badge({ symbol }: { symbol: string }) {
  const shade =
    colors[symbol] ?? ['#2b738c', '#2f5eac', '#784aa6', '#a45528', '#9b4057'][symbol.charCodeAt(0) % 5]
  return (
    <span className="symbol-badge" style={{ background: shade }}>
      {symbol === 'HDFCBANK' ? (
        <svg width="19" viewBox="0 0 20 20">
          <path fill="white" d="M1 1h18v18H1z" />
          <path stroke="#cb2545" strokeWidth="3" fill="none" d="M3 3h14v14H3z" />
          <path fill="#115694" d="M7 7h6v6H7z" />
        </svg>
      ) : symbol === 'SBIN' ? (
        <svg viewBox="0 0 20 20" width="21">
          <circle cx="10" cy="10" r="9" fill="white" />
          <circle cx="10" cy="10" r="3" fill={shade} />
          <path d="M10 10V20" stroke={shade} strokeWidth="2" />
        </svg>
      ) : symbol === 'INFY' ? (
        'Infy'
      ) : symbol === 'TCS' ? (
        'tcs'
      ) : symbol === 'RELIANCE' ? (
        <svg viewBox="0 0 20 20" width="22">
          <path
            fill="#ffda85"
            d="M10 1c5 5 9 7 9 12a9 8 0 0 1-18 0C1 8 8 5 10 1m-1 6c-1 3-5 4-5 7a5 4 0 1 0 10-1c0-2-4-4-5-6"
          />
        </svg>
      ) : (
        symbol.slice(0, 2)
      )}
    </span>
  )
}
