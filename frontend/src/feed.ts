import type { Snapshot } from './types'

export const feedLabels = {
  demo: 'NSE · Simulated data',
  live: 'FYERS · Live quotes',
  replay: 'FYERS · Historical replay',
}

export function todayIST() {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date())
}

export function daysBefore(end: string, days: number) {
  return new Date(Date.parse(end) - days * 86400000).toISOString().slice(0, 10)
}

export function initialSymbols(data: Snapshot) {
  const symbols = data.mode === 'demo' ? data.watchlist : data.stocks.map((s) => s.symbol)
  return (symbols.length ? symbols : data.stocks.map((s) => s.symbol)).slice(0, 20).join(', ')
}

export function parseSymbols(input: string) {
  const names = input
    .toUpperCase()
    .split(/[\s,]+/)
    .filter(Boolean)
    .map((name) => name.replace(/^NSE:(.+)-EQ$/, '$1'))
  const symbols = [...new Set(names)]
  if (!symbols.length || symbols.length > 20) throw Error('Enter 1 to 20 distinct NSE stocks.')
  if (symbols.some((s) => !/^[A-Z0-9][A-Z0-9&._-]{0,31}$/.test(s)))
    throw Error('Enter NSE equity symbols separated by commas or spaces.')
  return symbols
}
