import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useMarketData } from './MarketDataContext';
import './market-breadth.css';
import { MARKET_WIDGET_REFRESH_OPTIONS, getMarketWidgetFreshness, normalizeMarketWidgetRefreshInterval } from './marketWidgetRefreshPolicy.js';

const API = import.meta.env.VITE_API_BASE || '';
const fmt = value => value == null ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });

export default function MarketBreadth({ provider = 'upstox' }) {
  const { status: liveFeedStatus, freshness: liveFeedFreshness, freshTickCount } = useMarketData();
  const [breadth, setBreadth] = useState(null);
  const [sectors, setSectors] = useState(null);
  const [health, setHealth] = useState(null);
  const [internals, setInternals] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [breadthScope, setBreadthScope] = useState('tracked');
  const [refreshSeconds, setRefreshSeconds] = useState(() => { try { return normalizeMarketWidgetRefreshInterval(localStorage.getItem('tradex_market_breadth_refresh_seconds'), provider); } catch { return normalizeMarketWidgetRefreshInterval(null, provider); } });
  const [lastUpdatedAt, setLastUpdatedAt] = useState(null);
  const [freshnessNow, setFreshnessNow] = useState(Date.now());
  const refreshInFlightRef = useRef(false);

  const refresh = useCallback(async () => {
    if (refreshInFlightRef.current) return;
    refreshInFlightRef.current = true;
    setLoading(true);
    setError('');
    const requests = [
      fetch(`${API}/api/market/breadth/?provider=${encodeURIComponent(provider)}&scope=${encodeURIComponent(breadthScope)}`).then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Market breadth is unavailable.');
        return data;
      }),
      fetch(`${API}/api/market/sector-heatmap/?provider=${encodeURIComponent(provider)}`).then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Sector heatmap is unavailable.');
        return data;
      }),
      fetch(`${API}/api/market/provider-health/?provider=${encodeURIComponent(provider)}&interval=15min`).then(async response => {
        const data = await response.json();
        return data;
      }),
      fetch(`${API}/api/market/market-internals/?provider=${encodeURIComponent(provider)}`).then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Extended market internals are unavailable.');
        return data;
      }),
    ];
    const [breadthResult, sectorResult, healthResult, internalsResult] = await Promise.allSettled(requests);
    if (breadthResult.status === 'fulfilled') setBreadth(breadthResult.value);
    if (sectorResult.status === 'fulfilled') setSectors(sectorResult.value);
    if (healthResult.status === 'fulfilled') setHealth(healthResult.value);
    if (internalsResult.status === 'fulfilled') setInternals(internalsResult.value);
    const failures = [breadthResult, sectorResult, internalsResult].filter(item => item.status === 'rejected');
    if (failures.length) setError(failures.map(item => item.reason?.message).join(' · '));
    else setError('');
    if (breadthResult.status === 'fulfilled') {
      setLastUpdatedAt(new Date());
      setFreshnessNow(Date.now());
    }
    setLoading(false);
    refreshInFlightRef.current = false;
  }, [provider, breadthScope]);

  useEffect(() => {
    if (provider === 'yahoo' && breadthScope === 'exchange') {
      setBreadthScope('tracked');
      return;
    }
    setBreadth(null);
    setSectors(null);
    setHealth(null);
    setInternals(null);
    setLastUpdatedAt(null);
    refresh();
  }, [provider, breadthScope, refresh]);

  useEffect(() => {
    setRefreshSeconds(current => normalizeMarketWidgetRefreshInterval(current, provider));
  }, [provider]);

  useEffect(() => {
    try { localStorage.setItem('tradex_market_breadth_refresh_seconds', String(refreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [refreshSeconds]);

  useEffect(() => {
    const interval = normalizeMarketWidgetRefreshInterval(refreshSeconds, provider);
    if (interval === 0) return undefined;
    const timer = window.setInterval(() => refresh(), interval * 1000);
    return () => window.clearInterval(timer);
  }, [provider, refreshSeconds, refresh]);

  useEffect(() => {
    if (!lastUpdatedAt) return undefined;
    const timer = window.setInterval(() => setFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [lastUpdatedAt]);

  const freshness = getMarketWidgetFreshness(lastUpdatedAt, freshnessNow, provider, Boolean(lastUpdatedAt));


  const tiles = [
    ['ADVANCERS', breadth?.advancers],
    ['DECLINERS', breadth?.decliners],
    ['UNCHANGED', breadth?.unchanged],
    ['NET ADVANCES', breadth?.net_advances],
    ['ADVANCE / DECLINE', breadth?.advance_decline_ratio],
    ['ADVANCERS SHARE', breadth?.advance_share_percent == null ? null : `${fmt(breadth.advance_share_percent)}%`],
    ...(breadthScope === 'exchange' ? [
      ['UNIVERSE COVERAGE', breadth ? `${breadth.received_instruments}/${breadth.universe_size}` : null],
      ['QUOTE COVERAGE', breadth?.coverage_percent == null ? null : `${fmt(breadth.coverage_percent)}%`],
      ['AT DAY HIGH', breadth?.at_day_high],
      ['AT DAY LOW', breadth?.at_day_low],
      ['ADVANCING VOLUME', breadth?.advancing_volume],
      ['DECLINING VOLUME', breadth?.declining_volume],
      ['UP / DOWN VOLUME', breadth?.up_down_volume_ratio],
    ] : []),
  ];

  return <div className="breadth-workspace">
    <div className="breadth-heading">
      <div><span>MARKET INTERNALS</span><h2>Market Breadth & Sector Heatmap</h2><p>Provider-backed tracked breadth or full NSE cash-equity breadth where supported.</p></div>
      <div className="breadth-actions"><select className="select-dark" aria-label="Breadth universe" value={breadthScope} onChange={event => setBreadthScope(event.target.value)}><option value="tracked">Tracked universe</option><option value="exchange" disabled={provider === 'yahoo'}>Full NSE cash equities</option></select><select className="select-dark" aria-label="Market breadth auto refresh" value={refreshSeconds} onChange={event => setRefreshSeconds(normalizeMarketWidgetRefreshInterval(event.target.value, provider))}>{MARKET_WIDGET_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 300}>{value === 0 ? 'Auto off' : value / 60 + ' min'}</option>)}</select><button onClick={() => refresh()} disabled={loading}>{loading ? 'Refreshing…' : 'Refresh data'}</button></div>
    </div>
    {error && <div className="breadth-error">{error}</div>}
    <section className="breadth-health panel">
      <div><span className={health?.status === 'CONNECTED' ? 'health-dot healthy' : 'health-dot'}/><b>{health?.status || 'CHECKING'}</b><small>{health?.provider || provider} · NIFTY 50 candle probe · {health?.request_latency_ms == null ? 'latency —' : `${fmt(health.request_latency_ms)} ms`}</small></div>
      <div><small>Latest candle · age {health?.last_candle_age_seconds == null ? '—' : `${fmt(health.last_candle_age_seconds)} s`}</small><b>{health?.last_candle_at ? new Date(health.last_candle_at).toLocaleString('en-IN') : '—'}</b></div>
      <div><small>Shared V3 stream · {provider === 'upstox' ? liveFeedFreshness : 'NOT USED'}</small><b>{provider === 'upstox' ? liveFeedStatus + ' · ' + freshTickCount + ' fresh instruments' : 'Yahoo REST snapshots'}</b></div>
      <p>{health?.freshness_note || health?.detail || 'Checking selected-provider connection and returned timestamp.'} Breadth and sector aggregates remain provider REST snapshots; the shared WebSocket ticks are shown separately and are not used to fabricate aggregate counts.</p>
    </section>
    <section className="breadth-grid">
      {tiles.map(([label, value]) => <article className="panel breadth-stat" key={label}><small>{label}</small><strong>{value == null ? '—' : typeof value === 'number' ? fmt(value) : value}</strong></article>)}
    </section>
    {lastUpdatedAt && <p className={'breadth-freshness ' + (freshness.isStale ? 'stale' : '')}>{freshness.isStale ? 'STALE SNAPSHOT' : 'SNAPSHOT UPDATED'} · {freshness.ageSeconds ?? '—'}s ago · {lastUpdatedAt.toLocaleTimeString('en-IN')}</p>}
    {breadth && <p className="breadth-note">{breadth.scope_note}{breadth.scope === 'FULL_NSE_CASH_EQUITY' ? ' 52-week high/low levels are not provided by this quote snapshot; day-high/day-low counts are shown instead.' : ''}</p>}
    <section className="panel breadth-heatmap">
      <div className="breadth-panel-heading"><div><h3>Sector performance</h3><p>Equal-weighted average of available tracked stocks; not an official sector index.</p></div><small>{sectors?.source || provider}</small></div>
      {!sectors?.sectors?.length ? <div className="breadth-empty">{loading ? 'Loading sector data…' : 'No sector data available from this provider.'}</div> : sectors.sectors.map(sector => {
        const positive = sector.average_change_percent >= 0;
        const width = Math.min(100, Math.abs(sector.average_change_percent) * 12);
        return <div className="sector-heat-row" key={sector.sector}>
          <div className="sector-heat-label"><b>{sector.sector}</b><small>{sector.constituent_count} tracked · {sector.advancers} up / {sector.decliners} down</small></div>
          <div className="sector-heat-track"><i className={positive ? 'positive' : 'negative'} style={{ width: `${width}%` }}/></div>
          <strong className={positive ? 'positive-text' : 'negative-text'}>{positive ? '+' : ''}{fmt(sector.average_change_percent)}%</strong>
          <div className="sector-heat-names"><span>Leaders: {(sector.leaders || []).map(item => item.symbol).join(', ') || '—'}</span><span>Laggards: {(sector.laggards || []).map(item => item.symbol).join(', ') || '—'}</span></div>
        </div>;
      })}
    </section>
    <section className="panel breadth-heatmap">
      <div className="breadth-panel-heading">
        <div><h3>20-session market internals</h3><p>Daily breakout breadth, relative strength versus NIFTY 50 and volume expansion.</p></div>
        <small>{internals?.source || provider} · {internals?.coverage?.eligible ?? 0}/{internals?.coverage?.requested ?? 0} eligible</small>
      </div>
      {!internals ? <div className="breadth-empty">{loading ? 'Calculating from provider daily candles…' : 'Extended market internals are unavailable for this provider.'}</div> : <>
        <div className="breadth-grid">
          <article className="panel breadth-stat"><small>NEW 20-SESSION HIGHS</small><strong>{fmt(internals.new_20_session_highs)}</strong></article>
          <article className="panel breadth-stat"><small>NEW 20-SESSION LOWS</small><strong>{fmt(internals.new_20_session_lows)}</strong></article>
          <article className="panel breadth-stat"><small>VOLUME SURGES ≥ 1.5×</small><strong>{fmt(internals.volume_surge_1_5x_count)}</strong></article>
          <article className="panel breadth-stat"><small>UP-VOLUME SHARE</small><strong>{internals.up_volume_share_percent == null ? '—' : fmt(internals.up_volume_share_percent) + '%'}</strong></article>
          <article className="panel breadth-stat"><small>NIFTY 20-SESSION RETURN</small><strong>{internals.benchmark_change_20_session_percent == null ? '—' : fmt(internals.benchmark_change_20_session_percent) + '%'}</strong></article>
          <article className="panel breadth-stat"><small>ELIGIBLE SYMBOLS</small><strong>{fmt(internals.eligible_symbols)}</strong></article>
        </div>
        <p className="breadth-note">{internals.method} {internals.caveat}</p>
        <div className="table-scroll">
          <table className="stock-table wide-table">
            <thead><tr><th>SYMBOL</th><th>20-SESSION RETURN</th><th>RELATIVE STRENGTH VS NIFTY</th><th>VOLUME / 20D AVG</th><th>20D HIGH</th><th>20D LOW</th></tr></thead>
            <tbody>{(internals.results || []).map(row => <tr key={row.symbol}>
              <td><b>{row.symbol}</b></td>
              <td className={row.change_20_session_percent >= 0 ? 'positive-text' : 'negative-text'}>{fmt(row.change_20_session_percent)}%</td>
              <td className={row.relative_strength_vs_nifty_percent == null ? '' : row.relative_strength_vs_nifty_percent >= 0 ? 'positive-text' : 'negative-text'}>{row.relative_strength_vs_nifty_percent == null ? '—' : (row.relative_strength_vs_nifty_percent > 0 ? '+' : '') + fmt(row.relative_strength_vs_nifty_percent) + '%'}</td>
              <td>{row.volume_vs_previous_20_session_average == null ? '—' : fmt(row.volume_vs_previous_20_session_average) + '×'}</td>
              <td>{row.new_20_session_high ? 'YES' : '—'}</td>
              <td>{row.new_20_session_low ? 'YES' : '—'}</td>
            </tr>)}</tbody>
          </table>
        </div>
        {internals.errors?.length > 0 && <p className="breadth-note">{internals.errors.length} symbol(s) had insufficient candles or provider errors. Missing values are not estimated.</p>}
      </>}
    </section>
  </div>;
}