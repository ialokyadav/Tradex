import React, { useEffect, useRef, useState } from 'react';
import { useMarketData } from '../features/market/MarketDataContext';
import { isFreshMarketTick } from '../features/market/marketDataUtils.js';

function candleTimeKey(candle) {
  const value = candle?.time ?? candle?.timestamp ?? candle?.ts;
  if (value == null) return '';
  const numeric = typeof value === 'number' || /^\d+(?:\.\d+)?$/.test(String(value).trim())
    ? Number(value) : null;
  const timestamp = numeric != null ? (numeric < 1e12 ? numeric * 1000 : numeric) : Date.parse(value);
  return Number.isFinite(timestamp) ? String(Math.round(timestamp)) : String(value);
}

function emaSeries(candles, period) {
  const alpha = 2 / (period + 1);
  let previous = null;
  return candles.map((candle, index) => {
    const close = Number(candle.close);
    if (!Number.isFinite(close)) return null;
    previous = previous == null ? close : alpha * close + (1 - alpha) * previous;
    return index >= period - 1 ? previous : null;
  });
}

function bollingerSeries(candles, period = 20, deviations = 2) {
  return candles.map((_, index) => {
    if (index < period - 1) return null;
    const window = candles.slice(index - period + 1, index + 1).map(item => Number(item.close));
    if (window.some(value => !Number.isFinite(value))) return null;
    const mean = window.reduce((sum, value) => sum + value, 0) / period;
    const variance = window.reduce((sum, value) => sum + (value - mean) ** 2, 0) / period;
    const deviation = Math.sqrt(variance);
    return { middle: mean, upper: mean + deviations * deviation, lower: mean - deviations * deviation };
  });
}

function sessionVwapSeries(candles) {
  let currentSession = null;
  let cumulativePV = 0;
  let cumulativeVolume = 0;
  return candles.map(candle => {
    const timeValue = candle.time ?? candle.timestamp ?? candle.ts;
    const numericTime = typeof timeValue === 'number' || /^\\d+(?:\\.\\d+)?$/.test(String(timeValue || '').trim())
      ? Number(timeValue)
      : null;
    const parsed = numericTime != null
      ? new Date(numericTime < 1e12 ? numericTime * 1000 : numericTime)
      : new Date(timeValue);
    const volume = Number(candle.volume ?? candle.vol);
    const high = Number(candle.high);
    const low = Number(candle.low);
    const close = Number(candle.close);
    if (!Number.isFinite(parsed.getTime()) || ![volume, high, low, close].every(Number.isFinite) || volume <= 0) return null;
    const sessionKey = parsed.toISOString().slice(0, 10);
    if (sessionKey !== currentSession) {
      currentSession = sessionKey;
      cumulativePV = 0;
      cumulativeVolume = 0;
    }
    const typical = (high + low + close) / 3;
    cumulativePV += typical * volume;
    cumulativeVolume += volume;
    return cumulativeVolume > 0 ? cumulativePV / cumulativeVolume : null;
  });
}

