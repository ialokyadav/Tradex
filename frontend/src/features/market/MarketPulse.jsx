import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, ArrowDownRight, ArrowUpRight, RefreshCw, Search, ShieldAlert, Waves } from 'lucide-react';
import './market-pulse.css';

const fmt = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const pct = value => value == null || !Number.isFinite(Number(value)) ? '—' : `${Number(value) > 0 ? '+' : ''}${fmt(value)}%`;
const tone = value => Number(value) > 0 ? 'positive' : Number(value) < 0 ? 'negative' : 'flat';

async function read(url) {
  const response = await fetch(url);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || 'Market data is unavailable.');
  return data;
}

export default function MarketPulse({ provider = 'upstox', onOpenChart }) {
  const [overview, setOverview] = useState(null);
  const [breadth, setBreadth] = useState(null);
  const [sectorData, setSectorData] = useState(null);
  const [health, setHealth] = useState(null);
  const [institutional, setInstitutional] = useState(null);
  const [derivatives, setDerivatives] = useState(null);
  const [derivativeSymbol, setDerivativeSymbol] = useState('NIFTY');
  const [derivativeExpiry, setDerivativeExpiry] = useState('');
  const [derivativeError, setDerivativeError] = useState('');
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [selectedSector, setSelectedSector] = useState('');
  const [selectedSymbol, setSelectedSymbol] = useState('');
  const [flow, setFlow] = useState(null);
  const [flowError, setFlowError] = useState('');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const API = import.meta.env.VITE_API_BASE || '';

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    const q = `provider=${encodeURIComponent(provider)}`;
    const [o, b, s, h] = await Promise.allSettled([
      read(`${API}/api/market/overview/?${q}`),
      read(`${API}/api/market/breadth/?${q}`),
      read(`${API}/api/market/sector-heatmap/?${q}`),
      read(`${API}/api/market/provider-health/?${q}&interval=15min`),
    ]);
    setOverview(o.status === 'fulfilled' ? o.value : null);
    setBreadth(b.status === 'fulfilled' ? b.value : null);
    setSectorData(s.status === 'fulfilled' ? s.value : null);
    setHealth(h.status === 'fulfilled' ? h.value : null);
    const failed = [o, b, s].filter(x => x.status === 'rejected');
    if (failed.length) setError(failed.map(x => x.reason?.message).join(' · '));
    setLoading(false);
  }, [API, provider]);

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    let alive = true;
    read(`${API}/api/market/institutional/`)
      .then(data => { if (alive) setInstitutional(data); })
      .catch(() => { if (alive) setInstitutional(null); });
    return () => { alive = false; };
  }, [API, refreshVersion]);

  useEffect(() => {
    let alive = true;
    setDerivativeError('');
    const params = new URLSearchParams({ provider, symbol: derivativeSymbol });
    if (derivativeExpiry) params.set('expiry', derivativeExpiry);
    read(`${API}/api/market/pulse/derivatives/?${params.toString()}`)
      .then(data => {
        if (!alive) return;
        setDerivatives(data);
        if (!derivativeExpiry && data.expiry) setDerivativeExpiry(data.expiry);
      })
      .catch(err => { if (alive) { setDerivatives(null); setDerivativeError(err.message); } });
    return () => { alive = false; };
  }, [API, provider, derivativeSymbol, derivativeExpiry, refreshVersion]);

  const stocks = overview?.stocks || [];
  const sectors = sectorData?.sectors || [];
  const indices = overview?.indices || [];
  const index = name => indices.find(item => item.symbol.toUpperCase() === name.toUpperCase());
  const nifty = index('NIFTY 50');
  const bankNifty = index('BANK NIFTY');
  const vix = index('INDIA VIX');
  const mood = useMemo(() => {
    if (!breadth || !sectors.length || !nifty) return { label: 'INSUFFICIENT DATA', detail: 'Waiting for provider quotes and breadth.', score: null, state: 'neutral' };
    const advShare = Number(breadth.advance_share_percent);
    const sectorMean = sectors.reduce((sum, row) => sum + Number(row.average_change_percent || 0), 0) / sectors.length;
    const vixRising = Number(vix?.change) > 0;
    const score = Math.round((advShare - 50) * 0.9 + sectorMean * 4 + Number(nifty.change || 0) * 5 - (vixRising ? 5 : -2));
    const state = score >= 12 ? 'risk-on' : score <= -12 ? 'risk-off' : 'mixed';
    return { label: state.toUpperCase().replace('-', ' '), detail: 'Composite context score from tracked-universe breadth, sector average, NIFTY move and VIX direction. Not a prediction.', score, state };
  }, [breadth, sectors, nifty, vix]);

  const filteredSectors = sectors.filter(row => !search || row.sector.toLowerCase().includes(search.toLowerCase()));
  const sectorStocks = stocks.filter(row => (!selectedSector || row.sector === selectedSector) && (!search || row.symbol.toLowerCase().includes(search.toLowerCase()) || row.name?.toLowerCase().includes(search.toLowerCase())));
  const activeSymbol = selectedSymbol || sectorStocks[0]?.symbol || stocks[0]?.symbol || '';

  useEffect(() => {
    if (!activeSymbol) { setFlow(null); return; }
    let alive = true;
    setFlow(null);
    setFlowError('');
    read(`${API}/api/market/order-flow/${encodeURIComponent(activeSymbol)}/?provider=${encodeURIComponent(provider)}`)
      .then(data => { if (alive) setFlow(data); })
      .catch(err => { if (alive) { setFlow(null); setFlowError(err.message); } });
    return () => { alive = false; };
  }, [API, provider, activeSymbol]);

  const flowRows = flow?.levels || flow?.depth || flow?.bids || [];
  const buyPressure = flow?.buy_pressure_percent ?? flow?.buy_percent ?? flow?.buy_volume_percent;
  const sellPressure = flow?.sell_pressure_percent ?? flow?.sell_percent ?? flow?.sell_volume_percent;

  return <div className="pulse-workspace">
    <div className="pulse-title-row">
      <div><div className="pulse-kicker"><span/> LIVE MARKET CONTEXT · INDIA</div><h2>Market Pulse</h2><p>Start with the index, confirm breadth, follow sector participation, then inspect F&O order flow.</p></div>
      <button className="pulse-refresh" onClick={() => { refresh(); setRefreshVersion(value => value + 1); }} disabled={loading}><RefreshCw size={14}/>{loading ? 'Refreshing…' : 'Refresh data'}</button>
    </div>
    {error && <div className="pulse-alert"><ShieldAlert size={16}/>{error}</div>}
    <div className="pulse-source-line"><span className={health?.status === 'CONNECTED' ? 'pulse-live-dot' : 'pulse-muted-dot'}/><b>{provider.toUpperCase()}</b><span>{health?.status || 'CHECKING'}</span><span>·</span><span>{health?.last_candle_at ? `Last NIFTY candle ${new Date(health.last_candle_at).toLocaleString('en-IN')}` : health?.detail || 'Timestamp unavailable'}</span><span>·</span><span>Quotes updated {overview?.updated_at ? new Date(overview.updated_at).toLocaleTimeString('en-IN') : '—'}</span></div>

    <section className="pulse-index-grid">
      {[['NIFTY 50', nifty], ['BANK NIFTY', bankNifty], ['INDIA VIX', vix]].map(([label, item]) => <article className="panel pulse-index-card" key={label}>
        <small>{label}</small><strong>{fmt(item?.value)}</strong><span className={`pulse-change ${tone(item?.change)}`}>{pct(item?.change)} <em>today</em></span>
        <div className="pulse-card-foot">{item ? 'Provider quote' : 'No quote returned'}</div>
      </article>)}
      <article className={`panel pulse-mood-card ${mood.state}`}><div className="pulse-card-top"><small>MARKET MOOD</small><Activity size={16}/></div><strong>{mood.label}</strong><span>{mood.score == null ? 'Score —' : `Context score ${mood.score > 0 ? '+' : ''}${mood.score}`}</span><p>{mood.detail}</p></article>
    </section>

    <section className="pulse-breadth-row">
      <article className="panel pulse-breadth-panel"><div className="pulse-section-head"><div><small>MARKET PARTICIPATION</small><h3>Advance / decline</h3></div><span>{breadth?.universe_size ?? '—'} tracked stocks</span></div>
        <div className="pulse-breadth-numbers"><div><strong className="positive">{fmt(breadth?.advancers)}</strong><small>ADVANCERS</small></div><div><strong className="negative">{fmt(breadth?.decliners)}</strong><small>DECLINERS</small></div><div><strong>{fmt(breadth?.unchanged)}</strong><small>UNCHANGED</small></div><div><strong>{breadth?.advance_decline_ratio == null ? '—' : fmt(breadth.advance_decline_ratio)}</strong><small>A/D RATIO</small></div></div>
        <div className="pulse-breadth-bar"><i className="positive-bg" style={{width:`${breadth?.advance_share_percent || 0}%`}}/><i className="negative-bg" style={{width:`${breadth && breadth.universe_size ? breadth.decliners / breadth.universe_size * 100 : 0}%`}}/></div>
        <p>{breadth?.scope_note || 'Breadth will appear when provider quotes are available.'}</p>
      </article>
      <article className="panel pulse-vix-panel"><small>VOLATILITY CHECK</small><h3>India VIX</h3><strong className={tone(vix?.change)}>{pct(vix?.change)}</strong><p>{vix?.change == null ? 'VIX quote unavailable.' : Number(vix.change) > 0 ? 'VIX is higher versus the previous close; monitor volatility expansion.' : 'VIX is lower versus the previous close; monitor whether the move persists.'}</p><small className="pulse-disclaimer">VIX direction is context, not a standalone signal.</small></article>
    </section>

    <section className="panel pulse-sector-panel">
      <div className="pulse-section-head"><div><small>SECTOR MONEY FLOW · PRICE PROXY</small><h3>Where the market is moving</h3><p>Equal-weighted tracked-stock returns; not actual institutional or fund flows.</p></div><label className="pulse-search"><Search size={14}/><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Find sector or stock"/></label></div>
      <div className="pulse-sector-grid">{filteredSectors.map(row => <button key={row.sector} className={`pulse-sector-tile ${selectedSector === row.sector ? 'active' : ''}`} onClick={() => {setSelectedSector(selectedSector === row.sector ? '' : row.sector);setSelectedSymbol('');}}>
        <span>{row.sector}</span><b className={tone(row.average_change_percent)}>{pct(row.average_change_percent)}</b><div className="pulse-sector-track"><i className={tone(row.average_change_percent)} style={{width:`${Math.min(100,Math.abs(Number(row.average_change_percent))*14)}%`}}/></div><small>{row.advancers} up · {row.decliners} down · {row.constituent_count} tracked</small><small>Leaders: {(row.leaders || []).slice(0,2).map(x=>x.symbol).join(', ') || '—'}</small>
      </button>)}</div>
      <p className="pulse-scope-note">{sectorData?.scope_note || 'Sector data unavailable from selected provider.'}</p>
    </section>

    <section className="pulse-advanced-grid">
      <article className="panel pulse-institutional-panel">
        <div className="pulse-section-head"><div><small>EXCHANGE-PUBLISHED CASH MARKET FLOWS</small><h3>FII / DII activity</h3><p>Daily reported cash-market buy, sell and net values.</p></div><span className="pulse-provider-tag">NSE</span></div>
        {institutional?.flows?.rows?.length ? <div className="pulse-institutional-table">
          <div className="pulse-table-head"><span>PARTICIPANT</span><span>BUY</span><span>SELL</span><span>NET</span></div>
          {institutional.flows.rows.map((row,i)=><div className="pulse-table-row" key={row.category || i}><b>{row.category}</b><span>{fmt(row.buy_value)}</span><span>{fmt(row.sell_value)}</span><strong className={tone(row.net_value)}>{row.net_value == null ? '—' : fmt(row.net_value)}</strong></div>)}
          <small className="pulse-asof">As of {institutional.flows.as_of || 'date unavailable'} · Values as published by NSE.</small>
        </div> : <div className="pulse-empty">{institutional?.flows?.error || 'NSE FII/DII report is not currently available.'}</div>}
        <div className="pulse-section-head pulse-participant-heading"><div><small>F&O PARTICIPANT POSITIONING</small><h3>Participant-wise open interest</h3></div><span className="pulse-provider-tag">NSE DAILY FILE</span></div>
        {institutional?.participant_positions?.rows?.length ? <div className="pulse-institutional-table">
          <div className="pulse-table-head"><span>PARTICIPANT</span><span>INDEX FUT LONG</span><span>INDEX FUT SHORT</span><span>NET ALL FUT</span></div>
          {institutional.participant_positions.rows.map((row,i)=><div className="pulse-table-row" key={row.participant || i}><b>{row.participant}</b><span>{fmt(row.futures_index_long)}</span><span>{fmt(row.futures_index_short)}</span><strong className={tone(row.net_position)}>{fmt(row.net_position)}</strong></div>)}
          <small className="pulse-asof">As of {institutional.participant_positions.as_of || 'date unavailable'}. Aggregate participant categories; not NIFTY-only positions.</small>
        </div> : <div className="pulse-empty">{institutional?.participant_positions?.error || 'Participant-wise F&O file is not currently available.'}</div>}
        <p className="pulse-scope-note">FII/DII cash activity and participant-wise F&O open interest are separate NSE reports. They are not intraday live fund flows and do not identify individual institutions or specific stock orders.</p>
      </article>
      <article className="panel pulse-options-panel">
        <div className="pulse-section-head"><div><small>INDEX DERIVATIVES · UPSTOX</small><h3>Options positioning & expected move</h3><p>Exchange option-chain snapshot and derived OI metrics.</p></div><span className="pulse-provider-tag">{derivatives?.source?.toUpperCase() || provider.toUpperCase()}</span></div>
        <div className="pulse-derivative-controls">
          <select value={derivativeSymbol} onChange={e=>{setDerivativeSymbol(e.target.value);setDerivativeExpiry('');}}><option value="NIFTY">NIFTY</option><option value="BANKNIFTY">BANK NIFTY</option></select>
          <select value={derivativeExpiry} onChange={e=>setDerivativeExpiry(e.target.value)}><option value="">Nearest available expiry</option>{(derivatives?.available_expiries || []).map(exp=> <option key={exp} value={exp}>{exp}</option>)}</select>
        </div>
        {derivativeError ? <div className="pulse-empty">{derivativeError}</div> : derivatives?.supported === false ? <div className="pulse-empty">{derivatives.detail}</div> : derivatives ? <>
          <div className="pulse-options-kpis">
            <div><small>SPOT</small><b>{fmt(derivatives.spot)}</b></div>
            <div><small>ATM STRIKE</small><b>{fmt(derivatives.atm_strike)}</b></div>
            <div><small>ATM STRADDLE</small><b>{fmt(derivatives.atm_straddle_premium)}</b></div>
            <div><small>EXPECTED MOVE*</small><b>{derivatives.implied_move_percent_proxy == null ? '—' : `±${fmt(derivatives.implied_move_percent_proxy)}%`}</b></div>
            <div><small>OI PCR</small><b>{fmt(derivatives.put_call_ratio_oi)}</b></div>
            <div><small>MAX PAIN</small><b>{fmt(derivatives.max_pain_strike)}</b></div>
          </div>
          <div className="pulse-oi-leaders"><div><small>CALL OI RESISTANCE CANDIDATES</small>{(derivatives.top_call_oi || []).slice(0,3).map(row=><span key={row.strike}>{fmt(row.strike)} <b>{fmt(row.oi)}</b></span>)}</div><div><small>PUT OI SUPPORT CANDIDATES</small>{(derivatives.top_put_oi || []).slice(0,3).map(row=><span key={row.strike}>{fmt(row.strike)} <b>{fmt(row.oi)}</b></span>)}</div></div>
          <div className="pulse-section-head pulse-chain-heading"><div><small>NEAR-ATM OPTION CHAIN</small><h3>{derivatives.underlying} · {derivatives.expiry}</h3></div><span>{derivatives.chain?.length || 0} strikes</span></div>
          <div className="pulse-chain-table"><div className="pulse-chain-header"><span>CALL OI</span><span>CALL LTP</span><b>STRIKE</b><span>PUT LTP</span><span>PUT OI</span></div>
            {(derivatives.chain || []).map(row=><div className={row.strike === derivatives.atm_strike ? 'pulse-chain-row atm' : 'pulse-chain-row'} key={row.strike}><span>{fmt(row.call.oi)}</span><span>{fmt(row.call.ltp)}</span><b>{fmt(row.strike)}</b><span>{fmt(row.put.ltp)}</span><span>{fmt(row.put.oi)}</span></div>)}
          </div>
          <div className="pulse-future-card"><div><small>FRONT-MONTH INDEX FUTURE</small><b>{derivatives.front_month_future?.trading_symbol || 'Not available'}</b><span>Expiry {derivatives.front_month_future?.expiry || '—'}</span></div><div><small>FUTURES LTP</small><b>{fmt(derivatives.front_month_future?.last_price)}</b></div><div><small>OPEN INTEREST</small><b>{fmt(derivatives.front_month_future?.open_interest)}</b><span>Change {derivatives.front_month_future?.oi_change == null ? '—' : fmt(derivatives.front_month_future.oi_change)}</span></div></div>
          <p className="pulse-scope-note">*Expected move is ATM CE + PE premium divided by spot, a rough straddle-implied proxy, not a guaranteed range. OI walls and max pain are descriptive, not guaranteed support/resistance. Data is subject to Upstox API entitlements and timestamps.</p>
        </> : <div className="pulse-empty">Loading NIFTY option chain and derivatives positioning…</div>}
      </article>
    </section>

    <section className="pulse-drill-grid">
      <article className="panel pulse-stock-panel"><div className="pulse-section-head"><div><small>MARKET → SECTOR → STOCK</small><h3>{selectedSector || 'Tracked F&O / equity universe'}</h3></div><span>{sectorStocks.length} symbols</span></div>
        <div className="pulse-stock-list">{sectorStocks.slice(0,30).map(row => <button key={row.symbol} className={activeSymbol === row.symbol ? 'selected' : ''} onClick={()=>setSelectedSymbol(row.symbol)}><span><b>{row.symbol}</b><small>{row.sector}</small></span><strong className={tone(row.change)}>{pct(row.change)}</strong><em>{row.side || '—'}</em></button>)}</div>
        {!sectorStocks.length && <div className="pulse-empty">No provider quotes match this filter.</div>}
      </article>
      <article className="panel pulse-flow-panel"><div className="pulse-section-head"><div><small>ORDER FLOW · SELECTED SYMBOL</small><h3>{activeSymbol || 'Select a stock'}</h3></div><span className="pulse-provider-tag">{provider.toUpperCase()}</span></div>
        {!activeSymbol ? <div className="pulse-empty">Select a stock to inspect its order-flow data.</div> : flow ? <>
          <div className="pulse-flow-status"><span className={flow.supported === false ? 'pulse-muted-dot' : 'pulse-live-dot'}/>{flow.supported === false ? 'DEPTH NOT SUPPORTED' : 'PROVIDER RESPONSE'} <small>{flow.updated_at ? new Date(flow.updated_at).toLocaleTimeString('en-IN') : ''}</small></div>
          <div className="pulse-pressure-grid"><div><small>BUY PRESSURE</small><b className="positive">{buyPressure == null ? '—' : `${fmt(buyPressure)}%`}</b></div><div><small>SELL PRESSURE</small><b className="negative">{sellPressure == null ? '—' : `${fmt(sellPressure)}%`}</b></div></div>
          <p className="pulse-flow-note">{flow.detail || flow.method || 'Only metrics returned by the selected provider are displayed. Depth is not attributed to named institutions.'}</p>
          {flowRows.length > 0 && <div className="pulse-depth-table">{flowRows.slice(0,8).map((row,i)=><div key={i}><span>{row.side || row.type || (i < 4 ? 'BID' : 'ASK')}</span><b>{fmt(row.price)}</b><span>{fmt(row.quantity ?? row.qty ?? row.volume)}</span></div>)}</div>}
          <button className="pulse-open-chart" onClick={()=>onOpenChart?.(activeSymbol)}>Open chart and structure <ArrowUpRight size={14}/></button>
        </> : <div className="pulse-empty">{flowError || 'Loading selected-symbol order flow…'}<small>Order flow is only available when the provider exposes the required depth data. No proxy is fabricated.</small></div>}
      </article>
    </section>
    <p className="pulse-footer-note"><Waves size={14}/> TradeX Market Pulse is a market-context dashboard, not a buy/sell recommendation. The mood score is a transparent heuristic, sector movement is a price proxy, and provider timestamps determine freshness. No orders are placed from this page.</p>
  </div>;
}
