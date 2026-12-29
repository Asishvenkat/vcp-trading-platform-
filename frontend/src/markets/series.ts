// The API supplies exchange-local clock strings with no UTC offset. Plot those
// fields directly on the chart's UTC clock so a user abroad still sees IST.
import type { UTCTimestamp } from 'lightweight-charts'

export type Candle = {
  time: string
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export function chartTime(time: string) {
  return (Date.parse((time.includes('T') ? time : time + 'T00:00') + 'Z') / 1000) as UTCTimestamp
}

export function movingAverage(bars: Candle[], days: number) {
  const points: { time: UTCTimestamp; value: number }[] = []
  let sum = 0
  for (let i = 0; i < bars.length; i++) {
    sum += bars[i].close
    if (i >= days) sum -= bars[i - days].close
    if (i >= days - 1) points.push({ time: chartTime(bars[i].time), value: sum / days })
  }
  return points
}

export function formatBarTime(time: string) {
  const [day, clock] = time.split('T')
  const label = new Date(day).toLocaleDateString('en-IN', {
    timeZone: 'UTC', day: 'numeric', month: 'short', year: '2-digit',
  })
  return clock ? label + ' · ' + clock.slice(0, 5) + ' IST' : label
}

export function candlesForDisplay(history: Candle[], intraday: Candle[]) {
  if (!intraday.length) return history
  const time = intraday[0].time.slice(0, 10)
  // Build the partial daily bar from *visible* session candles, never from
  // the future session close. Also handles a completed day already in history.
  const today: Candle = {
    time,
    open: intraday[0].open,
    high: Math.max(...intraday.map(bar => bar.high)),
    low: Math.min(...intraday.map(bar => bar.low)),
    close: intraday[intraday.length - 1].close,
    volume: intraday.reduce((acc, bar) => acc + bar.volume, 0),
  }
  return [...history.filter(bar => bar.time < time), today]
}
