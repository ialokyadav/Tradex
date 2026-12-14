import React from 'react';
import { BookmarkPlus, ArrowUpRight, ArrowDownRight } from 'lucide-react';

export default function StockTable({ title, stocks, side, onSelect, onAdd, watchlist = [] }) {
  const positive = side === 'bullish';
  return <section className="panel stock-panel">
    <div className="panel-heading">
      <div className="panel-title-wrap"><span className={`side-icon ${positive ? 'bull' : 'bear'}`}>{positive ? <ArrowUpRight size={16}/> : <ArrowDownRight size={16}/>}</span><div><h3>{title}</h3><p>{positive ? 'Strongest demand setups' : 'Strongest supply setups'}</p></div></div>
      <span className={`count-pill ${positive ? 'bull-text' : 'bear-text'}`}>{stocks.length} stocks</span>
    </div>
    <div className="table-scroll"><table className="stock-table"><thead><tr><th>SYMBOL</th><th>LAST PRICE</th><th>CHANGE</th><th>STRENGTH</th><th></th></tr></thead><tbody>
      {stocks.slice(0, 6).map((s, i) => <tr key={s.symbol} className="stock-row" onClick={() => onSelect(s)}><td><div className="stock-name"><span className="rank">{String(i + 1).padStart(2, '0')}</span><div><b>{s.symbol}</b><small>{s.sector}</small></div></div></td><td className="mono">₹{s.price.toLocaleString('en-IN', { maximumFractionDigits: 2 })}</td><td><span className={`change ${s.change >= 0 ? 'up' : 'down'}`}>{s.change > 0 ? '+' : ''}{s.change.toFixed(2)}%</span></td><td><div className="strength-cell"><div className="strength-track"><i style={{ width: `${s.strength}%` }}/></div><small>{s.strength}</small></div></td><td><button className={`row-save ${watchlist.includes(s.symbol) ? 'saved' : ''}`} title="Add to watchlist" onClick={e => { e.stopPropagation(); onAdd(s.symbol); }}><BookmarkPlus size={15}/></button></td></tr>)}
    </tbody></table></div>
  </section>;
}
