import { useEffect, useRef, useState } from 'react'
import {
  CandlestickSeries, ColorType, createChart, createSeriesMarkers, CrosshairMode,
  HistogramSeries, LineSeries, LineStyle, type IPriceLine, type Time,
  type SeriesMarker,
} from 'lightweight-charts'
import { RotateCcw } from 'lucide-react'
import { candlesForDisplay, chartTime, formatBarTime, movingAverage, type Candle } from './series'

const ranges = { '5m': 75, '1M': 22, '3M': 65, '6M': 128, '1Y': 252, All: Infinity }
type Range = keyof typeof ranges
const indicators = ['50 DMA', '150 DMA', '200 DMA', 'VCP', 'Levels', 'Volume'] as const
type Indicator = typeof indicators[number]

type ChartProps = {
  history: Candle[]
  intraday: Candle[]
  contractions: { start: string; end: string; depth: number }[]
  pivot: number
  entry: number
  stop: number
  target: number
}

function mountChart(host: HTMLDivElement, hover: (c?: Candle) => void) {
  const vars = getComputedStyle(host)
  const color = (name: string) => vars.getPropertyValue('--' + name).trim()
  function palette() {
    const gridLine = { color: color('border') }
    return {
      grid: { vertLines: { visible: false }, horzLines: gridLine },
      layout: {
        background: { type: ColorType.Solid, color: color('panel') },
        textColor: color('muted'), fontSize: 11, fontFamily: vars.fontFamily,
      },
      rightPriceScale: { borderColor: color('border'), scaleMargins: { top: .1, bottom: .26 } },
      timeScale: { borderColor: color('border'), lockVisibleTimeRangeOnResize: true },
    } as const
  }

  const chart = createChart(host, {
    autoSize: true, ...palette(), crosshair: { mode: CrosshairMode.Normal },
    handleScroll: { vertTouchDrag: false },
  })
  const candles = chart.addSeries(CandlestickSeries, { borderVisible: false })
  const volumes = chart.addSeries(HistogramSeries, {
    priceScaleId: 'volume', priceFormat: { type: 'volume' }, priceLineVisible: false,
    lastValueVisible: false,
  })
  volumes.priceScale().applyOptions({ scaleMargins: { top: .81, bottom: 0 } })
  const markers = createSeriesMarkers(candles)
  const averages = ([50, 150, 200] as const).map(days => ({
    days,
    series: chart.addSeries(LineSeries, {
      lineWidth: 1, crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false,
    }),
  }))
  let bars = new Map<Time, Candle>()
  let overlays: IPriceLine[] = []
  let compact = host.clientWidth < 540
  let activeRange: Range | undefined
  let range: Range = '6M'
  let redraw = () => {}
  chart.subscribeCrosshairMove(({ time }) => hover(time === undefined ? undefined : bars.get(time)))
  function reset() {
    if (!bars.size) return
    chart.timeScale().setVisibleLogicalRange({
      from: Math.max(0, bars.size - ranges[range]), to: bars.size + 4,
    })
  }

  function display(props: ChartProps, selection: Range, hidden: Set<Indicator>) {
    range = selection
    const intraday = range === '5m'
    const previous = bars.size
    const data = intraday ? props.intraday : candlesForDisplay(props.history, props.intraday)
    bars = new Map(data.map(d => [chartTime(d.time), d]))
    const visible = (key: Indicator) => !hidden.has(key)
    chart.applyOptions({ timeScale: { timeVisible: intraday, secondsVisible: false } })
    candles.setData(data.map(d => ({ ...d, time: chartTime(d.time) })))
    volumes.applyOptions({ visible: visible('Volume') })
    for (const { days, series } of averages) {
      const show = !intraday && visible(`${days} DMA`)
      series.applyOptions({ visible: show })
      series.setData(show ? movingAverage(data, days) : [])
    }

    redraw = () => {
      chart.applyOptions(palette())
      const up = color('green'), down = color('red')
      candles.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down })
      for (const { days, series } of averages) {
        series.applyOptions({ color: color('mk-ma' + days) })
      }
      volumes.setData(data.map(d => ({
        time: chartTime(d.time), value: d.volume,
        color: d.close >= d.open ? color('mk-vol-up') : color('mk-vol-down'),
      })))
      overlays.forEach(line => candles.removePriceLine(line))
      overlays = []
      if (visible('Levels')) {
        const levels = [
          ['Pivot', props.pivot, color('amber')], ['Entry', props.entry, color('accent')],
          ['Stop', props.stop, down], ['Target', props.target, up],
        ] as const
        for (const [title, price, lineColor] of levels) {
          if (price > 0) overlays.push(candles.createPriceLine({
            price, title: compact ? title[0] : title, color: lineColor, lineWidth: 1, lineStyle: LineStyle.Dashed,
          }))
        }
      }
      const points: SeriesMarker<Time>[] = []
      if (!intraday && visible('VCP')) {
        props.contractions.forEach(({ start, end, depth }, i) => {
          const peak = chartTime(start), trough = chartTime(end)
          if (bars.has(peak)) points.push({
            time: peak, position: 'aboveBar', shape: 'arrowDown', text: 'C' + (i + 1), color: color('amber'),
          })
          if (bars.has(trough)) points.push({
            time: trough, position: 'belowBar', shape: 'circle', text: '−' + depth.toFixed(1) + '%',
            color: color('amber'), size: .5,
          })
        })
      }
      markers.setMarkers(points.sort((a, b) => Number(a.time) - Number(b.time)))
    }
    redraw()
    if (activeRange !== range || (intraday && previous !== bars.size)) reset()
    activeRange = bars.size ? range : undefined
  }
  const observer = new MutationObserver(() => redraw())
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  const observerSize = new ResizeObserver(() => {
    const small = host.clientWidth < 540
    if (compact !== small) {
      compact = small
      redraw()
    }
  })
  observerSize.observe(host)
  return {
    display, reset, destroy: () => { observer.disconnect(); observerSize.disconnect(); chart.remove() },
  }
}