export default function PriceChart({ stock, provider, linkedRange, onLinkedRangeChange, syncCrosshairTime, onSyncCrosshairTimeChange }) {
  const { ticks } = useMarketData();
  const liveTick = provider === 'upstox' && stock.instrument_key ? ticks[stock.instrument_key] : null;
  const liveTickFresh = isFreshMarketTick(liveTick);
  const liveTickPrice = liveTickFresh && Number.isFinite(Number(liveTick?.ltp)) && Number(liveTick.ltp) > 0 ? Number(liveTick.ltp) : null;
  const [localRange, setLocalRange] = useState('15m');
  const range = linkedRange || localRange;
  const setRange = value => { setLocalRange(value); onLinkedRangeChange?.(value); };
  const [showZones, setShowZones] = useState(true);
  const [candles, setCandles] = useState([]);
  const [nextBefore, setNextBefore] = useState(null);
  const [hasMoreCandles, setHasMoreCandles] = useState(false);
  const [isLoadingOlder, setIsLoadingOlder] = useState(false);
  const [olderCandlesError, setOlderCandlesError] = useState('');
  const historyExpandedRef = useRef(false);
  const [chartSource, setChartSource] = useState('loading');
  const [orderBlocks, setOrderBlocks] = useState([]);
  const [structure, setStructure] = useState(null);
  const [indicators, setIndicators] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_chart_indicators_' + stock.symbol) || '{}');
      return { ema20: false, ema50: false, vwap: false, bollinger: false, ...saved };
    } catch {
      return { ema20: false, ema50: false, vwap: false, bollinger: false };
    }
  });
  const [chartTemplate, setChartTemplate] = useState(() => { try { return localStorage.getItem('tradex_chart_template_' + stock.symbol) || 'custom'; } catch { return 'custom'; } });
  const [indicatorsSymbol, setIndicatorsSymbol] = useState(stock.symbol);
  const defaultIndicatorSettings = { emaFast: 20, emaSlow: 50, bollingerPeriod: 20, bollingerDeviation: 2 };
  const [settingsSymbol, setSettingsSymbol] = useState(stock.symbol);
  const [indicatorSettings, setIndicatorSettings] = useState(() => {
    try { return { ...defaultIndicatorSettings, ...JSON.parse(localStorage.getItem('tradex_chart_indicator_settings_' + stock.symbol) || '{}') }; }
    catch { return defaultIndicatorSettings; }
  });
  const [levelsSymbol, setLevelsSymbol] = useState(stock.symbol);
  const [manualLevels, setManualLevels] = useState(() => {
    try { return JSON.parse(localStorage.getItem('tradex_chart_levels_' + stock.symbol) || '[]'); }
    catch { return []; }
  });
  const [drawingMode, setDrawingMode] = useState(false);
  const [drawingType, setDrawingType] = useState('level');
  const [drawingStart, setDrawingStart] = useState(null);
  const [drawingsSymbol, setDrawingsSymbol] = useState(stock.symbol);
  const [drawings, setDrawings] = useState(() => { try { return JSON.parse(localStorage.getItem('tradex_chart_drawings_' + stock.symbol) || '[]'); } catch { return []; } });
  const [reviewAnnotations, setReviewAnnotations] = useState([]);
  const [crosshair, setCrosshair] = useState(null);
  const API = import.meta.env.VITE_API_BASE || '';

  useEffect(() => {
    let alive = true;
    const interval = ({ '5m': '5min', '15m': '15min', '1H': '1h', '4H': '4h', '1D': '1day' })[range] || '15min';
    historyExpandedRef.current = false;
    setCandles([]);
    setNextBefore(null);
    setHasMoreCandles(false);
    setOlderCandlesError('');
    setChartSource('loading');
    setStructure(null);
    setOrderBlocks([]);

    setReviewAnnotations([]);
    const refresh = () => {
      const token = localStorage.getItem('tradex_token');
      const reviewRequest = token
        ? fetch(API + '/api/smc/review-journal/?symbol=' + encodeURIComponent(stock.symbol) + '&limit=100', {
            headers: { Authorization: 'Token ' + token },
          }).then(response => {
            if (!response.ok) throw new Error('Saved review annotations unavailable.');
            return response.json();
          })
        : Promise.resolve({ results: [] });
      return Promise.allSettled([
      fetch(API + '/api/market/candles/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&outputsize=180&provider=' + encodeURIComponent(provider)).then(response => {
        if (!response.ok) throw new Error('No candle feed');
        return response.json();
      }),
      fetch(API + '/api/market/order-blocks/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&provider=' + encodeURIComponent(provider)).then(response => {
        if (!response.ok) throw new Error('No order-block feed');
        return response.json();
      }),
      fetch(API + '/api/smc/analyze/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&provider=' + encodeURIComponent(provider) + '&outputsize=180').then(response => {
        if (!response.ok) throw new Error('No structure feed');
        return response.json();
      }),
      reviewRequest,
    ]).then(results => {
      if (!alive) return;
      const candleResult = results[0];
      const zoneResult = results[1];
      const structureResult = results[2];
      const reviewResult = results[3];

      if (reviewResult.status === 'fulfilled') {
        const rows = reviewResult.value.results || [];
        const annotations = rows
          .filter(item => item.status !== 'ARCHIVED' && item.symbol === stock.symbol)
          .flatMap(item => (item.annotations || []).map((annotation, index) => ({
            ...annotation,
            review_id: item.id,
            key: String(item.id) + '-' + index,
          })))
          .filter(item => Number.isFinite(Number(item.price)) && Number(item.price) > 0)
          .slice(0, 30);
        setReviewAnnotations(annotations);
      } else {
        setReviewAnnotations([]);
      }

      if (structureResult.status === 'fulfilled') {
        setStructure(structureResult.value);
        setOrderBlocks(structureResult.value.order_blocks || []);
      } else {
        setStructure(null);
        setOrderBlocks(zoneResult.status === 'fulfilled' ? (zoneResult.value.zones || []) : []);
      }

      if (candleResult.status === 'fulfilled' && candleResult.value.candles?.length > 5) {
        setCandles(current => {
          const byTime = new Map(current.map(item => [candleTimeKey(item), item]));
          candleResult.value.candles.forEach(item => byTime.set(candleTimeKey(item), item));
          return [...byTime.values()].sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
        });
        if (!historyExpandedRef.current) {
          setNextBefore(current => current || candleResult.value.next_before || null);
          setHasMoreCandles(current => current || Boolean(candleResult.value.has_more));
        }
        setChartSource(candleResult.value.source || provider);
      } else {
        setCandles([]);
        setNextBefore(null);
        setHasMoreCandles(false);
        setChartSource('unavailable');
      }
      });
    };

    refresh();
    const timer = setInterval(refresh, 60000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [stock.symbol, range, provider, API]);
  
  async function loadOlderCandles() {
    if (!nextBefore || !hasMoreCandles || isLoadingOlder) return;
    const interval = ({ '5m': '5min', '15m': '15min', '1H': '1h', '4H': '4h', '1D': '1day' })[range] || '15min';
    setIsLoadingOlder(true);
    setOlderCandlesError('');
    try {
      const url = API + '/api/market/candles/' + encodeURIComponent(stock.symbol)
        + '/?interval=' + interval + '&outputsize=180&provider=' + encodeURIComponent(provider)
        + '&before=' + encodeURIComponent(nextBefore);
      const response = await fetch(url);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load older candles.');
      const older = Array.isArray(data.candles) ? data.candles : [];
      historyExpandedRef.current = true;
      if (!older.length || data.next_before === nextBefore) {
        setHasMoreCandles(false);
        setNextBefore(null);
        return;
      }
      setCandles(current => {
        const byTime = new Map(current.map(item => [candleTimeKey(item), item]));
        older.forEach(item => byTime.set(candleTimeKey(item), item));
        return [...byTime.values()].sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
      });
      setNextBefore(data.next_before || null);
      setHasMoreCandles(Boolean(data.has_more && data.next_before));
    } catch (error) {
      setOlderCandlesError(error.message || 'Unable to load older candles.');
    } finally {
      setIsLoadingOlder(false);
    }
  }

  useEffect(() => {
    if (indicatorsSymbol !== stock.symbol) return;
    try {
      localStorage.setItem('tradex_chart_indicators_' + stock.symbol, JSON.stringify(indicators));
      localStorage.setItem('tradex_chart_template_' + stock.symbol, chartTemplate);
    } catch { /* Browser storage may be disabled. */ }
  }, [indicators, chartTemplate, stock.symbol, indicatorsSymbol]);

  useEffect(() => {
    if (settingsSymbol !== stock.symbol) return;
    try { localStorage.setItem('tradex_chart_indicator_settings_' + stock.symbol, JSON.stringify(indicatorSettings)); }
    catch { /* Browser storage may be disabled. */ }
  }, [indicatorSettings, settingsSymbol, stock.symbol]);
  
  useEffect(() => {
    try {
      const savedIndicators = JSON.parse(localStorage.getItem('tradex_chart_indicators_' + stock.symbol) || '{}');
      setIndicators({ ema20: false, ema50: false, vwap: false, bollinger: false, ...savedIndicators });
      setChartTemplate(localStorage.getItem('tradex_chart_template_' + stock.symbol) || 'custom');
      setIndicatorSettings({ ...defaultIndicatorSettings, ...JSON.parse(localStorage.getItem('tradex_chart_indicator_settings_' + stock.symbol) || '{}') });
      setSettingsSymbol(stock.symbol);
      setIndicatorsSymbol(stock.symbol);
    } catch {
      setIndicators({ ema20: false, ema50: false, vwap: false, bollinger: false });
      setChartTemplate('custom');
      setIndicatorSettings(defaultIndicatorSettings);
      setSettingsSymbol(stock.symbol);
      setIndicatorsSymbol(stock.symbol);
    }
    try {
      setManualLevels(JSON.parse(localStorage.getItem('tradex_chart_levels_' + stock.symbol) || '[]'));
      setLevelsSymbol(stock.symbol);
    } catch {
      setManualLevels([]);
      setLevelsSymbol(stock.symbol);
    }
    setCrosshair(null);
    setDrawingMode(false);
    setDrawingStart(null);
    try { setDrawings(JSON.parse(localStorage.getItem('tradex_chart_drawings_' + stock.symbol) || '[]')); } catch { setDrawings([]); }
    setDrawingsSymbol(stock.symbol);
  }, [stock.symbol]);

  useEffect(() => {
    if (levelsSymbol !== stock.symbol) return;
    try { localStorage.setItem('tradex_chart_levels_' + stock.symbol, JSON.stringify(manualLevels)); }
    catch { /* Browser storage may be disabled. */ }
  }, [manualLevels, stock.symbol, levelsSymbol]);

  useEffect(() => {
    if (drawingsSymbol !== stock.symbol) return;
    try { localStorage.setItem('tradex_chart_drawings_' + stock.symbol, JSON.stringify(drawings)); }
    catch { /* Browser storage may be disabled. */ }
  }, [drawings, stock.symbol, drawingsSymbol]);

  function applyChartTemplate(template) {
    const presets = {
      classic: { ema20: false, ema50: false, vwap: false, bollinger: false },
      trend: { ema20: true, ema50: true, vwap: false, bollinger: false },
      intraday: { ema20: true, ema50: false, vwap: true, bollinger: false },
      volatility: { ema20: false, ema50: false, vwap: false, bollinger: true },
      all: { ema20: true, ema50: true, vwap: true, bollinger: true },
    };
    if (presets[template]) setIndicators(presets[template]);
    setChartTemplate(template);
  }

  const indicatorButtons = [
    ['ema20', 'EMA ' + indicatorSettings.emaFast],
    ['ema50', 'EMA ' + indicatorSettings.emaSlow],
    ['vwap', 'VWAP'],
    ['bollinger', 'BB ' + indicatorSettings.bollingerPeriod + ',' + indicatorSettings.bollingerDeviation],
  ].map(([key, label]) => (
    <button key={key} className={'icon-tool ' + (indicators[key] ? 'active' : '')}
      onClick={() => { setIndicators(current => ({ ...current, [key]: !current[key] })); setChartTemplate('custom'); }}
      title={'Toggle ' + label}>{label}</button>
  ));

  if (!candles.length) {
    return <div className="chart-wrap">
      <div className="chart-toolbar">
        <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
        <div className="chart-tools">
          {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => setRange(value)} className={'time-btn ' + (range === value ? 'active' : '')}>{value}</button>)}{indicatorButtons}<select className="select-dark" aria-label="Chart template" value={chartTemplate} onChange={event => applyChartTemplate(event.target.value)}><option value="custom">Custom</option><option value="classic">Classic</option><option value="trend">Trend</option><option value="intraday">Intraday</option><option value="volatility">Volatility</option><option value="all">All indicators</option></select><select className="select-dark" aria-label="Chart template" value={chartTemplate} onChange={event => applyChartTemplate(event.target.value)}><option value="custom">Custom</option><option value="classic">Classic</option><option value="trend">Trend</option><option value="intraday">Intraday</option><option value="volatility">Volatility</option><option value="all">All indicators</option></select>
        </div>
      </div>
      <div className="empty-state">{chartSource === 'loading' ? 'Loading ' + (provider === 'yahoo' ? 'Yahoo Finance' : 'Upstox') + ' candles…' : 'No candle data returned by ' + (provider === 'yahoo' ? 'Yahoo Finance' : 'Upstox') + '. Switch providers or choose another interval. No sample candles are displayed.'}</div>
    </div>;
  }

  const w = 760, h = 280, left = 12, right = 58, top = 14, bottom = 25;
  const levelValues = [
    ...orderBlocks.flatMap(zone => [Number(zone.low), Number(zone.high)]),
    ...(structure?.fair_value_gaps || []).flatMap(zone => [Number(zone.low), Number(zone.high)]),
    ...(structure?.structure_breaks || []).map(event => Number(event.level)),
    ...(structure?.liquidity_sweeps || []).map(event => Number(event.level)),
    ...manualLevels.map(level => Number(level.price)),
    ...drawings.flatMap(item => [Number(item.startPrice), Number(item.endPrice)]),
    ...reviewAnnotations.map(annotation => Number(annotation.price)),
    ...(liveTickPrice != null ? [liveTickPrice] : stock.price_source === 'UPSTOX_V3_LIVE' ? [Number(stock.price)] : []),
  ].filter(Number.isFinite);
  const ema20 = emaSeries(candles, indicatorSettings.emaFast);
  const ema50 = emaSeries(candles, indicatorSettings.emaSlow);
  const vwap = range === '1D' ? candles.map(() => null) : sessionVwapSeries(candles);
  const bollinger = bollingerSeries(candles, indicatorSettings.bollingerPeriod, indicatorSettings.bollingerDeviation);
  const visibleIndicatorValues = [
    ...(indicators.ema20 ? ema20 : []),
    ...(indicators.ema50 ? ema50 : []),
    ...(indicators.vwap ? vwap : []),
    ...(indicators.bollinger ? bollinger.flatMap(value => value ? [value.upper, value.lower] : []) : []),
  ].filter(value => Number.isFinite(value));
  const min = Math.min(...candles.map(candle => candle.low), Number(stock.low), ...levelValues, ...visibleIndicatorValues) * 0.998;
  const max = Math.max(...candles.map(candle => candle.high), Number(stock.high), ...levelValues, ...visibleIndicatorValues) * 1.002;
  const y = value => top + (max - value) / (max - min) * (h - top - bottom);
  const x = index => left + index * ((w - left - right) / candles.length) + 3;
  const candleW = Math.max(4, (w - left - right) / candles.length * 0.48);
  const last = liveTickPrice != null
    ? liveTickPrice
    : stock.price_source === 'UPSTOX_V3_LIVE' && Number.isFinite(Number(stock.price))
      ? Number(stock.price)
      : candles[candles.length - 1].close;
  const priceLineY = y(last);
  const labels = Array.from({ length: 5 }, (_, index) => max - (max - min) * index / 4);

  function updateCrosshair(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const localX = (event.clientX - rect.left) / rect.width * w;
    const localY = (event.clientY - rect.top) / rect.height * h;
    if (localX < left || localX > w - right || localY < top || localY > h - bottom) {
      setCrosshair(null);
      return;
    }
    const step = (w - left - right) / candles.length;
    const index = Math.max(0, Math.min(candles.length - 1, Math.round((localX - left - 3) / step)));
    const price = max - (localY - top) / (h - top - bottom) * (max - min);
    setCrosshair({ x: localX, y: localY, index, price });
    onSyncCrosshairTimeChange?.(candleTimeKey(candles[index]) || null);
  }

  function addHorizontalLevel(event) {
    if (!drawingMode) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const localX = (event.clientX - rect.left) / rect.width * w;
    const localY = (event.clientY - rect.top) / rect.height * h;
    if (localX < left || localX > w - right || localY < top || localY > h - bottom) return;
    const price = Number((max - (localY - top) / (h - top - bottom) * (max - min)).toFixed(2));
    const step = (w - left - right) / candles.length;
    const index = Math.max(0, Math.min(candles.length - 1, Math.round((localX - left - 3) / step)));
    const point = { index, price };
    if (drawingType === 'level') {
      setManualLevels(current => [...current, { id: Date.now(), price }].slice(-30));
      setDrawingMode(false);
      setDrawingStart(null);
      return;
    }
    if (!drawingStart) {
      setDrawingStart(point);
      return;
    }
    setDrawings(current => [...current, { id: Date.now(), type: drawingType, startIndex: drawingStart.index, endIndex: point.index, startPrice: drawingStart.price, endPrice: point.price }].slice(-50));
    setDrawingStart(null);
    setDrawingMode(false);
  }

  const crosshairCandle = crosshair ? candles[crosshair.index] : null;
  const syncedIndex = syncCrosshairTime
    ? candles.findIndex(candle => candleTimeKey(candle) === syncCrosshairTime)
    : -1;
  const visibleCrosshair = crosshair || (syncedIndex >= 0 ? {
    x: x(syncedIndex) + candleW / 2,
    y: y(candles[syncedIndex].close),
    index: syncedIndex,
    price: Number(candles[syncedIndex].close),
    synced: true,
  } : null);
  const visibleCrosshairCandle = visibleCrosshair ? candles[visibleCrosshair.index] : null;


  return <div className="chart-wrap">
    <div className="chart-toolbar">
      <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
      <div className="chart-tools">
        {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => setRange(value)} className={'time-btn ' + (range === value ? 'active' : '')}>{value}</button>)}{indicatorButtons}
        <button className={'icon-tool ' + (showZones ? 'active' : '')} onClick={() => setShowZones(value => !value)} title="Toggle smart money overlays">OB</button>
        <button className={'icon-tool ' + (drawingMode && drawingType === 'level' ? 'active' : '')} onClick={() => { setDrawingType('level'); setDrawingMode(true); setDrawingStart(null); }} title="Click once to add a horizontal price level">+ Level</button>
        <button className={'icon-tool ' + (drawingMode && drawingType === 'trendline' ? 'active' : '')} onClick={() => { setDrawingType('trendline'); setDrawingMode(true); setDrawingStart(null); }} title="Click two points to draw a trendline">Trend</button>
        <button className={'icon-tool ' + (drawingMode && drawingType === 'fibonacci' ? 'active' : '')} onClick={() => { setDrawingType('fibonacci'); setDrawingMode(true); setDrawingStart(null); }} title="Click two points to draw Fibonacci levels">Fib</button>
        <button className={'icon-tool ' + (drawingMode && drawingType === 'rectangle' ? 'active' : '')} onClick={() => { setDrawingType('rectangle'); setDrawingMode(true); setDrawingStart(null); }} title="Click two corners to draw a price/time rectangle">Rect</button>
        <button className="icon-tool" onClick={() => { setManualLevels([]); setDrawings([]); }} disabled={!manualLevels.length && !drawings.length} title="Clear saved chart drawings">Clear</button>
      </div>
    </div>
    <details className="chart-settings"><summary>Indicator parameters</summary><div className="chart-settings-fields">
      <label>Fast EMA<input type="number" min="2" max="200" value={indicatorSettings.emaFast} onChange={event => setIndicatorSettings(current => ({ ...current, emaFast: Math.max(2, Math.min(200, Number(event.target.value) || 2)) }))}/></label>
      <label>Slow EMA<input type="number" min="2" max="300" value={indicatorSettings.emaSlow} onChange={event => setIndicatorSettings(current => ({ ...current, emaSlow: Math.max(2, Math.min(300, Number(event.target.value) || 2)) }))}/></label>
      <label>BB period<input type="number" min="2" max="200" value={indicatorSettings.bollingerPeriod} onChange={event => setIndicatorSettings(current => ({ ...current, bollingerPeriod: Math.max(2, Math.min(200, Number(event.target.value) || 2)) }))}/></label>
      <label>BB deviation<input type="number" min="0.5" max="5" step="0.5" value={indicatorSettings.bollingerDeviation} onChange={event => setIndicatorSettings(current => ({ ...current, bollingerDeviation: Math.max(0.5, Math.min(5, Number(event.target.value) || 0.5)) }))}/></label>
    </div></details>
    <div className="chart-legend"><span><i className="dot green"/> Bullish candle</span><span><i className="dot red"/> Bearish candle</span><span><i className="legend-zone"/> Order block</span><span><i className="legend-fvg"/> FVG</span><span><i className="legend-break"/> BOS / CHoCH</span>{reviewAnnotations.length > 0 && <span>Saved SMC review levels</span>}{indicators.ema20 && <span>EMA 20</span>}{indicators.ema50 && <span>EMA 50</span>}{indicators.vwap && <span>Session VWAP</span>}{indicators.bollinger && <span>BB (20,2)</span>}</div>
    {drawingMode && <div className="chart-foot"><span>DRAWING MODE · {drawingType === 'level' ? 'Click once to add a horizontal level.' : (drawingStart ? 'Click the second point to finish ' + drawingType + '.' : 'Click the first point for ' + drawingType + '.')}</span></div>}
    {visibleCrosshairCandle && <div className="chart-foot"><span>{visibleCrosshairCandle.time || 'Selected candle'} · O {Number(visibleCrosshairCandle.open).toFixed(2)} H {Number(visibleCrosshairCandle.high).toFixed(2)} L {Number(visibleCrosshairCandle.low).toFixed(2)} C {Number(visibleCrosshairCandle.close).toFixed(2)} · Cursor ₹{visibleCrosshair.price.toFixed(2)}{visibleCrosshair.synced ? ' · SYNCED' : ''}</span></div>}
    <svg className="price-svg" viewBox={'0 0 ' + w + ' ' + h} role="img" aria-label={stock.symbol + ' candlestick chart'}
      onMouseMove={updateCrosshair} onMouseLeave={() => setCrosshair(null)} onClick={addHorizontalLevel}>
      {labels.map((value, index) => <g key={index}><line x1={left} x2={w - right + 4} y1={y(value)} y2={y(value)} stroke="#243040" strokeDasharray="3 5"/><text x={w - right + 9} y={y(value) + 4} fill="#718096" fontSize="10" fontFamily="DM Mono">{value.toFixed(2)}</text></g>)}
      {showZones && <>
        <line x1={left} x2={w - right} y1={y(stock.high)} y2={y(stock.high)} stroke="#d8a44e" strokeDasharray="5 4" opacity=".7"/>
        <text x={left + 8} y={y(stock.high) - 5} fill="#d8a44e" fontSize="9">REFERENCE HIGH</text>
        <line x1={left} x2={w - right} y1={y(stock.low)} y2={y(stock.low)} stroke="#6e9cff" strokeDasharray="5 4" opacity=".7"/>
        <text x={left + 8} y={y(stock.low) + 13} fill="#83a7ff" fontSize="9">REFERENCE LOW</text>
        {orderBlocks.slice(0, 2).map((zone, index) => {
          const bullish = zone.side === 'bullish';
          const color = bullish ? '#24bf8b' : '#f16d79';
          const topY = y(Math.max(zone.high, zone.low));
          const bottomY = y(Math.min(zone.high, zone.low));
          return <g key={zone.side + '-' + zone.index + '-' + index}>
            <rect x={left} y={topY} width={w - left - right} height={Math.max(5, bottomY - topY)} fill={color} opacity=".13"/>
            <line x1={left} x2={w - right} y1={topY} y2={topY} stroke={color} strokeDasharray="4 4"/>
            <text x={left + 8} y={topY - 4} fill={color} fontSize="9">{bullish ? 'DEMAND' : 'SUPPLY'} CANDIDATE</text>
          </g>;
        })}
      </>}
      {showZones && (structure?.fair_value_gaps || []).slice(-6).map((gap, index) => {
        const color = gap.side === 'bullish' ? '#d9b65d' : '#c18ae8';
        const topY = y(Math.max(gap.high, gap.low));
        const bottomY = y(Math.min(gap.high, gap.low));
        return <g key={'fvg-' + gap.index + '-' + index}>
          <rect x={left} y={topY} width={w - left - right} height={Math.max(4, bottomY - topY)} fill={color} opacity=".10"/>
          <text x={left + 8} y={topY + 10} fill={color} fontSize="9">{gap.side.toUpperCase()} FVG</text>
        </g>;
      })}
      {indicators.bollinger && <>
        <polyline points={bollinger.map((item, index) => item ? x(index) + ',' + y(item.upper) : null).filter(Boolean).join(' ')} fill="none" stroke="#b79bda" strokeWidth="1.2" strokeDasharray="3 3"/>
        <polyline points={bollinger.map((item, index) => item ? x(index) + ',' + y(item.lower) : null).filter(Boolean).join(' ')} fill="none" stroke="#b79bda" strokeWidth="1.2" strokeDasharray="3 3"/>
        <polyline points={bollinger.map((item, index) => item ? x(index) + ',' + y(item.middle) : null).filter(Boolean).join(' ')} fill="none" stroke="#b79bda" strokeWidth="1" opacity=".6"/>
      </>}
      {indicators.ema20 && <polyline points={ema20.map((value, index) => value == null ? null : x(index) + ',' + y(value)).filter(Boolean).join(' ')} fill="none" stroke="#f0c36d" strokeWidth="1.6"/>}
      {indicators.ema50 && <polyline points={ema50.map((value, index) => value == null ? null : x(index) + ',' + y(value)).filter(Boolean).join(' ')} fill="none" stroke="#76a9fa" strokeWidth="1.6"/>}
      {indicators.vwap && <polyline points={vwap.map((value, index) => value == null ? null : x(index) + ',' + y(value)).filter(Boolean).join(' ')} fill="none" stroke="#d28cf0" strokeWidth="1.6"/>}
      {candles.map((candle, index) => {
        const bullish = candle.close >= candle.open;
        const color = bullish ? '#25c991' : '#f16b75';
        const bodyY = Math.min(y(candle.open), y(candle.close));
        const bodyHeight = Math.max(2, Math.abs(y(candle.open) - y(candle.close)));
        return <g key={index}>
          <line x1={x(index) + candleW / 2} x2={x(index) + candleW / 2} y1={y(candle.high)} y2={y(candle.low)} stroke={color} strokeWidth="1.2"/>
          <rect x={x(index)} y={bodyY} width={candleW} height={bodyHeight} rx="1" fill={color}/>
        </g>;
      })}
      {showZones && (structure?.structure_breaks || []).slice(-5).map((event, index) => {
        const color = event.side === 'bullish' ? '#32c995' : '#f16d79';
        return <g key={'break-' + event.index + '-' + index}>
          <line x1={left + 8} x2={w - right} y1={y(event.level)} y2={y(event.level)} stroke={color} strokeDasharray="6 4" opacity=".8"/>
          <text x={w - right - 5} y={y(event.level) - 5} textAnchor="end" fill={color} fontSize="9">{event.type}</text>
        </g>;
      })}
      {showZones && (structure?.liquidity_sweeps || []).slice(-4).map((event, index) => {
        const color = event.side.startsWith('buy') ? '#e8b45f' : '#72a8ff';
        return <g key={'sweep-' + event.index + '-' + index}>
          <circle cx={Math.min(w - right - 12, x(Math.min(event.index, candles.length - 1)))} cy={y(event.level)} r="4" fill={color}/>
          <text x={Math.min(w - right - 10, x(Math.min(event.index, candles.length - 1)) + 7)} y={y(event.level) - 7} fill={color} fontSize="8">{event.side.includes('buy') ? 'BSL SWEEP' : 'SSL SWEEP'}</text>
        </g>;
      })}
      <line x1={left} x2={w - right} y1={priceLineY} y2={priceLineY} stroke="#6e9cff" strokeDasharray="3 4" opacity=".85"/>
      <rect x={w - right + 4} y={priceLineY - 10} width="53" height="20" rx="4" fill="#537ee7"/>
      <text x={w - right + 30} y={priceLineY + 4} textAnchor="middle" fill="white" fontSize="10" fontFamily="DM Mono">{last.toFixed(2)}</text>
      {['09:15', '10:00', '11:00', '12:00', '13:00', '14:00', '15:30'].map((time, index) => <text key={time} x={left + index * ((w - left - right) / 6)} y={h - 5} fill="#64748b" fontSize="10" fontFamily="DM Mono">{time}</text>)}
      {reviewAnnotations.map(annotation => {
        const color = {
          ENTRY: '#61d6a5',
          INVALIDATION: '#ed7381',
          SUPPORT: '#7caeff',
          RESISTANCE: '#e4b35f',
          TARGET: '#b497e6',
          NOTE: '#9aa9bb',
        }[annotation.kind] || '#9aa9bb';
        return <g key={annotation.key}>
          <line x1={left} x2={w - right} y1={y(Number(annotation.price))} y2={y(Number(annotation.price))} stroke={color} strokeWidth="1.4" strokeDasharray="7 4" opacity=".95"/>
          <text x={left + 8} y={y(Number(annotation.price)) - 6} fill={color} fontSize="9">{'REVIEW ' + annotation.kind + ' · ' + Number(annotation.price).toFixed(2) + (annotation.label ? ' · ' + annotation.label : '')}</text>
        </g>;
      })}
      {drawings.map(item => {
        const x1 = x(Math.min(item.startIndex, candles.length - 1));
        const x2 = x(Math.min(item.endIndex, candles.length - 1));
        const y1 = y(item.startPrice);
        const y2 = y(item.endPrice);
        if (item.type === 'trendline') return <g key={item.id}><line x1={x1} y1={y1} x2={x2} y2={y2} stroke="#e7c36b" strokeWidth="1.8"/><circle cx={x1} cy={y1} r="3" fill="#e7c36b"/><circle cx={x2} cy={y2} r="3" fill="#e7c36b"/></g>;
        if (item.type === 'rectangle') return <rect key={item.id} x={Math.min(x1, x2)} y={Math.min(y1, y2)} width={Math.max(2, Math.abs(x2 - x1))} height={Math.max(2, Math.abs(y2 - y1))} fill="#77a7ff" fillOpacity=".10" stroke="#77a7ff" strokeDasharray="4 3"/>;
        if (item.type === 'fibonacci') {
          const levels = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
          return <g key={item.id}>{levels.map(level => {
            const yy = y(item.startPrice + (item.endPrice - item.startPrice) * level);
            return <g key={level}><line x1={Math.min(x1, x2)} x2={Math.max(x1, x2)} y1={yy} y2={yy} stroke="#bd91e8" strokeWidth="1" strokeDasharray="3 3"/><text x={Math.max(x1, x2) + 4} y={yy - 3} fill="#bd91e8" fontSize="8">{(level * 100).toFixed(1)}%</text></g>;
          })}</g>;
        }
        return null;
      })}
      {manualLevels.map(level => <g key={level.id}>
        <line x1={left} x2={w - right} y1={y(level.price)} y2={y(level.price)} stroke="#e5a85f" strokeWidth="1.2" strokeDasharray="5 4"/>
        <text x={left + 8} y={y(level.price) - 5} fill="#e5a85f" fontSize="9">USER LEVEL {Number(level.price).toFixed(2)}</text>
      </g>)}
      {visibleCrosshair && <>
        <line x1={visibleCrosshair.x} x2={visibleCrosshair.x} y1={top} y2={h - bottom} stroke="#d5deeb" strokeDasharray="3 4" opacity=".65"/>
        <line x1={left} x2={w - right} y1={visibleCrosshair.y} y2={visibleCrosshair.y} stroke="#d5deeb" strokeDasharray="3 4" opacity=".65"/>
        <circle cx={x(visibleCrosshair.index) + candleW / 2} cy={y(visibleCrosshairCandle.close)} r="3" fill="#d5deeb" stroke="#172033" strokeWidth="1"/>
      </>}
    </svg>
    <div className="chart-foot"><span>{chartSource.toUpperCase()} OHLC DATA · {range} view · {structure?.summary?.trend || 'structure pending'}</span><span>{liveTickPrice != null ? 'UPSTOX V3 LIVE TICK' : stock.price_source === 'UPSTOX_V3_LIVE' ? 'Live LTP snapshot' : 'Last close'} <b>₹{Number(last).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</b>{liveTickFresh && liveTick?.exchange_timestamp ? ' · ' + new Date(liveTick.exchange_timestamp).toLocaleTimeString('en-IN') : ''}</span></div>
    {(hasMoreCandles || isLoadingOlder) && <div className="chart-pagination"><button onClick={loadOlderCandles} disabled={isLoadingOlder || !hasMoreCandles}>{isLoadingOlder ? 'Loading older candles…' : 'Load older candles'}</button><span>{candles.length.toLocaleString('en-IN')} candles loaded</span></div>}
    {olderCandlesError && <p className="chart-pagination-error">{olderCandlesError}</p>}
  </div>;
}