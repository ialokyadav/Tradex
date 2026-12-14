import React, { useEffect, useState } from 'react';
import './market-breadth.css';

const API = import.meta.env.VITE_API_BASE || '';
const fmt = value => value == null ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });

export default function MarketBreadth({ provider = 'upstox' }) {
  const [breadth, setBreadth] = useState(null);
  const [sectors, setSectors] = useState(null);
  const [health, setHealth] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function refresh() {
    setLoading(true);
    setError('');
    const requests = [
      fetch(`${API}/api/market/breadth/?provider=${encodeURIComponent(provider)}`).then(async response => {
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
    ];
    const [breadthResult, sectorResult, healthResult] = await Promise.allSettled(requests);
    if (breadthResult.status === 'fulfilled') setBreadth(breadthResult.value);
    else setBreadth(null);
    if (sectorResult.status === 'fulfilled') setSectors(sectorResult.value);
    else setSectors(null);
    if (healthResult.status === 'fulfilled') setHealth(healthResult.value);
    else setHealth({ status: 'UNAVAILABLE', detail: healthResult.reason?.message || 'Provider health probe failed.' });
    const failures = [breadthResult, sectorResult].filter(item => item.status === 'rejected');
    if (failures.length) setError(failures.map(item => item.reason?.message).join(' · '));
    setLoading(false);
  }

  useEffect(() => { refresh(); }, [provider]);

  const tiles = [
    ['ADVANCERS', breadth?.advancers],
    ['DECLINERS', breadth?.decliners],
    ['UNCHANGED', breadth?.unchanged],
    ['NET ADVANCES', breadth?.net_advances],
    ['ADVANCE / DECLINE', breadth?.advance_decline_ratio],
    ['ADVANCERS SHARE', breadth?.advance_share_percent == null ? null : `${fmt(breadth.advance_share_percent)}%`],
  ];

  return <div className="breadth-workspace">
    <div className="breadth-heading">
      <div><span>MARKET INTERNALS</span><h2>Market Breadth & Sector Heatmap</h2><p>Live calculations from the selected provider's returned tracked-stock universe.</p></div>
      <button onClick={refresh} disabled={loading}>{loading ? 'Refreshing…' : 'Refresh data'}</button>
    </div>
    {error && <div className="breadth-error">{error}</div>}
    <section className="breadth-health panel">
      <div><span className={health?.status === 'CONNECTED' ? 'health-dot healthy' : 'health-dot'}/><b>{health?.status || 'CHECKING'}</b><small>{health?.provider || provider} · NIFTY 50 candle probe</small></div>
      <div><small>Latest candle</small><b>{health?.last_candle_at ? new Date(health.last_candle_at).toLocaleString('en-IN') : '—'}</b></div>
      <p>{health?.freshness_note || health?.detail || 'Checking selected-provider connection and returned timestamp.'}</p>
    </section>
    <section className="breadth-grid">
      {tiles.map(([label, value]) => <article className="panel breadth-stat" key={label}><small>{label}</small><strong>{value == null ? '—' : typeof value === 'number' ? fmt(value) : value}</strong></article>)}
    </section>
    {breadth && <p className="breadth-note">{breadth.scope_note}</p>}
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
  </div>;
}
