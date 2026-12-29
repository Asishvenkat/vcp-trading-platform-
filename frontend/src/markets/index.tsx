import { AnalysisPage } from './Analysis'
import { Market } from './Market'
import { Monitor, Signals } from './Monitor'
import { Scanner } from './Scanner'
import type { MarketsProps } from './stocks'
import './markets.css'

export function Markets(props: MarketsProps) {
  const { page, symbol } = props
  return <div className="mk">
    {page === 'analysis' && (symbol ? <AnalysisPage key={symbol + props.data.date} {...props}/> : <p className="panel mk-blank">No stocks in this feed.</p>)}
    {page === 'market' && <Market {...props}/>}
    {page === 'signals' && <Signals {...props}/>}
    {page === 'monitor' && <Monitor {...props}/>}
    {(page === 'scanner' || page === 'watchlist') && <Scanner key={page} {...props}/>}
  </div>
}

export default Markets
