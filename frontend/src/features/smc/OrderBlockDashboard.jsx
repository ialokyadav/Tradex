import React, { useEffect, useMemo, useState } from 'react';
import { Activity, ArrowDownRight, ArrowUpRight, Crosshair, RefreshCw, Search, ShieldAlert, Target, Waves } from 'lucide-react';
import { scanSMC } from './api';
import './orderBlockDashboard.css';

const INTERVALS = [
  ['5min', '5 MIN'], ['15min', '15 MIN'], ['30min', '30 MIN'],
  ['1h', '1 HOUR'], ['4h', '4 HOUR'], ['1day', '1 DAY'],
];

const money = value => value == null || !Number.isFinite(Number(value))
  ? '—'
  : '₹' + Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const signed = value => value == null ? '—' : (Number(value) > 0 ? '+' : '') + Number(value).toFixed(2) + '%';

function Stat({ label, value, hint, tone = '' }) {
  return <article className="obd-stat">
    <span>{label}</span><strong className={tone}>{value}</strong><small>{hint}</small>
  </article>;
}

function SectorFlow({ sectors, bullish, bearish }) {
  const max = Math.max(1, ...sectors.map(item => Math.abs(item.change)));
  return <section className="obd-panel obd-sector-panel">
    <div className="obd-panel-heading"><div><b>SECTOR FLOW</b><small>Daily quote breadth by sector</small></div><span>{sectors.length} sectors</span></div>
    <div className="obd-sector-list">
      {sectors.slice(0, 12).map(sector => <div className="obd-sector-row" key={sector.name}>
        <span>{sector.name}</span>
        <div className="obd-sector-track"><i className={sector.change >= 0 ? 'positive' : 'negative'} style={{ width: Math.max(3, Math.abs(sector.change) / max * 100) + '%' }}/></div>
        <b className={sector.change >= 0 ? 'positive-text' : 'negative-text'}>{signed(sector.change)}</b>
        <small>{sector.bullish}B / {sector.bearish}S</small>
      </div>)}
    </div>
    <div className="obd-flow-summary">
      <span><i className="obd-dot bullish"/> {bullish} bullish</span>
      <span><i className="obd-dot bearish"/> {bearish} bearish</span>
    </div>
  </section>;
}

function ZoneCard({ item, selected, onSelect }) {
  const zone = item.latest_order_block;
  const bullish = item.bias === 'bullish';
  return <button type="button" className={'obd-zone-card ' + (selected ? 'selected' : '') + ' ' + (bullish ? 'bullish' : 'bearish')} onClick={onSelect}>
    <div className="obd-zone-card-head">
      <div><span className="obd-symbol-mark">{item.symbol.slice(0, 2)}</span><span><b>{item.symbol}</b><small>{item.name || item.sector || 'NSE equity'}</small></span></div>
      <strong>{Math.round(item.score)}<small>/100</small></strong>
    </div>
    <div className="obd-zone-card-state">{bullish ? 'BULLISH STRUCTURE' : item.bias === 'bearish' ? 'BEARISH STRUCTURE' : 'NEUTRAL STRUCTURE'}</div>
    <div className="obd-zone-card-price">{money(item.last_price ?? item.price)} <span className={Number(item.change) >= 0 ? 'positive-text' : 'negative-text'}>{signed(item.change)}</span></div>
    <div className="obd-zone-levels">
      <span>ORDER BLOCK</span><b>{zone ? money(zone.low) + ' – ' + money(zone.high) : 'No fresh zone'}</b>
      <span>ZONE STATUS</span><b>{zone?.status?.toUpperCase() || 'NOT AVAILABLE'}</b>
    </div>
    <div className="obd-card-foot"><span>{item.active_order_blocks || 0} fresh OB</span><span>{item.relative_volume == null ? 'RVOL —' : 'RVOL ' + Number(item.relative_volume).toFixed(2) + 'x'}</span></div>
  </button>;
}

