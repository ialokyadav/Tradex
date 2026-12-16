import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity, ArrowDownRight, ArrowUpRight, BarChart3, Bell, BookOpen, Bookmark,
  ChevronDown, CircleHelp, Clock3, Crosshair, LayoutDashboard, LogIn, Menu, Search,
  Settings2, ShieldCheck, SlidersHorizontal, Sparkles, X, Zap, Home, TrendingUp,
  Users, BrainCircuit, CalendarDays, LayoutGrid
} from 'lucide-react';
import PriceChart from './components/PriceChart';
import StockTable from './components/StockTable';
import SmartMoneyScanner from './features/smc/SmartMoneyScanner';
import OptionsTerminal from './features/options/OptionsTerminal';
import MarketBreadth from './features/market/MarketBreadth';
import { MarketDataProvider, useMarketData } from './features/market/MarketDataContext';
import { applyLiveTickToSnapshot, isFreshMarketTick } from './features/market/marketDataUtils.js';
import { DASHBOARD_REFRESH_OPTIONS, getDashboardSnapshotFreshness, normalizeDashboardRefreshInterval } from './features/market/dashboardRefreshPolicy.js';
import { hasFreshWatchlistAlertPrice, shouldTriggerWatchlistAlert, sortWatchlistStocks } from './features/market/watchlistUtils.js';
import { appendActivityEvent, clearActivityEvents, filterActivityEvents, readActivityEvents } from './features/market/localActivityLog.js';


function MarketStreamPanel({ provider, user }) {
  const { worker, status, ticks, error, freshness, tickAgeSeconds, freshTickCount } = useMarketData();
  const heartbeatDate = worker?.last_heartbeat_at ? new Date(worker.last_heartbeat_at) : null;
  const statusLabel = status === 'LIVE'
    ? (freshness === 'RECENT TICK' ? 'LIVE TICKS RECEIVED' : freshness === 'STALE' ? 'STALE TICKS' : 'WAITING FOR TICKS')
    : ({
    SUBSCRIBED: 'SUBSCRIBED · WAITING FOR TICKS',
    SUBSCRIBING: 'SUBSCRIBING',
    AUTHENTICATING: 'AUTHENTICATING',
    CONNECTED: 'UPSTREAM CONNECTED',
    CONNECTING: 'WORKER CONNECTING',
    RECONNECTING: 'RECONNECTING',
    NOT_RUNNING: 'WORKER NOT RUNNING',
    DISCONNECTED: 'BROWSER DISCONNECTED',
    SIGN_IN_REQUIRED: 'SIGN IN REQUIRED',
    UNSUPPORTED_PROVIDER: 'UPSTOX ONLY',
    STATUS_UNAVAILABLE: 'STATUS UNAVAILABLE',
    AUTH_FAILED: 'AUTHENTICATION FAILED',
  }[status] || status);

  const visibleTicks = Object.values(ticks).filter(tick => isFreshMarketTick(tick)).slice(0, 20);
  return <section className="panel institution-panel market-stream-panel">
    <div className="panel-heading">
      <div><h3>Upstox live market stream</h3><p>One shared, authenticated V3 feed for TradeX workspaces</p></div>
      <span className={status === 'LIVE' && freshness === 'RECENT TICK' ? 'side-pill bullish' : 'side-pill'}>{statusLabel}</span>
    </div>
    {provider !== 'upstox' ? <div className="options-empty">Yahoo Finance is the selected REST/snapshot provider. Switch to Upstox to receive the V3 WebSocket feed.</div>
      : !user || !localStorage.getItem('tradex_token') ? <div className="options-empty">Sign in to TradeX to subscribe to the allow-listed market stream.</div>
      : <div className="options-empty">
        {worker?.status === 'CONNECTED' ? 'Upstream worker connected. All subscribed TradeX workspaces share this browser connection.' : 'Start the Redis-backed Upstox worker to receive real-time ticks. REST market data remains separately labelled.'}
        {error && <p>{error}</p>}
        {worker?.last_error && <small>Worker: {worker.last_error}</small>}
      </div>}
    {visibleTicks.length > 0 && <div className="options-kpis">
      {visibleTicks.map(tick => <div key={tick.instrument_key}>
        <small>{tick.instrument_key.split('|').slice(-1)[0]}</small>
        <b>{tick.ltp == null ? '—' : '₹' + Number(tick.ltp).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</b>
        <small>{tick.exchange_timestamp ? new Date(tick.exchange_timestamp).toLocaleTimeString('en-IN') : 'Timestamp unavailable'}</small>
        {tick.open_interest != null && <small>OI {Number(tick.open_interest).toLocaleString('en-IN')}</small>}
      </div>)}
    </div>}
    <small className="local-note">Feed freshness: {freshness}{tickAgeSeconds == null ? '' : ' · ' + tickAgeSeconds + 's ago'} · Fresh instruments: {freshTickCount} · Last heartbeat: {heartbeatDate && Number.isFinite(heartbeatDate.getTime()) ? heartbeatDate.toLocaleTimeString('en-IN') : 'Unavailable'} · Count: {worker?.tick_count ?? 0}. A connected socket is not proof of a recent tick. No market values are fabricated.</small>
  </section>;
}

function MultiChartWorkspace({ stocks, provider }) {
  const [linkedRange, setLinkedRange] = useState('15m');
  const [syncCrosshairTime, setSyncCrosshairTime] = useState(null);
  const [layout, setLayout] = useState(() => localStorage.getItem('tradex_multi_chart_layout') === '4' ? 4 : 2);
  const [symbols, setSymbols] = useState(() => {
    try { return JSON.parse(localStorage.getItem('tradex_multi_chart_symbols') || '[]'); }
    catch { return []; }
  });

  useEffect(() => {
    if (!stocks.length) return;
    setSymbols(current => {
      const available = new Set(stocks.map(item => item.symbol));
      const retained = current.filter(symbol => available.has(symbol));
      const defaults = stocks.slice(0, 4).map(item => item.symbol);
      const next = [...retained, ...defaults.filter(symbol => !retained.includes(symbol))].slice(0, 4);
      return next.length === current.length && next.every((value, index) => value === current[index]) ? current : next;
    });
  }, [stocks]);

  useEffect(() => {
    try {
      localStorage.setItem('tradex_multi_chart_layout', String(layout));
      localStorage.setItem('tradex_multi_chart_symbols', JSON.stringify(symbols));
    } catch { /* Browser storage may be disabled. */ }
  }, [layout, symbols]);

  const visibleSymbols = symbols.slice(0, layout);
  return <section className="workspace-section multi-chart-workspace">
    <div className="section-row">
      <div className="section-caption"><span className="section-number">01</span><div><h2>Multi-chart workspace</h2><p>Compare provider-backed instruments side by side. Timeframe changes are synchronized; drawings and indicators remain symbol-specific.</p></div></div>
      <div className="filter-pills">
        {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} className={linkedRange === value ? 'active' : ''} onClick={() => setLinkedRange(value)}>{value}</button>)}
        <button className={layout === 2 ? 'active' : ''} onClick={() => setLayout(2)}>2 charts</button>
        <button className={layout === 4 ? 'active' : ''} onClick={() => setLayout(4)}>4 charts</button>
        <button onClick={() => setSyncCrosshairTime(null)} disabled={!syncCrosshairTime}>Clear crosshair</button>
      </div>
    </div>
    {!stocks.length ? <div className="empty-state">No provider-backed instruments are available for charting.</div> :
      <div className="multi-chart-grid">
        {Array.from({ length: layout }, (_, index) => {
          const symbol = visibleSymbols[index] || stocks[index % stocks.length]?.symbol;
          const stock = stocks.find(item => item.symbol === symbol) || stocks[0];
          return <section className="panel chart-panel" key={'multi-chart-' + index}>
            <div className="panel-heading"><div><h3>Chart {index + 1}</h3><p>{stock.symbol} · {provider.toUpperCase()}</p></div>
              <select className="select-dark" value={stock.symbol} onChange={event => setSymbols(current => {
                const next = [...current];
                next[index] = event.target.value;
                return next;
              })}>{stocks.map(item => <option key={item.symbol} value={item.symbol}>{item.symbol}</option>)}</select>
            </div>
            <PriceChart stock={stock} provider={provider} linkedRange={linkedRange} onLinkedRangeChange={setLinkedRange} syncCrosshairTime={syncCrosshairTime} onSyncCrosshairTimeChange={setSyncCrosshairTime}/>
          </section>;
        })}
      </div>}
    <p className="local-note">Chart selections and layout are saved in this browser. Data remains tied to the selected Upstox or Yahoo provider; no synthetic candles are used.</p>
  </section>;
}

function MarketStateSync({ stocks, setStocks, selected, setSelected, provider }) {
  const { ticks, tickAgeSeconds } = useMarketData();
  useEffect(() => {
    if (provider !== 'upstox') return;
    const applyTick = item => applyLiveTickToSnapshot(
      item,
      item?.instrument_key ? ticks[item.instrument_key] : null,
    );
    setStocks(current => {
      let changed = false;
      const next = current.map(item => {
        const updated = applyTick(item);
        if (updated !== item) changed = true;
        return updated;
      });
      return changed ? next : current;
    });
    setSelected(current => current ? applyTick(current) : current);
  }, [ticks, tickAgeSeconds, stocks, selected, provider, setStocks, setSelected]);
  return null;
}




function WatchlistAlertSync({ stocks, watchlistAlerts, setWatchlistAlerts, provider, updatedAt, marketSource, notifiedAlertsRef, logActivity }) {
  const { ticks } = useMarketData();
  useEffect(() => {
    const snapshotAgeSeconds = Math.max(0, Math.floor((Date.now() - updatedAt.getTime()) / 1000));
    const snapshotFresh = stocks.length > 0
      && snapshotAgeSeconds <= (provider === 'yahoo' ? 900 : 90)
      && marketSource !== 'stale'
      && marketSource !== 'unavailable';
    const currentPrices = new Map(stocks.map(stock => [stock.symbol, Number(stock.price)]));
    const stockBySymbol = new Map(stocks.map(stock => [stock.symbol, stock]));
    const triggered = watchlistAlerts.filter(alert => {
      const stock = stockBySymbol.get(alert.symbol);
      const tick = stock?.instrument_key ? ticks[stock.instrument_key] : null;
      if (!hasFreshWatchlistAlertPrice({ provider, snapshotFresh, receivedAt: tick?.received_at })) return false;
      return shouldTriggerWatchlistAlert(alert, currentPrices.get(alert.symbol));
    });
    if (!triggered.length) return;
    const triggeredAt = new Date().toISOString();
    setWatchlistAlerts(current => current.map(alert => {
      const match = triggered.find(item => item.id === alert.id);
      if (!match) return alert;
      return { ...alert, triggeredAt, triggeredPrice: currentPrices.get(alert.symbol), enabled: false };
    }));
    triggered.forEach(alert => {
      if (notifiedAlertsRef.current.has(alert.id)) return;
      notifiedAlertsRef.current.add(alert.id);
      logActivity('alert', 'Local price alert triggered', { symbol: alert.symbol, direction: alert.direction, target_price: Number(alert.targetPrice) });
      try {
        if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
          new Notification('TradeX price alert', {
            body: `${alert.symbol} crossed your ${alert.direction} target of ₹${Number(alert.targetPrice).toFixed(2)}.`,
          });
        }
      } catch { /* Browser notifications are optional; the alert remains recorded in the workspace. */ }
    });
  }, [stocks, watchlistAlerts, provider, ticks, updatedAt, marketSource, setWatchlistAlerts, notifiedAlertsRef, logActivity]);
  return null;
}

