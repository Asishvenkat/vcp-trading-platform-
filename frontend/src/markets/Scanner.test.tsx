import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Snapshot, Stock } from '../types'
import { Scanner } from './Scanner'
import { candlesForDisplay, chartTime, movingAverage } from './series'
import { sortStocks, type MarketsProps } from './stocks'

const stock: Stock = {
  symbol: 'INFY', name: 'Infosys', sector: 'Technology', price: 1543, change: 2.1,
  pivot: 1560, entry: 1563.12, stop: 1531.86, target: 1656.91, score: 90, rs: 95,
  distance: 1.09, atr: 21, swing_low: 1500, traded_value: 240000000, status: 'Near breakout',
  ma50: 1430, ma150: 1380, ma200: 1300, rvol: 2, volume: 10000, spark: [1500, 1543],
  contractions: [{ start: '2026-02-09', end: '2026-02-12', depth: 12 }], reasons: ['Tightening base'],
}
const rejected: Stock = {
  ...stock, symbol: 'BPCL', name: 'Bharat Petroleum', sector: 'Energy',
  status: 'Rejected', score: 10, rs: 8, reasons: ['Thin market'], pivot: 0,
}
function setup(stocks: Stock[] = [stock, rejected]) {
  const data = { stocks, watchlist: ['INFY'], last_scan: '09:00', time: '09:20' } as Snapshot
  return {
    data, page: 'scanner', symbol: 'INFY', trade: vi.fn(), watch: vi.fn(), scan: vi.fn(), navigate: vi.fn(),
  } satisfies MarketsProps
}
const button = (name: string | RegExp) => screen.getByRole('button', { name })

describe('VCP scanner', () => {
  it('combines case-insensitive company search with sector, score, RS and stage filters', () => {
    render(<Scanner {...setup()}/>)
    fireEvent.change(screen.getByLabelText('Search stocks'), { target: { value: 'PeTrol' } })
    expect(button('Analyze BPCL')).toBeInTheDocument()
    expect(screen.queryByText('INFY')).not.toBeInTheDocument()
    fireEvent.click(button('Filters'))
    fireEvent.change(screen.getByLabelText('Sector'), { target: { value: 'Energy' } })
    fireEvent.change(screen.getByLabelText('Minimum RS'), { target: { value: '30' } })
    expect(screen.getByText('No stocks match these filters.')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Minimum RS'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('Minimum score'), { target: { value: '40' } })
    expect(screen.getByText('No stocks match these filters.')).toBeInTheDocument()
    fireEvent.click(screen.getAllByText('Clear filters')[0])
    fireEvent.click(button(/^Near breakout/))
    expect(button('Analyze INFY')).toBeInTheDocument()
    expect(screen.queryByText('BPCL')).not.toBeInTheDocument()
  })

  it('shows rejection reasons and dispatches watch, trade, detail and scan actions', () => {
    const props = setup()
    render(<Scanner {...props}/>)
    fireEvent.click(button('Details for BPCL'))
    expect(screen.getByText('Thin market')).toBeVisible()
    fireEvent.click(button('Add BPCL to watchlist'))
    fireEvent.click(button('Analyze BPCL'))
    fireEvent.click(button('Paper trade'))
    fireEvent.click(button('Run scan'))
    expect(props.watch).toHaveBeenCalledWith('BPCL')
    expect(props.navigate).toHaveBeenCalledWith('analysis', 'BPCL')
    expect(props.trade).toHaveBeenCalledWith('BPCL')
    expect(props.scan).toHaveBeenCalledOnce()
  })

  it('restricts watchlist to starred names and supports removal', () => {
    const props = setup()
    render(<Scanner {...props} page="watchlist"/>)
    expect(screen.queryByText('BPCL')).not.toBeInTheDocument()
    fireEvent.click(button('Remove INFY from watchlist'))
    expect(props.watch).toHaveBeenCalledWith('INFY')
  })

  it('paginates and resets to the first page after sorting', () => {
    const props = setup(Array.from({ length: 30 }, (_, i) => ({ ...stock, score: 30 - i, symbol: 'X' + i })))
    render(<Scanner {...props}/>)
    fireEvent.click(button('Next page'))
    expect(screen.queryByText('X0')).not.toBeInTheDocument()
    expect(button('Next page')).toBeDisabled()
    fireEvent.click(button('Score'))
    expect(button('Previous page')).toBeDisabled()
    const first = screen.getAllByRole('row')[1]
    expect(within(first).getByText('X29')).toBeVisible()
  })

  it('keeps stocks without pivots last in either direction and preserves input order', () => {
    const stocks = [rejected, stock]
    expect(sortStocks(stocks, 'distance', true)[0]).toBe(stock)
    expect(sortStocks(stocks, 'distance', false)[0]).toBe(stock)
    expect(stocks[0]).toBe(rejected)
  })
})

describe('chart data', () => {
  const bars = [100, 110, 120, 150].map((close, i) => ({
    time: '2026-03-0' + (i + 2), open: close - 1, high: close + 1, low: close - 2, close, volume: 45,
  }))
  it('uses only complete lookback windows and never reads future closes', () => {
    expect(movingAverage(bars, 3)).toEqual([
      { time: chartTime('2026-03-04'), value: 110 },
      { time: chartTime('2026-03-05'), value: (110 + 120 + 150) / 3 },
    ])
    expect(movingAverage(bars.slice(0, 3), 3)[0]).toEqual(movingAverage(bars, 3)[0])
    expect(movingAverage(bars, 50)).toEqual([])
  })
  it('replaces a completed session with the replay prefix to prevent chart look-ahead', () => {
    const intraday = [
      { ...bars[0], time: '2026-03-04T09:20' },
      { ...bars[1], time: '2026-03-04T09:25' },
    ]
    const output = candlesForDisplay(bars, intraday)
    expect(output).toHaveLength(3)
    expect(output.at(-1)).toEqual({ time: '2026-03-04', open: 99, high: 111, low: 98, close: 110, volume: 90 })
    expect(chartTime(intraday[1].time) - chartTime(intraday[0].time)).toBe(300)
  })
})
