import React, { useEffect, useMemo, useState } from 'react';
import { Activity, ArrowUpRight, BrainCircuit, RefreshCw } from 'lucide-react';
import { backtestSMC, deleteSavedSMCScan, getSavedSMCScans, getSMCAnalysis, getSMCMultiTimeframe, saveSMCScan, scanSMC } from './api';
import './smc.css';

const INTERVALS = [
  ['5min', '5 MIN'], ['15min', '15 MIN'], ['30min', '30 MIN'],
  ['1h', '1 HOUR'], ['4h', '4 HOUR'], ['1day', '1 DAY'],
];

function money(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? '₹' + number.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—';
}

function Metric({ label, value, note }) {
  return <article className="smart-signal-card">
    <div><b>{label}</b>{note && <span>{note}</span>}</div>
    <strong className="smc-metric-value">{value ?? '—'}</strong>
  </article>;
}

function EventList({ title, subtitle, rows, renderRow }) {
  return <article className="smart-signal-card">
    <div><b>{title}</b><span>{subtitle}</span></div>
    {rows?.length ? rows.slice(-6).reverse().map((row, index) => renderRow(row, index)) : <small>No qualifying events in the selected candle window.</small>}
  </article>;
}

export default function SmartMoneyScanner({ provider, stocks = [], onOpenChart }) {
  const [symbol, setSymbol] = useState(stocks[0]?.symbol || '');
  const [interval, setInterval] = useState('15min');
  const [scanFilters, setScanFilters] = useState({ bias: 'any', min_score: '0', min_relative_volume: '', require_fresh_ob: false });
  const [scoreWeights, setScoreWeights] = useState({ structure: '35', momentum: '25', volume: '20', indicator_alignment: '20' });
  const [scanSymbolsInput, setScanSymbolsInput] = useState('');
  const [savedScans, setSavedScans] = useState([]);
  const [savedScanName, setSavedScanName] = useState('');
  const [selectedSavedScanId, setSelectedSavedScanId] = useState('');
  const [pendingSavedRun, setPendingSavedRun] = useState(false);
  const [scan, setScan] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [multiTimeframe, setMultiTimeframe] = useState(null);
  const [backtest, setBacktest] = useState(null);
  const [backtestSettings, setBacktestSettings] = useState({
    reward_risk: '2',
    max_hold: '30',
    spread_bps: '0',
    slippage_bps: '0',
    fee_per_unit_round_trip: '0',
    risk_budget: '',
    point_value: '1',
    quantity_step: '1',
  });
  const [loadingScan, setLoadingScan] = useState(false);
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);
  const [loadingBacktest, setLoadingBacktest] = useState(false);
  const [error, setError] = useState('');
  const [analysisError, setAnalysisError] = useState('');

  const symbols = useMemo(() => stocks.map(item => item.symbol).filter(Boolean), [stocks]);
  const scanUniverse = useMemo(() => scanSymbolsInput.trim() ? scanSymbolsInput.split(',').map(item => item.trim().toUpperCase()).filter(Boolean) : symbols, [scanSymbolsInput, symbols]);

  useEffect(() => {
    if (!symbol && symbols.length) setSymbol(symbols[0]);
    else if (symbol && symbols.length && !symbols.includes(symbol)) setSymbol(symbols[0]);
  }, [symbols, symbol]);

  async function loadSavedScans() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setSavedScans([]); return; }
    try {
      const rows = await getSavedSMCScans(token);
      setSavedScans(rows || []);
    } catch (err) { setError(err.message); }
  }

  async function saveCurrentScan() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to save a personal SMC scanner configuration.'); return; }
    if (!savedScanName.trim()) { setError('Enter a name for this saved scan.'); return; }
    try {
      const saved = await saveSMCScan({
        name: savedScanName.trim(),
        provider,
        interval,
        symbols: scanUniverse,
        filters: {
          ...scanFilters,
          min_score: Number(scanFilters.min_score),
          min_relative_volume: scanFilters.min_relative_volume === '' ? null : Number(scanFilters.min_relative_volume),
        },
        weights: Object.fromEntries(Object.entries(scoreWeights).map(([key,value]) => [key, Number(value)])),
      }, token);
      setSelectedSavedScanId(String(saved.id));
      setSavedScanName('');
      await loadSavedScans();
      setError('');
    } catch (err) { setError(err.message); }
  }

  function applySavedScan() {
    const saved = savedScans.find(item => String(item.id) === selectedSavedScanId);
    if (!saved) return;
    if (saved.provider !== provider) {
      setError(`This scan was saved for ${saved.provider}. Switch the global Data Source selector to that provider, then load it again.`);
      return;
    }
    setInterval(saved.interval);
    setScanSymbolsInput((saved.symbols || []).join(', '));
    setScanFilters({
      bias: saved.filters?.bias || 'any',
      min_score: String(saved.filters?.min_score ?? 0),
      min_relative_volume: saved.filters?.min_relative_volume == null ? '' : String(saved.filters.min_relative_volume),
      require_fresh_ob: Boolean(saved.filters?.require_fresh_ob),
    });
    setScoreWeights(Object.fromEntries(
      Object.entries(saved.weights || { structure: 35, momentum: 25, volume: 20, indicator_alignment: 20 })
        .map(([key,value]) => [key, String(value)])
    ));
    setPendingSavedRun(true);
    setError('');
  }

  async function removeSavedScan() {
    const token = localStorage.getItem('tradex_token');
    if (!token || !selectedSavedScanId) return;
    try {
      await deleteSavedSMCScan(selectedSavedScanId, token);
      setSelectedSavedScanId('');
      await loadSavedScans();
    } catch (err) { setError(err.message); }
  }

  async function loadScan() {
    setLoadingScan(true);
    setError('');
    try {
      const result = await scanSMC({
        provider, interval, symbols: scanUniverse, limit: 40,
        filters: { ...scanFilters, min_score: Number(scanFilters.min_score), min_relative_volume: scanFilters.min_relative_volume === '' ? null : Number(scanFilters.min_relative_volume) },
        weights: Object.fromEntries(Object.entries(scoreWeights).map(([key, value]) => [key, Number(value)])),
      });
      setScan(result);
    } catch (err) {
      setScan(null);
      setError(err.message);
    } finally {
      setLoadingScan(false);
    }
  }

  async function loadAnalysis() {
    if (!symbol) return;
    setLoadingAnalysis(true);
    setAnalysisError('');
    setBacktest(null);
    try {
      const result = await getSMCAnalysis(symbol, { provider, interval, outputsize: 240 });
      setAnalysis(result);
    } catch (err) {
      setAnalysis(null);
      setAnalysisError(err.message);
    } finally {
      setLoadingAnalysis(false);
    }
  }

  async function runBacktest() {
    if (!symbol) return;
    setLoadingBacktest(true);
    try {
      const result = await backtestSMC(symbol, {
        provider,
        interval,
        outputsize: 300,
        reward_risk: Number(backtestSettings.reward_risk),
        max_hold: Number(backtestSettings.max_hold),
        spread_bps: Number(backtestSettings.spread_bps),
        slippage_bps: Number(backtestSettings.slippage_bps),
        fee_per_unit_round_trip: Number(backtestSettings.fee_per_unit_round_trip),
        risk_budget: backtestSettings.risk_budget === '' ? undefined : Number(backtestSettings.risk_budget),
        point_value: Number(backtestSettings.point_value),
        quantity_step: Number(backtestSettings.quantity_step),
      });
      setBacktest(result);
    } catch (err) {
      setBacktest({ error: err.message });
    } finally {
      setLoadingBacktest(false);
    }
  }

  useEffect(() => { loadScan(); }, [provider, interval, symbols.join(',')]);
  useEffect(() => { loadSavedScans(); }, []);
  useEffect(() => {
    if (pendingSavedRun) {
      setPendingSavedRun(false);
      loadScan();
    }
  }, [pendingSavedRun]);
  useEffect(() => { loadAnalysis(); }, [provider, interval, symbol]);

  useEffect(() => {
    if (!symbol) return;
    let active = true;
    setMultiTimeframe(null);
    getSMCMultiTimeframe(symbol, { provider, intervals: ['5min', '15min', '1h', '4h'], outputsize: 180 })
      .then(result => { if (active) setMultiTimeframe(result); })
      .catch(() => { if (active) setMultiTimeframe(null); });
    return () => { active = false; };
  }, [provider, symbol]);

  const summary = analysis?.summary || {};
  const indicators = analysis?.indicators || {};

  return <div className="smc-page">
    <section className="panel smart-money-panel">
      <div className="panel-heading">
        <div>
          <h3><BrainCircuit size={16} style={{ verticalAlign: 'middle', marginRight: 7 }}/> Smart Money Concepts Engine</h3>
          <p>Reusable price-action analysis · shared TradeX {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'} data feed</p>
        </div>
        <div className="smc-toolbar">
          <select className="select-dark" value={interval} onChange={event => setInterval(event.target.value)}>
            {INTERVALS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
          <button className="refresh-btn" onClick={loadScan} disabled={loadingScan}><RefreshCw size={13}/> {loadingScan ? 'Scanning…' : 'Refresh scan'}</button>
        </div>
      </div>
      <div className="smc-source-line">
        <span className="breadth-dot green"/> Source: <b>{provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'}</b>
        <span>·</span><span>{scan?.count ?? 0} symbols analysed</span>
        <span>·</span><span>Scores are confluence rankings, not win probabilities</span>
      </div>
      <div className="smc-scan-controls">
        <label>Bias <select className="select-dark" value={scanFilters.bias} onChange={event => setScanFilters({...scanFilters,bias:event.target.value})}><option value="any">Any</option><option value="bullish">Bullish</option><option value="bearish">Bearish</option><option value="neutral">Neutral</option></select></label>
        <label>Minimum score <input type="number" min="0" max="100" value={scanFilters.min_score} onChange={event => setScanFilters({...scanFilters,min_score:event.target.value})}/></label>
        <label>Minimum relative volume <input type="number" min="0" step="0.1" placeholder="No filter" value={scanFilters.min_relative_volume} onChange={event => setScanFilters({...scanFilters,min_relative_volume:event.target.value})}/></label>
        <label className="smc-check-filter"><input type="checkbox" checked={scanFilters.require_fresh_ob} onChange={event => setScanFilters({...scanFilters,require_fresh_ob:event.target.checked})}/> Require fresh order block</label>
        <div className="smc-weight-controls">
          <span>Score weights</span>
          {Object.entries(scoreWeights).map(([key,value])=><label key={key}>{key.replaceAll('_',' ')}<input type="number" min="0" max="100" value={value} onChange={event => setScoreWeights({...scoreWeights,[key]:event.target.value})}/></label>)}
        </div>
        <button className="refresh-btn" onClick={loadScan} disabled={loadingScan}>{loadingScan ? 'Applying…' : 'Apply filters & weights'}</button>
      </div>
      <div className="smc-saved-config">
        <label>Symbol universe <input value={scanSymbolsInput} onChange={event=>setScanSymbolsInput(event.target.value)} placeholder="Blank = current tracked stock universe; or comma-separated symbols"/></label>
        <label>Save current scan <input value={savedScanName} onChange={event=>setSavedScanName(event.target.value)} placeholder="e.g. NIFTY high volume breakouts" maxLength={80}/></label>
        <button className="refresh-btn" onClick={saveCurrentScan}>Save configuration</button>
        <label>Saved configurations <select className="select-dark" value={selectedSavedScanId} onChange={event=>setSelectedSavedScanId(event.target.value)}><option value="">Choose saved scan</option>{savedScans.map(item=><option key={item.id} value={item.id}>{item.name} · {item.provider} · {item.interval}</option>)}</select></label>
        <button className="control-btn" onClick={applySavedScan} disabled={!selectedSavedScanId}>Load saved scan</button>
        <button className="control-btn" onClick={removeSavedScan} disabled={!selectedSavedScanId}>Delete saved scan</button>
      </div>
      {error && <div className="data-notice sample"><span>SCANNER ERROR</span>{error}</div>}
      {loadingScan && !scan && <div className="empty-state">Scanning symbols using the selected provider…</div>}
      {scan && <div className="table-scroll">
        <table className="stock-table wide-table smc-table">
          <thead><tr><th>RANK / SYMBOL</th><th>BIAS</th><th>SETUP SCORE</th><th>LAST PRICE</th><th>REL. VOLUME</th><th>FRESH OB</th><th>TIMEFRAME</th></tr></thead>
          <tbody>{scan.results.map((item, index) => <tr key={item.symbol} className={symbol === item.symbol ? 'smc-selected-row' : ''} onClick={() => setSymbol(item.symbol)}>
            <td><b>{String(index + 1).padStart(2, '0')} · {item.symbol}</b></td>
            <td><span className={'side-pill ' + (item.bias === 'bullish' ? 'bullish' : item.bias === 'bearish' ? 'bearish' : 'neutral')}>{item.bias}</span></td>
            <td><div className="strength-cell"><div className="strength-track"><i style={{ width: item.score + '%' }}/></div><small>{item.score}/100</small></div></td>
            <td className="mono">{money(item.last_price)}</td>
            <td className="mono">{item.relative_volume == null ? 'N/A' : item.relative_volume.toFixed(2) + 'x'}</td>
            <td className="mono">{item.active_order_blocks}</td>
            <td>{item.interval}</td>
          </tr>)}</tbody>
        </table>
        {!scan.results.length && <div className="empty-state">No valid candle history was returned by this provider.</div>}
      </div>}
      {scan?.errors?.length > 0 && <p className="local-note">{scan.errors.length} symbol(s) could not be analysed. The selected provider may not cover every symbol or interval.</p>}
    </section>

    <section className="panel smart-money-panel">
      <div className="panel-heading">
        <div><h3>Symbol analysis</h3><p>Choose a symbol from the scanner or your TradeX universe.</p></div>
        <div className="smc-toolbar">
          <select className="select-dark" value={symbol} onChange={event => setSymbol(event.target.value)}>
            {symbols.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
          {onOpenChart && <button className="control-btn" onClick={() => onOpenChart(symbol)}>Open chart <ArrowUpRight size={13}/></button>}
        </div>
      </div>
      {analysisError && <div className="data-notice sample"><span>ANALYSIS ERROR</span>{analysisError}</div>}
      {loadingAnalysis && !analysis && <div className="empty-state">Calculating structure, zones and indicators…</div>}
      {analysis && <>
        {multiTimeframe && <section className="smc-mtf-panel">
          <div className="smc-mtf-heading"><b>MULTI-TIMEFRAME AGREEMENT</b><span className={'side-pill ' + (multiTimeframe.overall_bias === 'bullish' ? 'bullish' : multiTimeframe.overall_bias === 'bearish' ? 'bearish' : 'neutral')}>{multiTimeframe.overall_bias.toUpperCase()}</span></div>
          <div className="smc-mtf-grid">{multiTimeframe.timeframes.map(frame => <article key={frame.interval}><small>{frame.interval.toUpperCase()}</small><strong className={frame.bias === 'bullish' ? 'up' : frame.bias === 'bearish' ? 'down' : ''}>{frame.bias.toUpperCase()}</strong><span>Score {frame.score}/100</span><span>Support {money(frame.support)}</span><span>Resistance {money(frame.resistance)}</span></article>)}</div>
          {multiTimeframe.errors?.length > 0 && <small className="local-note">{multiTimeframe.errors.length} timeframe(s) unavailable from this provider.</small>}
        </section>}
        <div className="smart-money-grid smc-metrics-grid">
          <Metric label="MARKET BIAS" value={summary.bias?.toUpperCase()} note={'Structure: ' + (summary.trend || 'unknown')}/>
          <Metric label="CONFLUENCE SCORE" value={(summary.setup_score ?? '—') + (summary.setup_score == null ? '' : '/100')} note="Not a probability"/>
          <Metric label="LAST PRICE" value={money(summary.last_price)} note={analysis.interval}/>
          <Metric label="ATR" value={money(indicators.atr)} note="14-bar true-range average"/>
          <Metric label="RSI (14)" value={indicators.rsi_14 ?? '—'} note="Momentum"/>
          <Metric label="MACD HISTOGRAM" value={indicators.macd_histogram ?? '—'} note="MACD − signal"/>
          <Metric label="EMA 9 / 21 / 50" value={[indicators.ema_9, indicators.ema_21, indicators.ema_50].filter(Number.isFinite).map(value => value.toFixed(2)).join(' / ') || '—'} note="Trend context"/>
          <Metric label="RELATIVE VOLUME" value={summary.relative_volume == null ? 'N/A' : summary.relative_volume + 'x'} note="Latest vs prior 20 bars"/>
          <Metric label="VWAP" value={money(indicators.vwap)} note="Volume-weighted average"/>
          <Metric label="SMA 20 / 50" value={[indicators.sma_20, indicators.sma_50].filter(Number.isFinite).map(value => value.toFixed(2)).join(' / ') || '—'} note="Simple moving averages"/>
          <Metric label="BOLLINGER 20" value={money(indicators.bollinger_lower_20) + ' — ' + money(indicators.bollinger_upper_20)} note="20-bar mean ± 2 standard deviations"/>
          <Metric label="ADX 14" value={indicators.adx_14 ?? '—'} note={'+DI ' + (indicators.plus_di_14 ?? '—') + ' · −DI ' + (indicators.minus_di_14 ?? '—')}/>
          <Metric label="STOCHASTIC 14" value={(indicators.stochastic_k_14 ?? '—') + ' / ' + (indicators.stochastic_d_3 ?? '—')} note="%K / %D"/>
          <Metric label="SUPERTREND 10×3" value={money(indicators.supertrend_10_3)} note={(indicators.supertrend_direction || 'unknown').toUpperCase()}/>
          <Metric label="LAST-CANDLE PIVOTS" value={money(indicators.last_candle_pivot)} note={'R1 ' + money(indicators.last_candle_r1) + ' · S1 ' + money(indicators.last_candle_s1)}/>
          <Metric label="R2 / S2" value={money(indicators.last_candle_r2) + ' / ' + money(indicators.last_candle_s2)} note="Derived from latest candle H/L/C"/>
          <Metric label="VOLUME PROFILE NODES" value={(indicators.volume_profile_high_volume_nodes || []).map(item => money(item.price)).join(' · ') || '—'} note="12-bin volume-weighted typical-price approximation"/>
          <Metric label="SUPPORT" value={money(summary.support)} note="Nearest confirmed swing low"/>
          <Metric label="RESISTANCE" value={money(summary.resistance)} note="Nearest confirmed swing high"/>
        </div>
        <div className="smart-money-grid">
          <EventList title="ORDER BLOCKS" subtitle="Fresh / mitigated / invalidated" rows={analysis.order_blocks} renderRow={(zone, index) =>
            <p key={'ob-' + zone.index + '-' + index}><i className={zone.side === 'bullish' ? 'smart-bull-dot' : 'smart-bear-dot'}/><strong>{zone.side.toUpperCase()}</strong><span>{money(zone.low)} – {money(zone.high)}</span><em>{zone.status}</em></p>}/>
          <EventList title="STRUCTURE BREAKS" subtitle="Confirmed BOS / CHoCH" rows={analysis.structure_breaks} renderRow={(event, index) =>
            <p key={'break-' + event.index + '-' + index}><i className={event.side === 'bullish' ? 'smart-bull-dot' : 'smart-bear-dot'}/><strong>{event.type}</strong><span>{money(event.level)}</span><em>{event.side}</em></p>}/>
          <EventList title="FAIR VALUE GAPS" subtitle="Open / mitigated / filled" rows={analysis.fair_value_gaps} renderRow={(gap, index) =>
            <p key={'fvg-' + gap.index + '-' + index}><i className="smart-gap-dot"/><strong>{gap.side.toUpperCase()}</strong><span>{money(gap.low)} – {money(gap.high)}</span><em>{gap.status}</em></p>}/>
          <EventList title="LIQUIDITY SWEEPS" subtitle="Wick through + close back" rows={analysis.liquidity_sweeps} renderRow={(event, index) =>
            <p key={'sweep-' + event.index + '-' + index}><i className="smart-sweep-dot"/><strong>{event.side.includes('buy') ? 'BSL' : 'SSL'}</strong><span>{money(event.level)}</span><em>{event.side}</em></p>}/>
        </div>
        <div className="smc-backtest">
          <div><b>Historical OB retest study</b><small>Rule-based candle simulation · midpoint retest entry · stop-first tie handling</small></div>
          <button className="refresh-btn" onClick={runBacktest} disabled={loadingBacktest}><Activity size={13}/>{loadingBacktest ? 'Testing…' : 'Run backtest'}</button>
        </div>
        <div className="smc-backtest-inputs">
          {Object.entries(backtestSettings).map(([key, value]) => <label key={key}>
            {key.replaceAll('_', ' ')}
            <input
              type="number"
              min="0"
              step="any"
              value={value}
              placeholder={key === 'risk_budget' ? 'No sizing' : ''}
              onChange={event => setBacktestSettings(current => ({ ...current, [key]: event.target.value }))}
            />
          </label>)}
        </div>
        <p className="local-note">Spread is entered as a round-trip basis-point estimate; slippage is per side; fees are currency per unit round trip. Leave costs at zero only when you intentionally want a gross baseline. A risk budget sizes units by stop distance × point value, rounded down to the quantity step.</p>
        {backtest?.error && <div className="data-notice sample"><span>BACKTEST ERROR</span>{backtest.error}</div>}
        {backtest?.summary && <div className="smc-backtest-results">
          <Metric label="CLOSED TRADES" value={backtest.summary.trades}/>
          <Metric label="GROSS WIN RATE" value={backtest.summary.win_rate == null ? 'N/A' : backtest.summary.win_rate + '%'}/>
          <Metric label="GROSS EXPECTANCY" value={backtest.summary.gross_expectancy_r == null ? 'N/A' : backtest.summary.gross_expectancy_r + 'R'}/>
          <Metric label="NET EXPECTANCY" value={backtest.summary.net_expectancy_r == null ? 'N/A' : backtest.summary.net_expectancy_r + 'R'}/>
          <Metric label="NET WIN RATE" value={backtest.summary.net_win_rate == null ? 'N/A' : backtest.summary.net_win_rate + '%'}/>
          <Metric label="TOTAL COSTS" value={money(backtest.summary.total_estimated_costs)}/>
          <Metric label="NET P&L" value={money(backtest.summary.total_net_pnl)}/>
          <Metric label="OPEN / UNRESOLVED" value={backtest.summary.open}/>
        </div>}
        {backtest?.trades?.length > 0 && <div className="table-scroll">
          <table className="stock-table wide-table smc-table">
            <thead><tr><th>SIDE</th><th>ENTRY</th><th>STOP</th><th>TARGET</th><th>OUTCOME</th><th>UNITS</th><th>GROSS R</th><th>NET R</th><th>EST. COSTS</th><th>NET P&L</th></tr></thead>
            <tbody>{backtest.trades.slice(-20).reverse().map((trade, index) => <tr key={trade.entry_index + '-' + index}>
              <td>{trade.side}</td>
              <td className="mono">{money(trade.entry)}</td>
              <td className="mono">{money(trade.stop)}</td>
              <td className="mono">{money(trade.target)}</td>
              <td>{trade.outcome}</td>
              <td className="mono">{trade.quantity_units}</td>
              <td className="mono">{trade.gross_r_multiple == null ? '—' : trade.gross_r_multiple + 'R'}</td>
              <td className="mono">{trade.net_r_multiple == null ? '—' : trade.net_r_multiple + 'R'}</td>
              <td className="mono">{money(trade.estimated_costs)}</td>
              <td className="mono">{money(trade.net_pnl)}</td>
            </tr>)}</tbody>
          </table>
        </div>}
        {backtest?.settings && <p className="local-note">Applied assumptions: {backtest.settings.spread_bps_round_trip} bps spread round trip · {backtest.settings.slippage_bps_per_side} bps slippage per side · {money(backtest.settings.fee_per_unit_round_trip)} per unit fee · risk budget {money(backtest.settings.risk_budget)} · point value {backtest.settings.point_value} · quantity step {backtest.settings.quantity_step}.</p>}
        <p className="smart-money-disclaimer">{analysis.disclaimer} Costs are user-entered assumptions, not historical bid/ask or guaranteed fills. Entry remains an order-block midpoint, and the simulation excludes actual liquidity, queue position and partial execution. Historical results do not predict future performance.</p>
      </>}
    </section>
  </div>;
}