const API = import.meta.env.VITE_API_BASE || '';
const navItems = [
  { id: 'landing', label: 'Website home', icon: Home, group: 'WEBSITE' },
  { id: 'overview', label: 'Overview', icon: LayoutDashboard, group: 'WORKSPACE' },
  { id: 'marketbreadth', label: 'Market Breadth', icon: BarChart3, group: 'WORKSPACE' },
  { id: 'multicharts', label: 'Multi-chart', icon: LayoutGrid, group: 'WORKSPACE' },
  { id: 'activity', label: 'Activity & diagnostics', icon: Activity, group: 'WORKSPACE' },
  { id: 'marketcalendar', label: 'Market Calendar', icon: CalendarDays, group: 'WORKSPACE' },
  { id: 'orderblocks', label: 'Order blocks', icon: Crosshair, group: 'WORKSPACE' },
  { id: 'smc', label: 'Smart Money Engine', icon: BrainCircuit, group: 'WORKSPACE' },
  { id: 'options', label: 'Options Terminal', icon: TrendingUp, group: 'WORKSPACE' },
  { id: 'liquidity', label: 'Liquidity board', icon: Activity, group: 'WORKSPACE' },
  { id: 'xray', label: 'Market X-Ray', icon: BarChart3, group: 'WORKSPACE' },
  { id: 'institutional', label: 'Institutional flow', icon: Users, group: 'WORKSPACE' },
  { id: 'watchlist', label: 'My watchlist', icon: Bookmark, group: 'PERSONAL' },
  { id: 'journal', label: 'Trading journal', icon: BookOpen, group: 'PERSONAL' },
];

function money(value) { return `₹${Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`; }
function signed(value) { return `${value > 0 ? '+' : ''}${Number(value).toFixed(2)}%`; }

function StatCard({ item }) {
  const up = item.change >= 0;
  return <div className="index-card">
    <div className="index-top"><span>{item.symbol}</span><span className="index-label">{item.label}</span></div>
    <div className="index-value">{Number(item.value).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</div>
    <div className={`index-change ${up ? 'up' : 'down'}`}>{up ? <ArrowUpRight size={14}/> : <ArrowDownRight size={14}/>} {signed(item.change)} <span>today</span></div>
    <div className={`sparkline ${up ? 'spark-up' : 'spark-down'}`}><svg viewBox="0 0 120 30" preserveAspectRatio="none"><path d={up ? 'M0 23 C12 20 17 22 27 16 S45 17 55 12 S70 17 80 9 S101 11 120 3' : 'M0 4 C12 7 17 5 27 12 S45 8 55 16 S70 12 80 20 S101 17 120 27'}/></svg></div>
  </div>;
}

function SectorCards({ sectors }) {
  return <section className="panel sector-panel"><div className="panel-heading"><div><h3>Sector pulse</h3><p>Where the momentum is flowing</p></div><span className="subtle-link">VIEW ALL <ArrowUpRight size={13}/></span></div><div className="sector-grid">{sectors.slice(0, 6).map(s => <div className="sector-tile" key={s.name}><div className="sector-top"><span>{s.name}</span><b className={s.change >= 0 ? 'up' : 'down'}>{signed(s.change)}</b></div><div className="sector-track"><i className={s.change >= 0 ? 'positive' : 'negative'} style={{ width: `${s.strength}%` }}/></div><small>{s.leaders}</small></div>)}</div></section>;
}

function ZoneCard({ stock }) {
  const bullish = stock.side !== 'bearish';
  return <div className="zone-card">
    <div className="zone-card-heading"><div><span className={`zone-status ${bullish ? 'bull' : 'bear'}`}>{bullish ? 'BULLISH MOMENTUM BIAS' : 'BEARISH MOMENTUM BIAS'}</span><h4>{stock.symbol}</h4></div><span className="zone-score">{stock.strength}<small>/ 100</small></span></div>
    <div className="zone-level"><span>Resistance</span><b>{money(stock.high)}</b></div>
    <div className="zone-level active"><span>Indicative reference band</span><b>{money(stock.low * 1.003)} — {money(stock.low * 1.006)}</b></div>
    <div className="zone-level"><span>Support</span><b>{money(stock.low)}</b></div>
    <div className="zone-level"><span>Liquidity below</span><b>{money(stock.low * 0.994)}</b></div>
    <p className="zone-note"><Sparkles size={13}/> {stock.signal} · Price-action heuristic</p>
  </div>;
}

function SmartMoneyPanel({ stock, provider }) {
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [flow, setFlow] = useState(null);
  const [flowError, setFlowError] = useState('');

  useEffect(() => {
    let active = true;
    async function loadStructure() {
      setLoading(true);
      try {
        const response = await fetch(API + "/api/smc/analyze/" + encodeURIComponent(stock.symbol) + "/?interval=15min&provider=" + encodeURIComponent(provider) + "&outputsize=180");
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || 'Market structure feed unavailable.');
        if (active) { setAnalysis(payload); setError(''); }
      } catch (requestError) {
        if (active) setError(requestError.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    setAnalysis(null);
    loadStructure();
    const timer = setInterval(loadStructure, 60000);
    return () => { active = false; clearInterval(timer); };
  }, [stock.symbol, provider]);

  useEffect(() => {
    let active = true;
    setFlow(null);
    if (provider !== 'upstox') {
      setFlowError('Yahoo Finance does not provide exchange order-book depth. Switch to Upstox to view bid/ask levels.');
      return () => { active = false; };
    }
    async function loadOrderFlow() {
      try {
        const response = await fetch(API + "/api/market/order-flow/" + encodeURIComponent(stock.symbol) + "/?provider=" + encodeURIComponent(provider));
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || 'Order-book snapshot unavailable.');
        if (active) { setFlow(payload); setFlowError(''); }
      } catch (requestError) {
        if (active) setFlowError(requestError.message);
      }
    }
    loadOrderFlow();
    const timer = setInterval(loadOrderFlow, 15000);
    return () => { active = false; clearInterval(timer); };
  }, [stock.symbol, provider]);

  const zones = analysis?.order_blocks || [];
  const breaks = (analysis?.structure_breaks || []).slice(-4).reverse();
  const gaps = (analysis?.fair_value_gaps || []).slice(-4).reverse();
  const sweeps = (analysis?.liquidity_sweeps || []).slice(-4).reverse();
  const liquidityPools = (analysis?.liquidity_pools || []).slice(-4).reverse();
  const dealingRange = analysis?.dealing_range || {};
  const sessionLiquidity = analysis?.session_liquidity || {};
  const price = value => money(value);
  const bidShare = flow?.depth_imbalance_percent == null
    ? 50
    : Math.max(0, Math.min(100, 50 + flow.depth_imbalance_percent / 2));

  return <section className="panel smart-money-panel">
    <div className="panel-heading">
      <div><h3>Smart Money Map · {stock.symbol}</h3><p>Price-action evidence from the selected 15-minute candle feed</p></div>
      <span className="smart-trend">{loading ? 'ANALYSING' : (analysis?.summary?.trend || 'UNKNOWN').toUpperCase()}</span>
    </div>
    {error && <div className="data-notice sample"><span>STRUCTURE FEED</span>{error}</div>}
    {loading && !analysis ? <div className="empty-state">Calculating order blocks and market structure…</div> : analysis && <>
      <div className="smart-money-grid">
        <article className="smart-signal-card">
          <div><b>ORDER BLOCKS</b><span>{zones.length} candidates</span></div>
          {zones.length ? zones.slice(-3).reverse().map((zone, i) => <p key={"ob-" + zone.index + "-" + i}><i className={zone.side === 'bullish' ? 'smart-bull-dot' : 'smart-bear-dot'}/><strong>{zone.side.toUpperCase()}</strong><span>{price(zone.low)} – {price(zone.high)}</span><em>{zone.status}</em></p>) : <small>No qualifying zones in this candle window.</small>}
        </article>
        <article className="smart-signal-card">
          <div><b>STRUCTURE BREAKS</b><span>BOS / CHoCH</span></div>
          {breaks.length ? breaks.map((event, i) => <p key={"br-" + event.index + "-" + i}><i className={event.side === 'bullish' ? 'smart-bull-dot' : 'smart-bear-dot'}/><strong>{event.type}</strong><span>{price(event.level)}</span><em>{event.side}</em></p>) : <small>No confirmed swing break in this candle window.</small>}
        </article>
        <article className="smart-signal-card">
          <div><b>FAIR VALUE GAPS</b><span>3-candle imbalance</span></div>
          {gaps.length ? gaps.map((gap, i) => <p key={"gap-" + gap.index + "-" + i}><i className="smart-gap-dot"/><strong>{gap.side.toUpperCase()}</strong><span>{price(gap.low)} – {price(gap.high)}</span><em>FVG</em></p>) : <small>No gaps detected in this candle window.</small>}
        </article>
        <article className="smart-signal-card">
          <div><b>LIQUIDITY SWEEPS</b><span>Wick through and close back</span></div>
          {sweeps.length ? sweeps.map((event, i) => <p key={"sw-" + event.index + "-" + i}><i className="smart-sweep-dot"/><strong>{event.side.includes('buy') ? 'BSL' : 'SSL'}</strong><span>{price(event.level)}</span><em>SWEEP</em></p>) : <small>No qualifying liquidity sweep in this candle window.</small>}
        </article>
        <article className="smart-signal-card">
          <div><b>EQUAL HIGHS / LOWS</b><span>Potential resting liquidity pools</span></div>
          {liquidityPools.length ? liquidityPools.map((pool, i) => <p key={"pool-" + pool.type + "-" + i}><i className="smart-sweep-dot"/><strong>{pool.type === 'EQUAL_HIGHS' ? 'EQH' : 'EQL'}</strong><span>{price(pool.level)}</span><em>{pool.status} · {pool.touches} touches</em></p>) : <small>No confirmed equal-high/low pool in this candle window.</small>}
          <div className="depth-pressure-row"><span>Dealing range</span><strong>{dealingRange.zone ? dealingRange.zone.toUpperCase() : 'UNAVAILABLE'}</strong></div>
          <div className="depth-pressure-row"><span>Low / EQ / High</span><strong>{dealingRange.low == null ? '—' : price(dealingRange.low) + ' / ' + price(dealingRange.equilibrium) + ' / ' + price(dealingRange.high)}</strong></div>
          <small>{dealingRange.position_pct == null ? 'Not enough confirmed swing points.' : 'Price location: ' + dealingRange.position_pct + '% of recent range.'}</small>
          <div className="depth-pressure-row"><span>Today session H / L</span><strong>{sessionLiquidity.current_session ? price(sessionLiquidity.current_session.high) + ' / ' + price(sessionLiquidity.current_session.low) : 'Unavailable'}</strong></div>
          <div className="depth-pressure-row"><span>Previous session H / L</span><strong>{sessionLiquidity.previous_session ? price(sessionLiquidity.previous_session.high) + ' / ' + price(sessionLiquidity.previous_session.low) : 'Unavailable'}</strong></div>
          <div className="depth-pressure-row"><span>15m opening range</span><strong>{sessionLiquidity.opening_range_15m ? price(sessionLiquidity.opening_range_15m.high) + ' / ' + price(sessionLiquidity.opening_range_15m.low) : 'Unavailable'}</strong></div>
          <small>{sessionLiquidity.previous_session_sweeps?.length ? sessionLiquidity.previous_session_sweeps.length + ' previous-session liquidity sweep candidate(s).' : sessionLiquidity.reason || 'No previous-session sweep detected in the latest session.'}</small>
        </article>
        <article className="smart-signal-card smart-orderflow-card">
          <div><b>LIVE ORDER-BOOK PRESSURE</b><span>Upstox depth snapshot · refreshes every 15s</span></div>
          {flow ? <>
            <div className="depth-pressure-row"><span>Bid quantity</span><strong>{Number(flow.total_bid_quantity || 0).toLocaleString('en-IN')}</strong></div>
            <div className="depth-pressure-track"><i style={{ width: bidShare + '%' }}/></div>
            <div className="depth-pressure-row"><span>Ask quantity</span><strong>{Number(flow.total_ask_quantity || 0).toLocaleString('en-IN')}</strong></div>
            <div className="depth-ladder">
              <div><b>BID LEVELS</b>{(flow.buy_levels || []).map((level, i) => <p key={"bid-" + i}><span>{money(level.price)}</span><strong>{Number(level.quantity).toLocaleString('en-IN')}</strong></p>)}</div>
              <div><b>ASK LEVELS</b>{(flow.sell_levels || []).map((level, i) => <p key={"ask-" + i}><span>{money(level.price)}</span><strong>{Number(level.quantity).toLocaleString('en-IN')}</strong></p>)}</div>
            </div>
            <p className="depth-interpretation">{flow.interpretation} · {flow.depth_imbalance_percent == null ? '—' : flow.depth_imbalance_percent + '%'}</p>
            <small>Volume: {Number(flow.volume || 0).toLocaleString('en-IN')} · OI change: {flow.open_interest_change == null ? 'Not available for this instrument' : Number(flow.open_interest_change).toLocaleString('en-IN')}</small>
          </> : <small>{flowError || 'Waiting for the first order-book snapshot…'}</small>}
        </article>
      </div>
      <p className="smart-money-disclaimer"><Sparkles size={13}/> {analysis.disclaimer} Order-book depth shows displayed resting orders, not who placed them; bids and asks can be cancelled. This is not a live institutional order tape.</p>
    </>}
  </section>;
}

function InstitutionalActivityPage() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [dealType, setDealType] = useState('bulk');

  async function loadActivity() {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(`${API}/api/market/institutional/`);
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || 'Unable to load exchange activity.');
      setData(payload);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadActivity(); }, []);

  const flows = data?.flows;
  const positions = data?.participant_positions;
  const deals = data?.deals;
  const flowRows = flows?.rows || [];
  const selectedDeals = deals?.[dealType] || [];

  return <>
    <div className="section-row"><div className="section-caption"><span className="section-number">01</span><div><h2>Exchange-published activity</h2><p>Daily institutional flows, participant positioning and disclosed large deals</p></div></div><button className="refresh-btn" onClick={loadActivity}><Activity size={14}/> Refresh</button></div>
    {error && <div className="data-notice sample"><span>FEED ERROR</span>{error}</div>}
    {loading && !data && <div className="empty-state">Loading exchange data…</div>}
    {data && <>
      <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>FII / DII cash-market flows</h3><p>Daily net buying and selling · ₹ crore · {flows?.as_of || 'No date reported'}</p></div><a className="subtle-link" href={flows?.source_url} target="_blank" rel="noreferrer">NSE SOURCE <ArrowUpRight size={13}/></a></div>
        {flows?.error ? <div className="empty-state">{flows.error}</div> : <div className="institution-flow-grid">{flowRows.map(row => <article className="institution-flow-card" key={row.category}><div><span>{row.category}</span><small>{row.date}</small></div><strong className={row.net_value >= 0 ? 'up' : 'down'}>{row.net_value >= 0 ? '+' : ''}₹{Number(row.net_value).toLocaleString('en-IN', { maximumFractionDigits: 2 })} Cr</strong><small>Buy ₹{Number(row.buy_value).toLocaleString('en-IN', { maximumFractionDigits: 2 })} Cr · Sell ₹{Number(row.sell_value).toLocaleString('en-IN', { maximumFractionDigits: 2 })} Cr</small></article>)}</div>}
      </section>

      <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>F&O participant positions</h3><p>Latest NSE end-of-day open interest · contracts · {positions?.as_of || 'No date reported'}</p></div><a className="subtle-link" href={positions?.source_url} target="_blank" rel="noreferrer">NSE SOURCE <ArrowUpRight size={13}/></a></div>
        {positions?.error ? <div className="empty-state">{positions.error}</div> : <div className="table-scroll"><table className="stock-table wide-table"><thead><tr><th>PARTICIPANT</th><th>TOTAL LONG</th><th>TOTAL SHORT</th><th>NET POSITION</th><th>FUTURE INDEX L/S</th><th>FUTURE STOCK L/S</th></tr></thead><tbody>{(positions?.rows || []).filter(row => row.participant !== 'TOTAL').map(row => <tr key={row.participant}><td><b>{row.participant}</b></td><td className="mono">{Number(row.total_long).toLocaleString('en-IN')}</td><td className="mono">{Number(row.total_short).toLocaleString('en-IN')}</td><td className={`mono ${row.net_position >= 0 ? 'up' : 'down'}`}>{row.net_position >= 0 ? '+' : ''}{Number(row.net_position).toLocaleString('en-IN')}</td><td className="mono">{Number(row.futures_index_long).toLocaleString('en-IN')} / {Number(row.futures_index_short).toLocaleString('en-IN')}</td><td className="mono">{Number(row.futures_stock_long).toLocaleString('en-IN')} / {Number(row.futures_stock_short).toLocaleString('en-IN')}</td></tr>)}</tbody></table></div>}
      </section>

      <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>Disclosed bulk / block deals</h3><p>Exchange disclosures · {deals?.as_of || 'No date reported'}</p></div><div className="filter-pills"><button className={dealType === 'bulk' ? 'active' : ''} onClick={() => setDealType('bulk')}>Bulk</button><button className={dealType === 'block' ? 'active' : ''} onClick={() => setDealType('block')}>Block</button></div></div>
        {deals?.error ? <div className="empty-state">{deals.error}</div> : selectedDeals.length ? <div className="table-scroll"><table className="stock-table wide-table"><thead><tr><th>SYMBOL</th><th>COMPANY</th><th>CLIENT</th><th>SIDE</th><th>QUANTITY</th><th>AVG PRICE</th></tr></thead><tbody>{selectedDeals.map((deal, index) => <tr key={`${deal.symbol}-${deal.client}-${index}`}><td><b>{deal.symbol}</b></td><td>{deal.company}</td><td>{deal.client}</td><td><span className={`side-pill ${deal.side === 'BUY' ? 'bullish' : 'bearish'}`}>{deal.side}</span></td><td className="mono">{Number(deal.quantity).toLocaleString('en-IN')}</td><td className="mono">₹{Number(deal.price).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</td></tr>)}</tbody></table></div> : <div className="empty-state">No {dealType} deals were reported for this date.</div>}
        <div className="institution-footnote"><a href={deals?.source_url} target="_blank" rel="noreferrer">View exchange disclosures <ArrowUpRight size={12}/></a> Deal disclosures show reported transactions, not complete investor holdings or real-time positions.</div>
      </section>
      <p className="local-note"><ShieldCheck size={14}/> Exchange data is generally published after the market close. Participant positioning is aggregate open interest, and bulk/block disclosures do not reveal an investor’s full portfolio. This is market context, not investment advice.</p>
    </>}
  </>;
}