function Readout({ bar }: { bar: Candle }) {
  return <div className="mk-readout">
    <span>{formatBarTime(bar.time)}</span>
    {Object.entries({ O: bar.open, H: bar.high, L: bar.low, C: bar.close, Vol: bar.volume }).map(([name, value]) =>
      <span key={name}>{name} <b className={bar.close >= bar.open ? 'positive' : 'negative'}>
        {name === 'Vol' ? value.toLocaleString('en-IN') : value.toFixed(2)}
      </b></span>
    )}
  </div>
}

export function PriceChart(props: ChartProps) {
  const [range, setRange] = useState<Range>('6M')
  const [hidden, setHidden] = useState(new Set<Indicator>())
  const [hovered, setHovered] = useState<string>()
  const host = useRef<HTMLDivElement>(null)
  const plot = useRef<ReturnType<typeof mountChart> | null>(null)
  const { history, intraday, contractions, pivot, entry, stop, target } = props
  const visibleBars = range === '5m' ? intraday : candlesForDisplay(history, intraday)
  const latest = visibleBars.at(-1)
  const selected = hovered ? visibleBars.find(bar => bar.time === hovered) : undefined
  useEffect(() => {
    const instance = mountChart(host.current!, bar => setHovered(bar?.time))
    plot.current = instance
    return () => { instance.destroy(); plot.current = null }
  }, [])
  useEffect(() => {
    plot.current?.display({ history, intraday, contractions, pivot, entry, stop, target }, range, hidden)
  }, [history, intraday, contractions, pivot, entry, stop, target, range, hidden])
  return <section className="panel mk-chart">
    <div className="mk-chart-title">
      <h3>{range === '5m' ? '5-minute' : 'Daily'} candles</h3>
      <div className="mk-tabs" aria-label="Chart range" role="group">
        {(Object.keys(ranges) as Range[]).map(value =>
          <button key={value} aria-pressed={range === value}
            title={value === '5m' ? 'Intraday · 5-minute candles' : 'Daily candles'}
            onClick={() => { setRange(value); setHovered(undefined) }}>{value}</button>
        )}
      </div>
      <button className="btn icon" aria-label="Reset zoom" title="Reset zoom"
        onClick={() => plot.current?.reset()}><RotateCcw size={14}/></button>
    </div>
    {latest && <Readout bar={selected ?? latest}/>}
    <div className="mk-plot">
      <div ref={host} className="mk-chart-host" />
      {!latest && <p className="mk-blank">No candles yet. Advance the replay to see intraday prices.</p>}
    </div>
    <div className="mk-indicators">
      {indicators.filter(i => range !== '5m' || i === 'Levels' || i === 'Volume').map(item =>
        <button key={item} aria-pressed={!hidden.has(item)} onClick={() => {
          const next = new Set(hidden)
          if (next.has(item)) next.delete(item)
          else next.add(item)
          setHidden(next)
        }}>
          <i data-indicator={item}/>{item}
        </button>
      )}
      <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Lightweight Charts™ © 2026 TradingView, Inc.</a>
    </div>
  </section>
}