export default function OrderBlockDashboard({ provider, stocks = [], onOpenChart }) {
  const [interval, setInterval] = useState('15min');
  const [side, setSide] = useState('all');
  const [sector, setSector] = useState('all');
  const [query, setQuery] = useState('');
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selectedSymbol, setSelectedSymbol] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);

  const stockBySymbol = useMemo(() => new Map(stocks.map(stock => [stock.symbol, stock])), [stocks]);
  const symbols = useMemo(() => stocks.map(stock => stock.symbol).filter(Boolean), [stocks]);
  const sectors = useMemo(() => [...new Set(stocks.map(stock => stock.sector).filter(Boolean))].sort(), [stocks]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    async function runScan() {
      if (!symbols.length) {
        setPayload(null);
        setError('The selected provider has not returned a stock universe yet.');
        return;
      }
      setLoading(true);
      setError('');
      try {
        const result = await scanSMC({ provider, interval, symbols, limit: 250, signal: controller.signal });
        if (active) {
          setPayload(result);
          setSelectedSymbol(current => current && result.results?.some(item => item.symbol === current)
            ? current : result.results?.[0]?.symbol || symbols[0] || '');
        }
      } catch (err) {
        if (active && err.name !== 'AbortError') setError(err.message || 'Order-block scan failed.');
      } finally {
        if (active) setLoading(false);
      }
    }
    runScan();
    return () => { active = false; controller.abort(); };
  }, [provider, interval, symbols.join(','), refreshKey]);

  const rows = useMemo(() => (payload?.results || []).map(item => ({
    ...item,
    ...(stockBySymbol.get(item.symbol) || {}),
    last_price: item.last_price ?? stockBySymbol.get(item.symbol)?.price,
    change: stockBySymbol.get(item.symbol)?.change ?? null,
    sector: stockBySymbol.get(item.symbol)?.sector || 'Unclassified',
    name: stockBySymbol.get(item.symbol)?.name || item.symbol,
    latest_order_block: item.latest_order_block || null,
  })), [payload, stockBySymbol]);

  const filtered = useMemo(() => rows.filter(item => {
    const matchesSide = side === 'all' || item.bias === side;
    const matchesSector = sector === 'all' || item.sector === sector;
    const matchesQuery = !query || (item.symbol + ' ' + item.name + ' ' + item.sector).toLowerCase().includes(query.toLowerCase());
    return matchesSide && matchesSector && matchesQuery;
  }), [rows, side, sector, query]);

  const selected = rows.find(item => item.symbol === selectedSymbol) || filtered[0] || rows[0] || null;
  const bullish = rows.filter(item => item.bias === 'bullish').length;
  const bearish = rows.filter(item => item.bias === 'bearish').length;
  const neutral = rows.length - bullish - bearish;
  const freshZones = rows.reduce((total, item) => total + (item.active_order_blocks || 0), 0);
  const sectorRows = useMemo(() => sectors.map(name => {
    const members = stocks.filter(stock => stock.sector === name);
    const matched = rows.filter(item => item.sector === name);
    return {
      name,
      change: members.length ? members.reduce((sum, stock) => sum + Number(stock.change || 0), 0) / members.length : 0,
      bullish: matched.filter(item => item.bias === 'bullish').length,
      bearish: matched.filter(item => item.bias === 'bearish').length,
      count: members.length,
    };
  }).sort((a, b) => b.change - a.change), [sectors, stocks, rows]);

  const leaders = [...rows].sort((a, b) => b.score - a.score).slice(0, 6);
  const laggards = [...rows].sort((a, b) => a.score - b.score).slice(0, 6);

  return <div className="obd-page">
    <div className="obd-topline">
      <div><div className="obd-eyebrow"><span/> MARKET INTELLIGENCE / ORDER BLOCKS</div><h2>Smart Money Order Blocks</h2><p>Exchange-provider candles · confirmed structure · fresh demand and supply zones</p></div>
      <div className="obd-live"><i/> {provider === 'upstox' ? 'UPSTOX LIVE SOURCE' : 'YAHOO FINANCE SOURCE'}</div>
    </div>

    <div className="obd-toolbar">
      <label><span>TIMEFRAME</span><select value={interval} onChange={event => setInterval(event.target.value)}>{INTERVALS.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
      <label><span>SECTOR</span><select value={sector} onChange={event => setSector(event.target.value)}><option value="all">All sectors ({stocks.length})</option>{sectors.map(value => <option value={value} key={value}>{value}</option>)}</select></label>
      <div className="obd-search"><Search size={15}/><input value={query} onChange={event => setQuery(event.target.value)} placeholder="Search NSE stocks"/></div>
      <div className="obd-side-tabs">{[['all', 'All'], ['bullish', 'Bullish'], ['bearish', 'Bearish']].map(([value, label]) => <button key={value} className={side === value ? 'active' : ''} onClick={() => setSide(value)}>{label}{value === 'bullish' ? ' ' + bullish : value === 'bearish' ? ' ' + bearish : ' ' + rows.length}</button>)}</div>
      <button className="obd-refresh" onClick={() => setRefreshKey(value => value + 1)} disabled={loading}><RefreshCw size={14}/> {loading ? 'Scanning' : 'Refresh scan'}</button>
    </div>

    <div className="obd-stats">
      <Stat label="SCANNED SYMBOLS" value={payload?.universe_count ?? stocks.length} hint={loading ? 'Updating provider candles…' : 'Provider symbols requested'} />
      <Stat label="BULLISH STRUCTURE" value={bullish} hint="Bullish rule-based bias" tone="positive-text"/>
      <Stat label="BEARISH STRUCTURE" value={bearish} hint="Bearish rule-based bias" tone="negative-text"/>
      <Stat label="FRESH ORDER BLOCKS" value={freshZones} hint="Unmitigated zones in scan window"/>
      <Stat label="NEUTRAL / MIXED" value={neutral} hint="No directional edge confirmed"/>
    </div>

    {error && <div className="obd-error"><ShieldAlert size={16}/><span>{error}</span></div>}
    {payload?.errors?.length > 0 && <div className="obd-warning">{payload.errors.length} symbols could not be analysed from {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'} candle history. No substitute prices or synthetic candles were added.</div>}

    <div className="obd-layout">
      <SectorFlow sectors={sectorRows} bullish={bullish} bearish={bearish}/>
      <section className="obd-panel obd-universe-panel">
        <div className="obd-panel-heading"><div><b>MARKET-WIDE ORDER BLOCK SCAN</b><small>{filtered.length} matching · {payload?.count ?? 0} qualifying · {interval.toUpperCase()}</small></div><span className="obd-scan-state">{loading ? 'SCANNING' : payload ? 'SCAN READY' : 'WAITING'}</span></div>
        <div className="obd-table-wrap"><table className="obd-table"><thead><tr><th>SYMBOL / SECTOR</th><th>LAST PRICE</th><th>CHANGE</th><th>BIAS</th><th>SETUP</th><th>FRESH OB</th></tr></thead><tbody>
          {filtered.map(item => <tr key={item.symbol} className={selected?.symbol === item.symbol ? 'selected' : ''} onClick={() => setSelectedSymbol(item.symbol)}>
            <td><b>{item.symbol}</b><small>{item.sector}</small></td><td>{money(item.last_price)}</td><td className={Number(item.change) >= 0 ? 'positive-text' : 'negative-text'}>{signed(item.change)}</td>
            <td><span className={'obd-bias ' + item.bias}>{item.bias}</span></td><td><div className="obd-score"><i><span style={{ width: Math.max(0, Math.min(100, Number(item.score) || 0)) + '%' }}/></i><b>{Math.round(item.score)}</b></div></td><td>{item.active_order_blocks || 0}</td>
          </tr>)}
        </tbody></table>{!loading && !filtered.length && <div className="obd-empty">No symbols match the selected filters.</div>}{loading && !rows.length && <div className="obd-empty"><Activity size={17}/> Reading provider candles and calculating structure…</div>}</div>
      </section>
      <aside className="obd-highlights">
        <div className="obd-highlight-heading"><div><b>HIGHEST-CONFLUENCE SETUPS</b><small>Rule-based score · not win probability</small></div><Target size={17}/></div>
        {leaders.slice(0, 3).map(item => <ZoneCard key={item.symbol} item={item} selected={selected?.symbol === item.symbol} onSelect={() => setSelectedSymbol(item.symbol)}/>)}
        <div className="obd-highlight-heading obd-laggard-heading"><div><b>WEAKEST STRUCTURE</b><small>Lowest current setup scores</small></div><Waves size={17}/></div>
        {laggards.slice(0, 2).map(item => <ZoneCard key={'low-' + item.symbol} item={item} selected={selected?.symbol === item.symbol} onSelect={() => setSelectedSymbol(item.symbol)}/>)}
      </aside>
    </div>

    {selected && <section className="obd-panel obd-detail-panel">
      <div className="obd-panel-heading"><div><b>{selected.symbol} · ORDER BLOCK DETAIL</b><small>{selected.name} · {selected.sector} · {interval.toUpperCase()}</small></div><button className="obd-open-chart" onClick={() => onOpenChart?.(selected.symbol)}>Open chart <ArrowUpRight size={13}/></button></div>
      <div className="obd-detail-grid">
        <div><span>LAST PRICE</span><strong>{money(selected.last_price)}</strong></div>
        <div><span>STRUCTURE BIAS</span><strong className={selected.bias === 'bullish' ? 'positive-text' : selected.bias === 'bearish' ? 'negative-text' : ''}>{selected.bias?.toUpperCase() || '—'}</strong></div>
        <div><span>SETUP SCORE</span><strong>{selected.score ?? '—'} / 100</strong></div>
        <div><span>ACTIVE FRESH ZONES</span><strong>{selected.active_order_blocks ?? 0}</strong></div>
      </div>
      {selected.latest_order_block ? <div className={'obd-detail-zone ' + selected.latest_order_block.side}>
        <div><Crosshair size={15}/><b>{selected.latest_order_block.side?.toUpperCase()} ORDER BLOCK</b><span>{selected.latest_order_block.status?.toUpperCase()}</span></div>
        <strong>{money(selected.latest_order_block.low)} — {money(selected.latest_order_block.high)}</strong>
        <small>Zone index {selected.latest_order_block.index ?? '—'} · Formation candle {selected.latest_order_block.time ?? '—'}</small>
      </div> : <div className="obd-empty">No fresh order block was returned for this symbol in the selected candle window. Check the SMC Engine for mitigated and invalidated historical zones.</div>}
      {selected.latest_structure_event && <p className="obd-structure-event">Latest structure event: <b>{selected.latest_structure_event.type}</b> · {selected.latest_structure_event.side} · {money(selected.latest_structure_event.level)}</p>}
      <p className="obd-disclaimer">{payload?.disclaimer || 'Rule-based OHLCV structure analysis. An order block is a price-action inference, not evidence of a named institution placing an order. Scores are not probabilities of profit.'}</p>
    </section>}
    <p className="obd-footnote">Data integrity: prices, candles and order-block zones are shown only when returned by the selected provider. Yahoo Finance does not supply exchange depth. This dashboard does not infer FII/DII ownership or claim institutional order identification from OHLCV candles.</p>
  </div>;
}