function MarketCalendarPage() {
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [calendar, setCalendar] = useState(null);
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function loadCalendar(selectedYear = year) {
    setLoading(true);
    setError('');
    try {
      const [calendarResponse, sessionResponse] = await Promise.all([
        fetch(API + '/api/market/calendar/?year=' + encodeURIComponent(selectedYear)),
        fetch(API + '/api/market/session-status/'),
      ]);
      const calendarData = await calendarResponse.json();
      const sessionData = await sessionResponse.json();
      if (!calendarResponse.ok && calendarResponse.status !== 404) {
        throw new Error(calendarData.detail || 'Unable to load the NSE holiday calendar.');
      }
      setCalendar(calendarData);
      setSession(sessionResponse.ok ? sessionData : null);
    } catch (err) {
      setError(err.message);
      setCalendar(null);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { loadCalendar(year); }, []);

  const statusLabel = session?.status || 'UNAVAILABLE';
  const statusCopy = {
    OPEN: 'Regular NSE session window',
    PRE_OPEN: 'Before regular session',
    CLOSED: 'Regular session is closed',
    SPECIAL_SESSION: 'Special exchange session announced',
    CALENDAR_UNAVAILABLE: 'Published calendar not available',
  }[statusLabel] || 'Session status unavailable';

  return <>
    <div className="section-row">
      <div className="section-caption"><span className="section-number">01</span><div><h2>NSE trading calendar</h2><p>Verified equity and equity-derivatives holidays, special sessions and session estimate</p></div></div>
      <div className="options-toolbar">
        <label>Calendar year <select value={year} onChange={e => { setYear(e.target.value); loadCalendar(e.target.value); }}><option value="2026">2026</option><option value="2027">2027</option></select></label>
        <button className="refresh-btn" onClick={() => loadCalendar()}>Refresh</button>
      </div>
    </div>
    {error && <div className="data-notice sample"><span>CALENDAR ERROR</span>{error}</div>}
    {loading && <div className="empty-state">Loading published NSE calendar…</div>}
    {session && <section className="panel institution-panel">
      <div className="panel-heading"><div><h3>Session estimates · {session.date}</h3><p>{statusCopy} · {session.timezone || 'Asia/Kolkata'} · 09:15–15:30</p></div><b>{statusLabel.replaceAll('_',' ')}</b></div>
      {session.segment_status && <div className="options-kpis">
        <div><small>CASH EQUITY</small><b>{session.segment_status.EQUITY?.status?.replaceAll('_',' ') || 'Unavailable'}</b><small>{session.segment_status.EQUITY?.holiday?.name || session.segment_status.EQUITY?.special_session?.name || 'Calendar / clock estimate'}</small></div>
        <div><small>F&amp;O</small><b>{session.segment_status['F&O']?.status?.replaceAll('_',' ') || 'Unavailable'}</b><small>{session.segment_status['F&O']?.holiday?.name || session.segment_status['F&O']?.special_session?.name || 'Calendar / clock estimate'}</small></div>
      </div>}
      {session.holiday && <p className="options-empty">Cash-equity holiday: {session.holiday.name}</p>}
      {session.special_session && <p className="options-empty">{session.special_session.name}. {session.special_session.note || ''}</p>}
      <small>{session.note || session.detail || 'Session status from published exchange calendar.'}</small>
    </section>}
    {calendar?.status === 'AVAILABLE' && <>
      <div className="options-kpis">
        <div><small>YEAR</small><b>{calendar.year}</b></div>
        <div><small>HOLIDAYS</small><b>{calendar.holidays.length}</b></div>
        <div><small>SPECIAL SESSIONS</small><b>{calendar.special_sessions?.length || 0}</b></div>
        <div><small>TIMEZONE</small><b>{calendar.timezone}</b></div>
      </div>
      <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>Published exchange holidays</h3><p>Equity cash and F&amp;O segments</p></div><a className="subtle-link" href={calendar.source?.url} target="_blank" rel="noreferrer">NSE SOURCE <ArrowUpRight size={13}/></a></div>
        <div className="table-scroll"><table className="stock-table wide-table"><thead><tr><th>DATE</th><th>DAY</th><th>HOLIDAY</th><th>SEGMENTS</th><th>STATUS</th></tr></thead><tbody>{calendar.holidays.map(item=><tr key={item.date}><td className="mono">{item.date}</td><td>{item.weekday}</td><td><b>{item.name}</b></td><td>{item.segments.join(' · ')}</td><td>{item.status}</td></tr>)}</tbody></table></div>
        <p className="local-note">{calendar.disclaimer}</p>
      </section>
      {calendar.special_sessions?.length > 0 && <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>Special sessions</h3><p>Sessions outside the regular weekly timetable</p></div></div>
        {calendar.special_sessions.map(item=><div className="options-toolbar" key={item.date}><b>{item.date} · {item.weekday}</b><span>{item.name}</span><span>{item.timings || 'Separate timing notice required'}</span></div>)}
      </section>}
      <small>Source circulars: {calendar.source?.equity_circular} and {calendar.source?.fo_circular}. Exchange schedules may be revised by subsequent circular.</small>
    </>}
    {calendar?.status === 'NOT_PUBLISHED_IN_THIS_DATASET' && <section className="panel institution-panel"><div className="empty-state"><b>Official holiday list is not loaded for {calendar.year}.</b><p>{calendar.detail}</p><small>Available years: {calendar.available_years?.join(', ') || 'none'}</small></div></section>}
  </>;
}

function LoginModal({ onClose, onLogin }) {
  const [mode, setMode] = useState('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  async function submit(e) {
    e.preventDefault(); setError(''); setLoading(true);
    try {
      const path = mode === 'register' ? '/api/auth/register/' : '/api/auth/login/';
      const payload = mode === 'register' ? { username: email, email, password, first_name: name } : { username: email, password };
      const res = await fetch(`${API}${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || data.error || Object.values(data).flat().join(' ') || 'Unable to authenticate.');
      localStorage.setItem('tradex_token', data.token); localStorage.setItem('tradex_user', data.username || email);
      onLogin(data.username || email); onClose();
    } catch (err) { setError(`${err.message} Start the Django API to enable accounts.`); }
    finally { setLoading(false); }
  }
  return <div className="modal-backdrop" onMouseDown={onClose}><div className="auth-modal" onMouseDown={e => e.stopPropagation()}><button className="modal-close" onClick={onClose}><X size={18}/></button><div className="auth-logo"><span className="brand-mark">T</span><span>Trade<span>X</span></span></div><h2>{mode === 'login' ? 'Welcome back' : 'Create your account'}</h2><p>Access your market workspace from anywhere.</p><form onSubmit={submit}>{mode === 'register' && <label>Your name<input value={name} onChange={e => setName(e.target.value)} required placeholder="Full name"/></label>}<label>Email address<input type="email" value={email} onChange={e => setEmail(e.target.value)} required placeholder="you@example.com"/></label><label>Password<input type="password" value={password} onChange={e => setPassword(e.target.value)} required minLength="8" placeholder="At least 8 characters"/></label>{error && <div className="form-error">{error}</div>}<button className="primary-btn full-btn" disabled={loading}>{loading ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}</button></form><div className="auth-switch">{mode === 'login' ? 'New to TradeX?' : 'Already have an account?'} <button onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setError(''); }}>{mode === 'login' ? 'Create account' : 'Sign in'}</button></div><small className="auth-disclaimer">Your selected market-data provider is available without an account.</small></div></div>;
}


function LandingPage({ onOpenDashboard, onSignIn, indices, stocks, sectors, provider }) {
  const leader = stocks.find(item => item.side === 'bullish') || stocks[0];
  const firstSector = sectors[0];

  return <div className="landing-shell">
    <header className="landing-nav">
      <a className="landing-brand" href="#top"><span className="brand-mark">T</span><span>Trade<span>X</span><small>MARKET INTELLIGENCE</small></span></a>
      <nav><a href="#features">Features</a><a href="#workflow">How it works</a><a href="#pricing">Access</a><a href="#faq">FAQ</a></nav>
      <div className="landing-actions"><button className="landing-login" onClick={onSignIn}>Sign in</button><button className="primary-btn" onClick={onOpenDashboard}>Open dashboard <ArrowUpRight size={14}/></button></div>
    </header>
    <section className="landing-hero" id="top">
      <div className="hero-copy"><div className="hero-kicker"><span className="live-dot"/> REAL MARKET DATA · SMART MONEY CONTEXT</div><h1>Read the market.<br/><em>Find your edge.</em></h1><p>Bring price action, liquidity context and sector momentum into one focused workspace. Switch between Upstox and Yahoo Finance whenever you need.</p><div className="hero-buttons"><button className="primary-btn hero-cta" onClick={onOpenDashboard}>Open your dashboard <ArrowUpRight size={16}/></button><a href="#features" className="hero-secondary">Explore features <ArrowDownRight size={15}/></a></div><div className="hero-proof"><div className="proof-avatars"><i>U</i><i>Y</i><i>T</i></div><span>Two selectable data providers</span><span className="proof-sep"/> <span className="proof-safe"><ShieldCheck size={13}/> No auto-fallback to sample prices</span></div></div>
      <div className="hero-visual"><div className="hero-glow"/><div className="hero-terminal"><div className="terminal-top"><div><span className="terminal-logo">T</span><b>TRADEX / MARKET PULSE</b></div><span className="terminal-demo"><i/>{indices.length ? provider.toUpperCase() + ' DATA' : 'AWAITING PROVIDER DATA'}</span></div><div className="terminal-metrics">{indices.length ? indices.slice(0,3).map(x => <div key={x.symbol}><small>{x.symbol}</small><b>{Number(x.value).toLocaleString('en-IN',{maximumFractionDigits:2})}</b><span className={x.change >= 0 ? 'up' : 'down'}>{signed(x.change)}</span></div>) : <div className="terminal-no-data"><small>MARKET DATA</small><b>Not connected</b><span>Select Upstox or Yahoo Finance</span></div>}</div><div className="terminal-mid"><div className="terminal-heading"><div><b>Strength leaders</b><small>Calculated from provider quotes</small></div><span>{stocks.length ? provider.toUpperCase() : 'NO DATA'}</span></div><div className="terminal-table-head"><span>SYMBOL</span><span>CHANGE</span><span>STRENGTH</span></div>{stocks.length ? stocks.slice(0,5).map((s,i)=><div className="terminal-stock" key={s.symbol}><span><i>{String(i+1).padStart(2,'0')}</i><b>{s.symbol}</b></span><strong className={s.change >= 0 ? 'up' : 'down'}>{signed(s.change)}</strong><div className="terminal-bar"><i style={{width:`${s.strength}%`}}/></div></div>) : <div className="terminal-no-quotes">No live quotes loaded. Open the dashboard to select a provider.</div>}</div><div className="terminal-footer"><span><i className="live-dot"/> MARKET STRUCTURE</span><span>PROVIDER-SOURCED DATA</span></div></div><div className="floating-chip chip-one"><span className="chip-icon green-chip"><TrendingUp size={15}/></span><div><small>TOP BULLISH LEADER</small><b>{leader ? `${leader.symbol} · ${leader.strength}/100` : 'Awaiting real quotes'}</b></div></div><div className="floating-chip chip-two"><span className="chip-icon amber-chip"><Crosshair size={15}/></span><div><small>ACTIVE DATA SOURCE</small><b>{provider.toUpperCase()}</b></div></div></div>
      <div className="hero-bottom-line"><span>01 / MARKET CONTEXT</span><span>BUILT FOR INDIAN EQUITIES</span><span>SCANNABLE. EXPLAINABLE. FOCUSED.</span></div>
    </section>
    <section className="landing-stats"><div><b>01</b><span>Upstox market data</span></div><div><b>02</b><span>Yahoo Finance market data</span></div><div><b>03</b><span>Structure + sector context</span></div><div><b>04</b><span>One-click provider switch</span></div></section>
    <section className="landing-section feature-section" id="features"><div className="landing-section-head"><div className="landing-eyebrow">THE TOOLKIT / 01</div><h2>More context.<br/><span>Less chart-hopping.</span></h2><p>TradeX calculates market structure from the selected provider's OHLC data and keeps the data source visible across the workspace.</p></div><div className="feature-grid"><article className="feature-card feature-large"><div className="feature-number">01 / CHART STRUCTURE</div><div className="feature-art mini-chart-art"><div className="art-axis"><span>PROVIDER</span><span>OHLC</span><span>STRUCTURE</span></div><div className="art-zone">ORDER BLOCK OVERLAY</div><div className="art-line"/></div><h3>Order-block charts</h3><p>Study candidate demand and supply areas alongside recent price action, structure breaks and liquidity sweeps.</p><span className="feature-tag">STRUCTURE FIRST <ArrowUpRight size={13}/></span></article><article className="feature-card"><div className="feature-number">02 / MOMENTUM SCAN</div><div className="feature-art liquidity-art"><div className="liquidity-ring"><span>LIQUIDITY<br/><b>BOARD</b></span></div><div className="ring-node node-a"/><div className="ring-node node-b"/><div className="ring-node node-c"/></div><h3>Liquidity board</h3><p>Rank real provider quotes into positive, negative and neutral price-movement groups.</p><span className="feature-tag">RANKED SCAN <ArrowUpRight size={13}/></span></article><article className="feature-card"><div className="feature-number">03 / MARKET BREADTH</div><div className="feature-art sector-art">{sectors.length ? sectors.slice(0,4).map(sector=><div key={sector.name}><span>{sector.name.toUpperCase()}</span><b className={sector.change >= 0 ? 'up' : 'down'}>{signed(sector.change)}</b><i className={sector.change < 0 ? 'bad' : ''} style={{width:`${sector.strength}%`}}/></div>) : <div className="terminal-no-quotes">Sector data appears when a provider is connected.</div>}</div><h3>Market X-Ray</h3><p>Compare sectors using averages derived only from the stocks with returned provider quotes.</p><span className="feature-tag">SECTOR CONTEXT <ArrowUpRight size={13}/></span></article></div></section>
    <section className="landing-workflow" id="workflow"><div className="landing-eyebrow">A SIMPLE ROUTINE / 02</div><h2>From market open<br/><span>to a clearer shortlist.</span></h2><div className="workflow-steps"><div><span>01</span><h3>Choose a data provider</h3><p>Switch between Upstox and Yahoo Finance from the dashboard header.</p></div><div><span>02</span><h3>Scan the leaders</h3><p>Review provider-derived bullish and bearish lists, then shortlist symbols.</p></div><div><span>03</span><h3>Study the setup</h3><p>Inspect the selected provider's candles and candidate zones. Record your decision.</p></div></div><button className="primary-btn" onClick={onOpenDashboard}>Open TradeX workspace <ArrowUpRight size={14}/></button></section>
    <section className="landing-pricing" id="pricing"><div><div className="landing-eyebrow">ACCESS / 03</div><h2>Your personal<br/><span>market workspace.</span></h2><p>Choose the provider that works best for your session. TradeX does not silently replace missing data with fabricated prices.</p></div><div className="pricing-card"><div className="pricing-label">PERSONAL TERMINAL</div><h3>TradeX Market Intelligence</h3><p>Two selectable market-data sources, one analytics workspace.</p><ul><li><ShieldCheck size={14}/> Upstox quotes, candles and available depth</li><li><ShieldCheck size={14}/> Yahoo Finance quotes and candles</li><li><ShieldCheck size={14}/> Order blocks and market structure</li><li><ShieldCheck size={14}/> Watchlist and trading journal</li></ul><button className="primary-btn full-btn" onClick={onOpenDashboard}>Launch TradeX <ArrowUpRight size={14}/></button><small>Provider coverage, delay and availability vary by source.</small></div></section>
    <section className="landing-faq" id="faq"><div className="landing-eyebrow">GOOD TO KNOW / 04</div><h2>Questions, answered.</h2><div className="faq-grid"><div><h3>Can I switch data sources?</h3><p>Yes. Choose Upstox or Yahoo Finance in the dashboard header. Your choice is saved in this browser and applied to the market data, charts and price-action analytics.</p></div><div><h3>Is Yahoo Finance a live exchange feed?</h3><p>Yahoo Finance data can be delayed, limited or rate-limited. It is a personal-research source, not a guaranteed live execution feed.</p></div><div><h3>Does TradeX reveal institutional orders?</h3><p>No. Price-action zones and displayed order-book depth are indicators only. They do not identify the institution behind a trade or prove institutional participation.</p></div><div><h3>Does TradeX place trades?</h3><p>No. This is a read-only analytics and journaling workspace. The Upstox Analytics Token cannot submit or modify orders.</p></div></div></section>
    <footer className="landing-footer"><a className="landing-brand" href="#top"><span className="brand-mark">T</span><span>Trade<span>X</span><small>MARKET INTELLIGENCE</small></span></a><p>Market structure, liquidity and sector context in one focused workspace.</p><div><a href="#features">Features</a><a href="#workflow">How it works</a><a href="#pricing">Access</a><button onClick={onOpenDashboard}>Launch dashboard <ArrowUpRight size={13}/></button></div><small>© 2026 TradeX Analytics · Market analytics only. Not investment advice. Trading involves risk.</small></footer>
  </div>;
}

function App() {
  const [page, setPage] = useState('landing');
  const [provider, setProvider] = useState(() => localStorage.getItem('tradex_provider') || 'upstox');
  const [stocks, setStocks] = useState([]);
  const [indices, setIndices] = useState([]);
  const [sectors, setSectors] = useState([]);
  const [selected, setSelected] = useState(null);
  const [watchlist, setWatchlist] = useState(() => JSON.parse(localStorage.getItem('tradex_watchlist') || '[]'));
  const [watchlistSort, setWatchlistSort] = useState(() => {
    const saved = localStorage.getItem('tradex_watchlist_sort');
    return ['symbol', 'price', 'change', 'strength', 'sector', 'side'].includes(saved) ? saved : 'symbol';
  });
  const [watchlistSortDirection, setWatchlistSortDirection] = useState(() => localStorage.getItem('tradex_watchlist_sort_direction') === 'desc' ? 'desc' : 'asc');
  const [watchlistColumns, setWatchlistColumns] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_watchlist_columns') || 'null');
      const allowed = ['price', 'change', 'side', 'strength', 'sector'];
      return Array.isArray(saved) ? allowed.filter(column => saved.includes(column)) : allowed;
    } catch { return ['price', 'change', 'side', 'strength', 'sector']; }
  });
  const [watchlistAlerts, setWatchlistAlerts] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_watchlist_alerts') || '[]');
      return Array.isArray(saved) ? saved : [];
    } catch { return []; }
  });
  const [alertDraftSymbol, setAlertDraftSymbol] = useState(() => {
    try { return JSON.parse(localStorage.getItem('tradex_watchlist') || '[]')[0] || ''; }
    catch { return ''; }
  });
  const [alertDraftDirection, setAlertDraftDirection] = useState('above');
  const [alertDraftPrice, setAlertDraftPrice] = useState('');
  const [alertDraftError, setAlertDraftError] = useState('');
  const notifiedWatchlistAlertsRef = useRef(new Set());
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [marketSource, setMarketSource] = useState('loading');
  const [marketError, setMarketError] = useState('');
  const [updatedAt, setUpdatedAt] = useState(new Date());
  const [refreshInterval, setRefreshInterval] = useState(() => normalizeDashboardRefreshInterval(localStorage.getItem('tradex_dashboard_refresh_seconds'), provider));
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [freshnessNow, setFreshnessNow] = useState(Date.now());
  const [showLogin, setShowLogin] = useState(false);
  const [user, setUser] = useState(localStorage.getItem('tradex_user') || '');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [journal, setJournal] = useState(() => JSON.parse(localStorage.getItem('tradex_journal') || '[]'));
  const [journalForm, setJournalForm] = useState({ symbol: 'SBIN', side: 'Long', entry: '', exit: '', notes: '' });
  const [notice, setNotice] = useState('');
  const [activityEvents, setActivityEvents] = useState(() => readActivityEvents());
  const [activityFilter, setActivityFilter] = useState('all');
  const [activitySearch, setActivitySearch] = useState('');
  const previousProviderRef = useRef(provider);
  const logActivity = useCallback((type, message, metadata = {}) => {
    appendActivityEvent(type, message, metadata);
    setActivityEvents(readActivityEvents());
  }, []);
  const visibleActivityEvents = useMemo(
    () => filterActivityEvents(activityEvents, activityFilter, activitySearch),
    [activityEvents, activityFilter, activitySearch],
  );

  useEffect(() => {
    localStorage.setItem('tradex_provider', provider);
  }, [provider]);

  useEffect(() => {
    if (previousProviderRef.current !== provider) {
      logActivity('provider', 'Market data provider changed to ' + provider.toUpperCase(), { provider });
      previousProviderRef.current = provider;
    }
  }, [provider, logActivity]);

  useEffect(() => {
    if (page === 'activity') logActivity('system', 'Activity and diagnostics workspace opened');
  }, [page, logActivity]);

  useEffect(() => {
    let alive = true;
    setMarketSource('loading');
    setMarketError('');
    setStocks([]);
    setIndices([]);
    setSectors([]);
    setSelected(null);

    fetch(`${API}/api/market/overview/?provider=${encodeURIComponent(provider)}`)
      .then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || `${provider} market data is unavailable.`);
        if (!Array.isArray(data.stocks) || !data.stocks.length) {
          throw new Error(`${provider} returned no supported equity quotes.`);
        }
        return data;
      })
      .then(data => {
        if (!alive) return;
        setStocks(data.stocks);
        setSelected(data.stocks[0]);
        setIndices(data.indices || []);
        setSectors(data.sectors || []);
        setMarketSource(data.source || provider);
        setUpdatedAt(new Date(data.updated_at || Date.now()));
        setFreshnessNow(Date.now());
      })
      .catch(error => {
        if (!alive) return;
        setStocks([]);
        setIndices([]);
        setSectors([]);
        setSelected(null);
        setMarketSource('unavailable');
        setMarketError(error.message || `${provider} market data is unavailable.`);
      });

    return () => { alive = false; };
  }, [provider]);

  useEffect(() => { localStorage.setItem('tradex_watchlist', JSON.stringify(watchlist)); }, [watchlist]);
  useEffect(() => { localStorage.setItem('tradex_watchlist_sort', watchlistSort); }, [watchlistSort]);
  useEffect(() => { localStorage.setItem('tradex_watchlist_sort_direction', watchlistSortDirection); }, [watchlistSortDirection]);
  useEffect(() => { localStorage.setItem('tradex_watchlist_columns', JSON.stringify(watchlistColumns)); }, [watchlistColumns]);
  useEffect(() => { localStorage.setItem('tradex_watchlist_alerts', JSON.stringify(watchlistAlerts)); }, [watchlistAlerts]);
  useEffect(() => {
    if (watchStocks.length && !watchStocks.some(stock => stock.symbol === alertDraftSymbol)) setAlertDraftSymbol(watchStocks[0].symbol);
  }, [watchStocks, alertDraftSymbol]);


  useEffect(() => { localStorage.setItem('tradex_journal', JSON.stringify(journal)); }, [journal]);

  // When signed in, hydrate personal data from the Django API; keep the local copy as an offline fallback.
  useEffect(() => {
    const token = localStorage.getItem('tradex_token');
    if (!user || !token) return;
    const headers = { Authorization: `Token ${token}` };
    fetch(`${API}/api/account/watchlist/`, { headers }).then(r => r.ok ? r.json() : null).then(rows => { if (Array.isArray(rows)) setWatchlist(rows.map(x => x.symbol)); }).catch(() => {});
    fetch(`${API}/api/account/journal/`, { headers }).then(r => r.ok ? r.json() : null).then(rows => { if (Array.isArray(rows)) setJournal(rows.map(x => ({ id: x.id, backend: true, symbol: x.symbol, side: x.direction === 'LONG' ? 'Long' : 'Short', entry: x.entry_price, exit: x.exit_price, pnl: Number(x.points), notes: x.notes, created: new Date(x.created_at).toLocaleDateString('en-IN') }))); }).catch(() => {});
  }, [user]);

  const bullish = useMemo(() => stocks.filter(s => s.side === 'bullish').sort((a, b) => b.strength - a.strength), [stocks]);
  const bearish = useMemo(() => stocks.filter(s => s.side === 'bearish').sort((a, b) => b.strength - a.strength), [stocks]);
  const filteredStocks = useMemo(() => stocks.filter(s => (filter === 'all' || s.side === filter) && `${s.symbol} ${s.name} ${s.sector}`.toLowerCase().includes(query.toLowerCase())), [stocks, filter, query]);
  const watchStocks = useMemo(() => sortWatchlistStocks(
    stocks.filter(stock => watchlist.includes(stock.symbol)),
    watchlistSort,
    watchlistSortDirection,
  ), [stocks, watchlist, watchlistSort, watchlistSortDirection]);
  const visibleWatchStocks = useMemo(() => watchStocks.filter(stock => `${stock.symbol} ${stock.name}`.toLowerCase().includes(query.toLowerCase())), [watchStocks, query]);
  const positiveCount = stocks.filter(s => s.change > 0).length;

  function addWatch(symbol) {
    const removing = watchlist.includes(symbol);
    const token = localStorage.getItem('tradex_token');
    if (user && token) {
      fetch(`${API}/api/account/watchlist/`, { method: removing ? 'DELETE' : 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` }, ...(removing ? { body: JSON.stringify({ symbol }) } : { body: JSON.stringify({ symbol }) }) }).catch(() => {});
    }
    setWatchlist(current => current.includes(symbol) ? current.filter(x => x !== symbol) : [...current, symbol]);
    setNotice(watchlist.includes(symbol) ? `${symbol} removed from watchlist` : `${symbol} added to watchlist`);
    logActivity('watchlist', watchlist.includes(symbol) ? 'Symbol removed from watchlist' : 'Symbol added to watchlist', { symbol });
    setTimeout(() => setNotice(''), 2200);
  }

  async function saveWatchlistAlert(event) {
    event.preventDefault();
    const targetPrice = Number(alertDraftPrice);
    if (!watchStocks.some(stock => stock.symbol === alertDraftSymbol)) {
      setAlertDraftError('Choose a symbol with a current provider quote from your watchlist.');
      return;
    }
    if (!Number.isFinite(targetPrice) || targetPrice <= 0) {
      setAlertDraftError('Enter a valid target price greater than zero.');
      return;
    }
    try {
      if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
        await Notification.requestPermission();
      }
    } catch { /* Local in-app alerts remain available without browser permission. */ }
    const alert = {
      id: alertDraftSymbol + '-' + Date.now(),
      symbol: alertDraftSymbol,
      direction: alertDraftDirection,
      targetPrice,
      enabled: true,
      createdAt: new Date().toISOString(),
      triggeredAt: null,
    };
    setWatchlistAlerts(current => [alert, ...current]);
    setAlertDraftPrice('');
    setAlertDraftError('');
    setNotice(alertDraftSymbol + ' price alert saved locally');
    logActivity('alert', 'Local price alert created', { symbol: alertDraftSymbol, direction: alertDraftDirection, target_price: targetPrice });
    setTimeout(() => setNotice(''), 2200);
  }

  function removeWatchlistAlert(alertId) {
    notifiedWatchlistAlertsRef.current.delete(alertId);
    const removed = watchlistAlerts.find(alert => alert.id === alertId);
    setWatchlistAlerts(current => current.filter(alert => alert.id !== alertId));
    if (removed) logActivity('alert', 'Local price alert removed', { symbol: removed.symbol });
  }

  const refreshMarket = useCallback(async ({ silent = false } = {}) => {
    if (!stocks.length) setMarketSource('loading');
    setIsRefreshing(true);
    try {
      const response = await fetch(`${API}/api/market/overview/?provider=${encodeURIComponent(provider)}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `${provider} market data is unavailable.`);
      if (!Array.isArray(data.stocks) || !data.stocks.length) {
        throw new Error(`${provider} returned no supported equity quotes.`);
      }
      setStocks(data.stocks);
      setSelected(current => data.stocks.find(s => s.symbol === current?.symbol) || data.stocks[0]);
      setIndices(data.indices || []);
      setSectors(data.sectors || []);
      setMarketSource(data.source || provider);
      setUpdatedAt(new Date(data.updated_at || Date.now()));
      setFreshnessNow(Date.now());
      setMarketError('');
      if (!silent) {
        setNotice(`${provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'} data refreshed`);
        logActivity('market_data', 'Market snapshot refreshed', { provider, instrument_count: data.stocks.length });
      }
    } catch (error) {
      setMarketError(error.message || `${provider} market data is unavailable.`);
      setMarketSource(current => stocks.length ? 'stale' : 'unavailable');
      if (!silent) {
        setNotice('Refresh failed · showing last provider snapshot');
        logActivity('market_data', 'Market snapshot refresh failed', { provider, outcome: 'failed' });
      }
    } finally {
      setIsRefreshing(false);
      if (!silent) setTimeout(() => setNotice(''), 2200);
    }
  }, [provider, stocks.length, logActivity]);

  useEffect(() => {
    localStorage.setItem('tradex_dashboard_refresh_seconds', String(refreshInterval));
  }, [refreshInterval]);

  useEffect(() => {
    setRefreshInterval(current => normalizeDashboardRefreshInterval(current, provider));
  }, [provider, refreshInterval]);

  useEffect(() => {
    const hasActiveWatchlistAlerts = watchlistAlerts.some(alert => alert.enabled && !alert.triggeredAt);
    if ((page !== 'overview' && !(page === 'watchlist' && hasActiveWatchlistAlerts)) || refreshInterval === 0) return undefined;
    const interval = normalizeDashboardRefreshInterval(refreshInterval, provider);
    const timer = window.setInterval(() => refreshMarket({ silent: true }), interval * 1000);
    return () => window.clearInterval(timer);
  }, [page, provider, refreshInterval, refreshMarket, watchlistAlerts]);

  useEffect(() => {
    if (!stocks.length) return undefined;
    const timer = window.setInterval(() => setFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [stocks.length]);

  const snapshotFreshness = getDashboardSnapshotFreshness(updatedAt, freshnessNow, provider, stocks.length > 0);
  const snapshotAgeSeconds = snapshotFreshness.ageSeconds ?? 0;
  const snapshotIsStale = snapshotFreshness.isStale;

  async function submitJournal(e) {
    e.preventDefault();
    if (!journalForm.entry || !journalForm.exit) return;
    const entry = Number(journalForm.entry), exit = Number(journalForm.exit);
    const pnl = (exit - entry) * (journalForm.side === 'Long' ? 1 : -1);
    let record = { ...journalForm, id: Date.now(), pnl, created: new Date().toLocaleDateString('en-IN') };
    const token = localStorage.getItem('tradex_token');
    if (user && token) {
      try {
        const response = await fetch(`${API}/api/account/journal/`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` }, body: JSON.stringify({ symbol: journalForm.symbol, direction: journalForm.side.toUpperCase(), entry_price: entry, exit_price: exit, notes: journalForm.notes }) });
        if (response.ok) { const saved = await response.json(); record = { ...record, id: saved.id, backend: true }; }
      } catch (_) { /* local journal remains available offline */ }
    }
    setJournal([record, ...journal]);
    logActivity('journal', 'Trade journal entry saved', { symbol: journalForm.symbol, direction: journalForm.side });
    setJournalForm({ ...journalForm, entry: '', exit: '', notes: '' });
    setNotice('Trade saved to your journal'); setTimeout(() => setNotice(''), 2200);
  }
  function logout() {
    const token = localStorage.getItem('tradex_token');
    if (token) fetch(`${API}/api/auth/logout/`, { method: 'POST', headers: { Authorization: `Token ${token}` } }).catch(() => {});
    localStorage.removeItem('tradex_token'); localStorage.removeItem('tradex_user');
    localStorage.removeItem('tradex_watchlist'); localStorage.removeItem('tradex_journal');
    setWatchlist([]); setJournal([]); setUser('');
  }
  function removeJournalEntry(entry) {
    const token = localStorage.getItem('tradex_token');
    if (entry.backend && token) fetch(`${API}/api/account/journal/${entry.id}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } }).catch(() => {});
    setJournal(current => current.filter(x => x.id !== entry.id));
  }
  const activeTitle = navItems.find(n => n.id === page)?.label || 'Overview';

  if (page === 'landing') return <LandingPage onOpenDashboard={() => setPage('overview')} onSignIn={() => { setPage('overview'); setShowLogin(true); }} indices={indices} stocks={stocks} sectors={sectors} provider={provider}/>;


  function clearActivityHistory() {
    clearActivityEvents();
    setActivityEvents([]);
    logActivity('system', 'Local activity history cleared');
  }

  function exportActivityHistory() {
    const payload = JSON.stringify(activityEvents, null, 2);
    const blob = new Blob([payload], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'tradex-activity-' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <MarketDataProvider provider={provider} user={user}>\n      <WatchlistAlertSync stocks={stocks} watchlistAlerts={watchlistAlerts} setWatchlistAlerts={setWatchlistAlerts} provider={provider} updatedAt={updatedAt} marketSource={marketSource} notifiedAlertsRef={notifiedWatchlistAlertsRef} logActivity={logActivity}/> <div className="app-shell"><MarketStateSync stocks={stocks} setStocks={setStocks} selected={selected} setSelected={setSelected} provider={provider} />
    <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}>
      <div className="brand-row"><span className="brand-mark">T</span><span className="brand-name">Trade<span>X</span><small>MARKET INTELLIGENCE</small></span><button className="sidebar-close" onClick={() => setSidebarOpen(false)}><X size={18}/></button></div>
      <div className="workspace-select"><div className="workspace-avatar">A</div><div><b>Alpha workspace</b><small>Personal terminal</small></div><ChevronDown size={15}/></div>
      {['WEBSITE', 'WORKSPACE', 'PERSONAL'].map(group => <div className="nav-group" key={group}><p className="nav-label">{group}</p>{navItems.filter(n => n.group === group).map(n => { const Icon = n.icon; return <button key={n.id} className={`nav-item ${page === n.id ? 'selected' : ''}`} onClick={() => { setPage(n.id); setSidebarOpen(false); }}><Icon size={17}/><span>{n.label}</span>{n.id === 'watchlist' && <em>{watchlist.length}</em>}</button>; })}</div>)}
      <div className="sidebar-bottom"><div className="upgrade-card"><div className="upgrade-icon"><Zap size={16}/></div><b>Trade with clarity</b><p>Keep your process sharp with a structured market view.</p><button onClick={() => setPage('xray')}>Explore market X-Ray <ArrowUpRight size={13}/></button></div><button className="nav-item muted"><Settings2 size={17}/><span>Settings</span></button><button className="nav-item muted"><CircleHelp size={17}/><span>Help & support</span></button><div className="user-mini"><div className="user-avatar">{user ? user.slice(0, 1).toUpperCase() : 'G'}</div><div><b>{user || 'Guest trader'}</b><small>{user ? 'Signed in' : 'Personal workspace'}</small></div><button title={user ? 'Sign out' : 'Sign in'} onClick={() => user ? logout() : setShowLogin(true)}>{user ? <ChevronDown size={15}/> : <LogIn size={15}/>}</button></div></div>
    </aside>
    {sidebarOpen && <div className="mobile-scrim" onClick={() => setSidebarOpen(false)}/>}
    <main className="main-content">
      <header className="topbar"><div className="top-left"><button className="mobile-menu" onClick={() => setSidebarOpen(true)}><Menu size={19}/></button><div className="breadcrumbs"><span>TradeX</span><i>/</i><b>{activeTitle}</b></div></div><div className="top-actions"><label className="provider-switch" title="Select market-data provider"><span>DATA SOURCE</span><select value={provider} onChange={event => setProvider(event.target.value)}><option value="upstox">Upstox</option><option value="yahoo">Yahoo Finance</option></select></label><div className={`market-live ${marketSource === 'unavailable' ? 'market-error' : ''}`}><span className="live-dot"/>{marketSource === 'loading' ? 'CONNECTING' : marketSource === 'unavailable' ? 'DATA ERROR' : marketSource === 'yahoo' ? 'YAHOO FINANCE DATA' : marketSource === 'upstox' ? 'UPSTOX DATA' : 'NO DATA'}</div><button className="top-icon" title="Notifications"><Bell size={17}/><i/></button><button className="profile-button" onClick={() => user ? logout() : setShowLogin(true)}><span className="profile-avatar">{user ? user.slice(0, 1).toUpperCase() : 'G'}</span><span>{user || 'Guest'}</span><ChevronDown size={14}/></button></div></header>
      <div className="content-wrap">
        <div className="page-heading"><div><div className="eyebrow"><span className="eyebrow-line"/> MARKET OVERVIEW <span className="eyebrow-date">{new Date().toLocaleDateString('en-IN', { weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' })}</span></div><h1>{page === 'overview' ? 'Good morning, trader.' : activeTitle}<span className="heading-period">{page === 'overview' ? ' Your edge starts with context.' : ''}</span></h1><p>{page === 'overview' ? 'A clear view of market structure, momentum and liquidity.' : page === 'orderblocks' ? 'Review demand and supply zones across actively tracked names.' : page === 'smc' ? 'Run a dedicated SMC scan, inspect validated zones and test historical retests.' : page === 'marketbreadth' ? 'Check tracked-stock breadth, sector leadership and data-source health.' : page === 'marketcalendar' ? 'Plan around published NSE holidays and exchange session timings.' : page === 'liquidity' ? 'Find the strongest momentum and liquidity conditions at a glance.' : page === 'xray' ? 'See which sectors are leading, lagging and driving the tape.' : page === 'watchlist' ? 'Your shortlist, all in one focused workspace.' : 'Record your decisions, review outcomes and improve your process.'}</p></div><div className="heading-actions"><div className={'updated-label ' + (snapshotIsStale ? 'stale' : '')}><Clock3 size={13}/> {snapshotIsStale ? 'STALE · ' : 'Updated '}{updatedAt.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}{stocks.length ? ' · ' + snapshotAgeSeconds + 's ago' : ''}</div>{(page === 'overview' || (page === 'watchlist' && watchlistAlerts.some(alert => alert.enabled && !alert.triggeredAt))) && <label className="refresh-policy">AUTO REFRESH<select className="select-dark" value={refreshInterval} onChange={event => setRefreshInterval(Number(event.target.value))}>{DASHBOARD_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 60}>{value === 0 ? 'Off' : value < 60 ? value + ' sec' : value / 60 + ' min'}</option>)}</select></label>}<button className="refresh-btn" onClick={() => refreshMarket()} disabled={isRefreshing}><Activity size={15}/> {isRefreshing ? 'Refreshing…' : 'Refresh'}</button></div></div>

        {page !== 'journal' && page !== 'institutional' && page !== 'marketcalendar' && <div className={`data-notice ${marketSource === 'unavailable' ? 'sample' : marketSource === 'stale' || snapshotIsStale ? 'stale' : 'connected'}`}><span>{marketSource === 'loading' ? 'CONNECTING' : marketSource === 'unavailable' ? 'PROVIDER UNAVAILABLE' : marketSource === 'stale' || snapshotIsStale ? 'STALE PROVIDER SNAPSHOT' : provider === 'yahoo' ? 'YAHOO FINANCE SNAPSHOT' : 'UPSTOX PROVIDER SNAPSHOT'}</span>{marketSource === 'loading' ? `Connecting to ${provider === 'yahoo' ? 'Yahoo Finance' : 'Upstox'}.` : marketSource === 'unavailable' ? `${marketError} Switch providers above to try the other source. TradeX will not show sample or fabricated market prices.` : marketSource === 'stale' || snapshotIsStale ? `Last successful ${provider} snapshot is ${snapshotAgeSeconds}s old. ${marketError || 'Refresh the provider or wait for the next scheduled update.'} Last-known values are retained and clearly marked stale.` : provider === 'yahoo' ? 'Quotes and OHLC candles are sourced from Yahoo Finance; intraday data may be delayed, limited or rate-limited. Order-book depth is not available from this provider.' : 'Quotes, OHLC candles and available market depth are sourced from Upstox. Price-action and strength labels are calculated heuristics.'}</div>}
        {page !== 'journal' && page !== 'institutional' && page !== 'marketcalendar' && indices.length > 0 && <div className="index-strip">{indices.map(item => <StatCard key={item.symbol} item={item}/>)}</div>}

        {page === 'overview' && <MarketStreamPanel provider={provider} user={user}/>}
        {page === 'overview' && selected && <>
          <div className="section-row"><div className="section-caption"><span className="section-number">01</span><div><h2>Market structure</h2><p>Tracked names ranked by daily price movement</p></div></div><div className="market-breadth"><span className="breadth-dot green"/>{positiveCount} advancing <i/> <span className="breadth-dot red"/>{stocks.length - positiveCount} declining</div></div>
          <div className="boards-grid"><StockTable title="Bullish leaders" stocks={bullish} side="bullish" onSelect={setSelected} onAdd={addWatch} watchlist={watchlist}/><StockTable title="Bearish leaders" stocks={bearish} side="bearish" onSelect={setSelected} onAdd={addWatch} watchlist={watchlist}/></div>
          <div className="section-row lower-row"><div className="section-caption"><span className="section-number">02</span><div><h2>Technical focus</h2><p>Price action and mapped institutional zones</p></div></div><button className="text-button" onClick={() => setPage('orderblocks')}>Open order-block scanner <ArrowUpRight size={14}/></button></div>
          <div className="analysis-grid"><section className="panel chart-panel"><div className="panel-heading"><div><h3>Price action</h3><p>Selected instrument · Indicative chart</p></div><button className="symbol-picker" onClick={() => setPage('liquidity')}>{selected.symbol}<ChevronDown size={13}/></button></div><PriceChart stock={selected} provider={provider}/></section><ZoneCard stock={selected}/></div>
          <SectorCards sectors={sectors}/>
        </>}

        {page === 'orderblocks' && selected && <><div className="section-row"><div className="section-caption"><span className="section-number">01</span><div><h2>Order-block scanner</h2><p>Candidate zones inferred from the selected candle feed</p></div></div><div className="filter-pills"><button className={filter === 'all' ? 'active' : ''} onClick={() => setFilter('all')}>All</button><button className={filter === 'bullish' ? 'active' : ''} onClick={() => setFilter('bullish')}>Bullish</button><button className={filter === 'bearish' ? 'active' : ''} onClick={() => setFilter('bearish')}>Bearish</button></div></div><div className="analysis-grid full-analysis"><section className="panel chart-panel"><div className="panel-heading"><div><h3>Market structure chart</h3><p>{selected.symbol} · Price zones overlay</p></div><select className="select-dark" value={selected.symbol} onChange={e => setSelected(stocks.find(s => s.symbol === e.target.value) || selected)}>{stocks.map(s => <option value={s.symbol} key={s.symbol}>{s.symbol}</option>)}</select></div><PriceChart stock={selected} provider={provider}/></section><ZoneCard stock={selected}/></div><SmartMoneyPanel stock={selected} provider={provider}/><div className="zone-list">{stocks.filter(s => filter === 'all' || s.side === filter).sort((a,b) => b.strength-a.strength).map(s => <button key={s.symbol} onClick={() => setSelected(s)} className={`zone-row ${selected.symbol === s.symbol ? 'chosen' : ''}`}><span className={`zone-dot ${s.side}`}/><b>{s.symbol}</b><span>{s.signal}</span><span className={s.change >= 0 ? 'up' : 'down'}>{signed(s.change)}</span><strong>{s.strength}/100</strong></button>)}</div></>}

        {page === 'options' && <OptionsTerminal provider={provider}/>}

        {page === 'marketbreadth' && <MarketBreadth provider={provider}/>}
        {page === 'multicharts' && <MultiChartWorkspace stocks={stocks} provider={provider}/>}

        {page === 'smc' && <SmartMoneyScanner provider={provider} stocks={stocks} onOpenChart={symbol => { setSelected(stocks.find(item => item.symbol === symbol) || selected); setPage('orderblocks'); }}/>}

        {page === 'liquidity' && <><div className="section-row"><div className="section-caption"><span className="section-number">01</span><div><h2>Liquidity board</h2><p>Ranked stock universe · strongest conditions first</p></div></div><div className="board-controls"><div className="search-box"><Search size={15}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search symbol or sector…"/></div><button className="control-btn" onClick={() => setFilter(filter === 'all' ? 'bullish' : filter === 'bullish' ? 'bearish' : 'all')}><SlidersHorizontal size={14}/>{filter === 'all' ? 'All sides' : filter}</button></div></div><section className="panel full-table-panel"><div className="table-scroll"><table className="stock-table wide-table"><thead><tr><th>RANK / SYMBOL</th><th>LAST PRICE</th><th>CHANGE</th><th>MARKET SIDE</th><th>STRENGTH</th><th>VOLUME</th><th>SETUP</th><th></th></tr></thead><tbody>{filteredStocks.sort((a,b) => b.strength-a.strength).map((s,i) => <tr key={s.symbol} onClick={() => setSelected(s)}><td><div className="stock-name"><span className="rank">{String(i+1).padStart(2,'0')}</span><div><b>{s.symbol}</b><small>{s.name}</small></div></div></td><td className="mono">{money(s.price)}</td><td><span className={`change ${s.change >= 0 ? 'up' : 'down'}`}>{signed(s.change)}</span></td><td><span className={`side-pill ${s.side}`}>{s.side}</span></td><td><div className="strength-cell"><div className="strength-track"><i style={{width:`${s.strength}%`}}/></div><small>{s.strength}</small></div></td><td className="mono muted-text">{s.volume}</td><td>{s.signal}</td><td><button className={`row-save ${watchlist.includes(s.symbol) ? 'saved' : ''}`} onClick={e => {e.stopPropagation(); addWatch(s.symbol);}}><Bookmark size={15}/></button></td></tr>)}</tbody></table>{filteredStocks.length === 0 && <div className="empty-state">No symbols match your search.</div>}</div></section></>}

        {page === 'xray' && sectors.length > 0 && <><div className="section-row"><div className="section-caption"><span className="section-number">01</span><div><h2>Tracked-stock sector averages</h2><p>Daily average price change of tracked stocks in each sector</p></div></div><span className="data-stamp">{marketSource === 'upstox' ? 'UPSTOX QUOTES' : 'YAHOO FINANCE QUOTES'}</span></div><div className="xray-grid">{sectors.map((s,i) => <div className="panel xray-card" key={s.name}><div className="xray-card-top"><span className="xray-index">0{i+1}</span><span className={`sector-change ${s.change >= 0 ? 'up' : 'down'}`}>{signed(s.change)}</span></div><h3>{s.name}</h3><div className="xray-strength"><span>Price-movement score</span><b>{s.strength}<small>/100</small></b></div><div className="sector-track large"><i className={s.change >= 0 ? 'positive' : 'negative'} style={{width:`${s.strength}%`}}/></div><p>Tracked names</p><strong>{s.leaders}</strong></div>)}</div><SectorCards sectors={sectors}/></>}

        {!selected && !['journal', 'institutional', 'marketcalendar', 'landing', 'smc', 'activity'].includes(page) && <section className="panel provider-empty"><div className="empty-state"><b>{marketSource === 'loading' ? 'Connecting to your selected provider…' : 'No market data available'}</b><p>{marketSource === 'unavailable' ? marketError : 'Choose Upstox or Yahoo Finance above. TradeX does not fill missing prices with sample data.'}</p></div></section>}

        {page === 'institutional' && <InstitutionalActivityPage/>}
        {page === 'marketcalendar' && <MarketCalendarPage/>}

        {page === 'watchlist' && <>
          <div className="section-row watchlist-section-row">
            <div className="section-caption"><span className="section-number">01</span><div><h2>Your shortlist</h2><p>{watchStocks.length} symbols saved on this device</p></div></div>
            <div className="watchlist-controls">
              <div className="search-box"><Search size={15}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Find a symbol…"/></div>
              <select className="select-dark" aria-label="Sort watchlist" value={watchlistSort} onChange={e => setWatchlistSort(e.target.value)}>
                <option value="symbol">Sort: Symbol</option><option value="price">Sort: Price</option><option value="change">Sort: Change</option><option value="strength">Sort: Strength</option><option value="sector">Sort: Sector</option><option value="side">Sort: Market side</option>
              </select>
              <button className="watchlist-sort-direction" onClick={() => setWatchlistSortDirection(current => current === 'asc' ? 'desc' : 'asc')} aria-label={'Sort ' + (watchlistSortDirection === 'asc' ? 'descending' : 'ascending')}>{watchlistSortDirection === 'asc' ? <ArrowUpRight size={15}/> : <ArrowDownRight size={15}/>}</button>
              <details className="watchlist-column-menu"><summary>Columns</summary><div>{[['price','Last price'],['change','Change'],['side','Market side'],['strength','Strength'],['sector','Sector']].map(([key,label]) => <label key={key}><input type="checkbox" checked={watchlistColumns.includes(key)} onChange={e => setWatchlistColumns(current => e.target.checked ? [...current,key] : current.filter(item => item !== key))}/>{label}</label>)}</div></details>
            </div>
          </div>
          <section className="panel full-table-panel"><div className="table-scroll"><table className="stock-table wide-table">
            <thead><tr><th>SYMBOL</th>{watchlistColumns.includes('price') && <th>LAST PRICE</th>}{watchlistColumns.includes('change') && <th>CHANGE</th>}{watchlistColumns.includes('side') && <th>MARKET SIDE</th>}{watchlistColumns.includes('strength') && <th>STRENGTH</th>}{watchlistColumns.includes('sector') && <th>SECTOR</th>}<th>ACTIONS</th></tr></thead>
            <tbody>{visibleWatchStocks.map(s => <tr key={s.symbol} onClick={() => {setSelected(s);setPage('orderblocks');}}>
              <td><div className="stock-name"><span className="stock-mini-mark">{s.symbol.slice(0,1)}</span><div><b>{s.symbol}</b><small>{s.name}</small></div></div></td>
              {watchlistColumns.includes('price') && <td className="mono">{money(s.price)}</td>}
              {watchlistColumns.includes('change') && <td><span className={'change ' + (s.change >= 0 ? 'up' : 'down')}>{signed(s.change)}</span></td>}
              {watchlistColumns.includes('side') && <td><span className={'side-pill ' + s.side}>{s.side}</span></td>}
              {watchlistColumns.includes('strength') && <td><div className="strength-cell"><div className="strength-track"><i style={{width: s.strength + '%'}}/></div><small>{s.strength}</small></div></td>}
              {watchlistColumns.includes('sector') && <td>{s.sector}</td>}
              <td><div className="watchlist-row-actions"><button className="watchlist-alert-button" title="Create price alert" onClick={e => {e.stopPropagation();setAlertDraftSymbol(s.symbol);}}><Bell size={14}/> Alert</button><button className="row-save saved" title="Remove" onClick={e => {e.stopPropagation();addWatch(s.symbol);}}><X size={15}/></button></div></td>
            </tr>)}</tbody>
          </table>{visibleWatchStocks.length === 0 && <div className="empty-state">{watchStocks.length === 0 ? 'Your watchlist is empty. Add symbols from the market boards.' : 'No watchlist symbols match your search.'}</div>}</div></section>

          <section className="panel watchlist-alert-panel">
            <div className="panel-heading"><div><h3>Watchlist price alerts</h3><p>Local browser alerts evaluated against fresh provider prices and live ticks.</p></div><span className="watchlist-alert-count">{watchlistAlerts.length} saved</span></div>
            {watchStocks.length > 0 ? <form className="watchlist-alert-form" onSubmit={saveWatchlistAlert}>
              <label>Symbol<select value={watchStocks.some(stock => stock.symbol === alertDraftSymbol) ? alertDraftSymbol : watchStocks[0].symbol} onChange={e => setAlertDraftSymbol(e.target.value)}>{watchStocks.map(stock => <option key={stock.symbol} value={stock.symbol}>{stock.symbol}</option>)}</select></label>
              <label>Condition<select value={alertDraftDirection} onChange={e => setAlertDraftDirection(e.target.value)}><option value="above">Price rises to / above</option><option value="below">Price falls to / below</option></select></label>
              <label>Target price (₹)<input type="number" min="0.01" step="0.05" value={alertDraftPrice} onChange={e => setAlertDraftPrice(e.target.value)} placeholder="e.g. 1250.00" required/></label>
              <button type="submit" className="refresh-btn"><Bell size={14}/> Save alert</button>
            </form> : <p className="local-note">Add a symbol to your watchlist before creating a price alert.</p>}
            {alertDraftError && <p className="watchlist-alert-error">{alertDraftError}</p>}
            <div className="watchlist-alert-list">{watchlistAlerts.length ? watchlistAlerts.map(alert => {
              const current = stocks.find(stock => stock.symbol === alert.symbol);
              return <div className="watchlist-alert-item" key={alert.id}>
                <div><b>{alert.symbol}</b><span>{alert.direction === 'above' ? '≥' : '≤'} ₹{Number(alert.targetPrice).toFixed(2)}</span><small>Current {current ? money(current.price) : '—'}{alert.triggeredPrice ? ' · Triggered at ' + money(alert.triggeredPrice) : ''}</small></div>
                <span className={'watchlist-alert-status ' + (alert.triggeredAt ? 'triggered' : 'active')}>{alert.triggeredAt ? 'TRIGGERED' : alert.enabled ? 'ACTIVE' : 'PAUSED'}</span>
                <button className="row-save" title="Remove alert" onClick={() => removeWatchlistAlert(alert.id)}><X size={14}/></button>
              </div>;
            }) : <p className="local-note">No price alerts saved yet.</p>}</div>
            <p className="local-note"><ShieldCheck size={14}/> Watchlist and price alerts are stored in this browser. Browser notifications are optional. Upstox alerts evaluate live ticks; Yahoo alerts are checked on scheduled provider snapshot refresh while this workspace remains open.</p>
          </section>
          <p className="local-note"><ShieldCheck size={14}/> Watchlist is stored locally in this browser. Sign-in sync remains available for watchlist symbols; price alerts are local-only.</p>
        </>}
        
{page === 'activity' && <>
          <div className="section-row activity-heading">
            <div className="section-caption"><span className="section-number">01</span><div><h2>Local activity & diagnostics</h2><p>{activityEvents.length} recent events · newest first · this browser only</p></div></div>
            <div className="activity-actions"><button className="refresh-btn" onClick={exportActivityHistory} disabled={!activityEvents.length}><ArrowDownRight size={14}/> Export JSON</button><button className="row-save" onClick={clearActivityHistory} disabled={!activityEvents.length}>Clear history</button></div>
          </div>
          <section className="panel activity-panel">
            <div className="activity-filters">
              <div className="search-box"><Search size={14}/><input value={activitySearch} onChange={e => setActivitySearch(e.target.value)} placeholder="Search events or metadata…"/></div>
              <select className="select-dark" value={activityFilter} onChange={e => setActivityFilter(e.target.value)} aria-label="Filter activity events">
                <option value="all">All event types</option><option value="provider">Provider</option><option value="market_data">Market data</option><option value="watchlist">Watchlist</option><option value="alert">Price alerts</option><option value="journal">Journal</option><option value="system">System</option>
              </select>
            </div>
            <div className="activity-event-list">
              {visibleActivityEvents.length ? visibleActivityEvents.map(event => {
                const date = new Date(event.timestamp);
                const metadata = Object.entries(event.metadata || {}).map(([key,value]) => key.replaceAll('_',' ') + ': ' + String(value)).join(' · ');
                return <article className="activity-event" key={event.id}>
                  <span className={'activity-event-type type-' + event.type}>{event.type.replaceAll('_',' ').toUpperCase()}</span>
                  <div className="activity-event-main"><b>{event.message}</b>{metadata && <small>{metadata}</small>}</div>
                  <time dateTime={event.timestamp}>{Number.isFinite(date.getTime()) ? date.toLocaleString('en-IN') : event.timestamp}</time>
                </article>;
              }) : <div className="empty-state">No matching activity. Provider changes, manual refreshes, watchlist changes and alert triggers appear here.</div>}
            </div>
          </section>
          <p className="local-note"><ShieldCheck size={14}/> Activity history is stored locally in this browser, capped at 500 events, and excludes credential-like metadata. Exported JSON may still contain private symbols and workflow details; keep it private.</p>
        </>}
        
{page === 'journal' && <><div className="journal-layout"><section className="panel journal-form-panel"><div className="panel-heading"><div><h3>Log a trade</h3><p>Capture the plan, not just the outcome.</p></div><span className="journal-icon"><BookOpen size={17}/></span></div><form className="journal-form" onSubmit={submitJournal}><label>Symbol<select value={journalForm.symbol} onChange={e => setJournalForm({...journalForm,symbol:e.target.value})}>{stocks.map(s => <option key={s.symbol}>{s.symbol}</option>)}</select></label><label>Direction<select value={journalForm.side} onChange={e => setJournalForm({...journalForm,side:e.target.value})}><option>Long</option><option>Short</option></select></label><div className="form-two"><label>Entry price<input type="number" step="0.01" required value={journalForm.entry} onChange={e => setJournalForm({...journalForm,entry:e.target.value})} placeholder="0.00"/></label><label>Exit price<input type="number" step="0.01" required value={journalForm.exit} onChange={e => setJournalForm({...journalForm,exit:e.target.value})} placeholder="0.00"/></label></div><label>Trade notes<textarea value={journalForm.notes} onChange={e => setJournalForm({...journalForm,notes:e.target.value})} placeholder="What was the setup? What went well? What would you change?" rows="4"/></label><button className="primary-btn full-btn">Save trade <ArrowUpRight size={15}/></button></form></section><section className="panel journal-history"><div className="panel-heading"><div><h3>Trade history</h3><p>Your recent decisions and outcomes</p></div><span className="count-pill">{journal.length} logged</span></div>{journal.length ? <div className="journal-list">{journal.map(j => <div className="journal-entry" key={j.id}><div className="journal-symbol"><b>{j.symbol}</b><small>{j.created} · {j.side}</small></div><div className="journal-detail"><small>ENTRY → EXIT</small><b>{money(j.entry)} → {money(j.exit)}</b></div><div className={`journal-pnl ${j.pnl >= 0 ? 'up' : 'down'}`}>{j.pnl >= 0 ? '+' : ''}{money(j.pnl)}</div><button className="row-save" onClick={() => removeJournalEntry(j)}><X size={15}/></button>{j.notes && <p>{j.notes}</p>}</div>)}</div> : <div className="journal-empty"><div><BookOpen size={24}/></div><b>No trades logged yet</b><p>Your trade history will appear here after you save your first entry.</p></div>}</section></div><p className="local-note"><ShieldCheck size={14}/> Journal entries are saved in your browser's local storage. This is not a broker-connected execution record.</p></>}

        <footer className="app-footer"><span>© 2026 TradeX Analytics</span><span><ShieldCheck size={13}/> Market intelligence, not investment advice.</span><span>Built for focused decisions <span className="footer-heart">✦</span></span></footer>
      </div>
    </main>
    {showLogin && <LoginModal onClose={() => setShowLogin(false)} onLogin={setUser}/>}
    {notice && <div className="toast"><span className="toast-check">✓</span>{notice}</div>}
  </div></MarketDataProvider>;
}

export default App;