import React, { useEffect, useRef, useState } from 'react';

function candleTimeKey(candle) {
  return String(candle?.time ?? candle?.timestamp ?? candle?.ts ?? '');
}

function mergeCandles(current, incoming) {
  const byTime = new Map(current.map(item => [candleTimeKey(item), item]));
  incoming.forEach(item => byTime.set(candleTimeKey(item), item));
  return [...byTime.values()].filter(item => candleTimeKey(item)).sort((a, b) => Date.parse(candleTimeKey(a)) - Date.parse(candleTimeKey(b)));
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

function readChartTemplates(symbol) {
  try {
    const saved = JSON.parse(localStorage.getItem('tradex_chart_templates_' + symbol) || '[]');
    return Array.isArray(saved) ? saved.filter(item => item && typeof item.id === 'string' && typeof item.name === 'string').slice(0, 20) : [];
  } catch { return []; }
}

export default function PriceChart({ stock, provider, sharedCrosshairTime = null, onCrosshairTimeChange, lightweight = false, rangeOverride = null, onRangeChange }) {
  const [range, setRange] = useState('15m');
  const chartRange = rangeOverride || range;
  function changeRange(nextRange) {
    setRange(nextRange);
    onRangeChange?.(nextRange);
  }
  const [savedChartTemplates, setSavedChartTemplates] = useState(() => readChartTemplates(stock.symbol));
  const [templateName, setTemplateName] = useState('');
  const [selectedTemplate, setSelectedTemplate] = useState('');
  const [adjustmentMode, setAdjustmentMode] = useState('raw');
  const [adjustmentPolicy, setAdjustmentPolicy] = useState(null);
  const [showZones, setShowZones] = useState(true);
  const [candles, setCandles] = useState([]);
  const [nextBefore, setNextBefore] = useState(null);
  const [hasMoreCandles, setHasMoreCandles] = useState(false);
  const [isLoadingOlder, setIsLoadingOlder] = useState(false);
  const [olderCandlesError, setOlderCandlesError] = useState('');
  const historyExpandedRef = useRef(false);
  const paginationGenerationRef = useRef(0);
  const [chartSource, setChartSource] = useState('loading');
  const [orderBlocks, setOrderBlocks] = useState([]);
  const [structure, setStructure] = useState(null);
  const [indicators, setIndicators] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_chart_indicators') || '{}');
      return { ema20: false, ema50: false, vwap: false, bollinger: false, ...saved };
    } catch {
      return { ema20: false, ema50: false, vwap: false, bollinger: false };
    }
  });
  const [indicatorSettings, setIndicatorSettings] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_chart_indicator_settings') || '{}');
      return {
        emaFastPeriod: 20,
        emaSlowPeriod: 50,
        bollingerPeriod: 20,
        bollingerDeviations: 2,
        ...saved,
      };
    } catch {
      return { emaFastPeriod: 20, emaSlowPeriod: 50, bollingerPeriod: 20, bollingerDeviations: 2 };
    }
  });
  const [manualLevels, setManualLevels] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_chart_levels_' + stock.symbol) || '[]');
      return Array.isArray(saved) ? saved : [];
    } catch { return []; }
  });
  const [levelsSymbol, setLevelsSymbol] = useState(stock.symbol);
  const [drawingTool, setDrawingTool] = useState('none');
  const [drawingAnchor, setDrawingAnchor] = useState(null);
  const [manualDrawings, setManualDrawings] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem('tradex_chart_drawings_' + stock.symbol) || '[]');
      return Array.isArray(saved) ? saved : [];
    } catch { return []; }
  });
  const [drawingsSymbol, setDrawingsSymbol] = useState(stock.symbol);
  const [reviewAnnotations, setReviewAnnotations] = useState([]);
  const [crosshair, setCrosshair] = useState(null);
  const API = import.meta.env.VITE_API_BASE || '';

  useEffect(() => {
    let alive = true;
    const interval = ({ '5m': '5min', '15m': '15min', '1H': '1h', '4H': '4h', '1D': '1day' })[chartRange] || '15min';
    paginationGenerationRef.current += 1;
    historyExpandedRef.current = false;
    setCandles([]);
    setNextBefore(null);
    setHasMoreCandles(false);
    setIsLoadingOlder(false);
    setOlderCandlesError('');
    setChartSource('loading');
    setAdjustmentPolicy(null);
    if (adjustmentMode === 'adjusted') { setDrawingTool('none'); setDrawingAnchor(null); }
    setCrosshair(null);
    setStructure(null);
    setOrderBlocks([]);

    setReviewAnnotations([]);
    const refresh = () => {
      if (lightweight) {
        return fetch(API + '/api/market/candles/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&outputsize=180&provider=' + encodeURIComponent(provider) + '&adjustment=' + adjustmentMode)
          .then(response => {
            if (!response.ok) throw new Error('No candle feed');
            return response.json();
          })
          .then(payload => {
            if (!alive) return;
            if (payload.candles?.length > 5) {
              setCandles(current => mergeCandles(current, payload.candles));
              setAdjustmentPolicy(payload.adjustment_policy || null);
              if (!historyExpandedRef.current) {
                setNextBefore(current => current || payload.next_before || null);
                setHasMoreCandles(current => current || Boolean(payload.has_more));
              }
              setChartSource(payload.source || provider);
            } else if (!historyExpandedRef.current) {
              setCandles([]);
              setNextBefore(null);
              setHasMoreCandles(false);
              setChartSource('unavailable');
            }
          })
          .catch(() => {
            if (alive && !historyExpandedRef.current) {
              setCandles([]);
              setNextBefore(null);
              setHasMoreCandles(false);
              setChartSource('unavailable');
            }
          });
      }
      const token = localStorage.getItem('tradex_token');
      const reviewRequest = token && adjustmentMode === 'raw'
        ? fetch(API + '/api/smc/review-journal/?symbol=' + encodeURIComponent(stock.symbol) + '&limit=100', {
            headers: { Authorization: 'Token ' + token },
          }).then(response => {
            if (!response.ok) throw new Error('Saved review annotations unavailable.');
            return response.json();
          })
        : Promise.resolve({ results: [] });
      return Promise.allSettled([
      fetch(API + '/api/market/candles/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&outputsize=180&provider=' + encodeURIComponent(provider) + '&adjustment=' + adjustmentMode).then(response => {
        if (!response.ok) throw new Error('No candle feed');
        return response.json();
      }),
      adjustmentMode === 'raw' ? fetch(API + '/api/market/order-blocks/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&provider=' + encodeURIComponent(provider)).then(response => {
        if (!response.ok) throw new Error('No order-block feed');
        return response.json();
      }) : Promise.resolve(null),
      adjustmentMode === 'raw' ? fetch(API + '/api/smc/analyze/' + encodeURIComponent(stock.symbol) + '/?interval=' + interval + '&provider=' + encodeURIComponent(provider) + '&outputsize=180').then(response => {
        if (!response.ok) throw new Error('No structure feed');
        return response.json();
      }) : Promise.resolve(null),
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

      if (adjustmentMode === 'raw' && structureResult.status === 'fulfilled' && structureResult.value) {
        setStructure(structureResult.value);
        setOrderBlocks(structureResult.value.order_blocks || []);
      } else if (adjustmentMode === 'raw') {
        setStructure(null);
        setOrderBlocks(zoneResult.status === 'fulfilled' ? (zoneResult.value?.zones || []) : []);
      } else {
        setStructure(null);
        setOrderBlocks([]);
      }

      if (candleResult.status === 'fulfilled' && candleResult.value.candles?.length > 5) {
        setCandles(current => mergeCandles(current, candleResult.value.candles));
        setAdjustmentPolicy(candleResult.value.adjustment_policy || null);
        if (!historyExpandedRef.current) {
          setNextBefore(current => current || candleResult.value.next_before || null);
          setHasMoreCandles(current => current || Boolean(candleResult.value.has_more));
        }
        setChartSource(candleResult.value.source || provider);
      } else if (!historyExpandedRef.current) {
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
      paginationGenerationRef.current += 1;
      clearInterval(timer);
    };
  }, [stock.symbol, chartRange, provider, API, lightweight, adjustmentMode]);

  async function loadOlderCandles() {
    if (!nextBefore || !hasMoreCandles || isLoadingOlder) return;
    const generation = paginationGenerationRef.current;
    const interval = ({ '5m': '5min', '15m': '15min', '1H': '1h', '4H': '4h', '1D': '1day' })[chartRange] || '15min';
    setIsLoadingOlder(true);
    setOlderCandlesError('');
    try {
      const url = API + '/api/market/candles/' + encodeURIComponent(stock.symbol)
        + '/?interval=' + interval + '&outputsize=180&provider=' + encodeURIComponent(provider)
        + '&adjustment=' + adjustmentMode + '&before=' + encodeURIComponent(nextBefore);
      const response = await fetch(url);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load older candles.');
      if (generation !== paginationGenerationRef.current) return;
      const older = Array.isArray(data.candles) ? data.candles : [];
      historyExpandedRef.current = true;
      if (!older.length || !data.next_before || data.next_before === nextBefore) {
        setHasMoreCandles(false);
        setNextBefore(null);
        return;
      }
      setCandles(current => mergeCandles(current, older));
      setAdjustmentPolicy(data.adjustment_policy || adjustmentPolicy);
      setCrosshair(null);
      onCrosshairTimeChange?.(null);
      setNextBefore(data.next_before);
      setHasMoreCandles(Boolean(data.has_more));
    } catch (error) {
      if (generation === paginationGenerationRef.current) {
        setOlderCandlesError(error.message || 'Unable to load older candles.');
      }
    } finally {
      if (generation === paginationGenerationRef.current) setIsLoadingOlder(false);
    }
  }
  
  useEffect(() => {
    try { localStorage.setItem('tradex_chart_indicators', JSON.stringify(indicators)); } catch { /* Browser storage may be disabled. */ }
  }, [indicators]);
  useEffect(() => {
    try { localStorage.setItem('tradex_chart_indicator_settings', JSON.stringify(indicatorSettings)); }
    catch { /* Browser storage may be disabled. */ }
  }, [indicatorSettings]);
  
  useEffect(() => {
    try {
      const savedLevels = JSON.parse(localStorage.getItem('tradex_chart_levels_' + stock.symbol) || '[]');
      setManualLevels(Array.isArray(savedLevels) ? savedLevels : []);
    } catch {
      setManualLevels([]);
    }
    setLevelsSymbol(stock.symbol);
    try {
      const savedDrawings = JSON.parse(localStorage.getItem('tradex_chart_drawings_' + stock.symbol) || '[]');
      setManualDrawings(Array.isArray(savedDrawings) ? savedDrawings : []);
    } catch { setManualDrawings([]); }
    setDrawingsSymbol(stock.symbol);
    setCrosshair(null);
    setDrawingTool('none');
    setDrawingAnchor(null);
  }, [stock.symbol]);

  useEffect(() => {
    if (levelsSymbol !== stock.symbol) return;
    try { localStorage.setItem('tradex_chart_levels_' + stock.symbol, JSON.stringify(manualLevels)); }
    catch { /* Browser storage may be disabled. */ }
  }, [manualLevels, stock.symbol, levelsSymbol]);

  useEffect(() => {
    if (drawingsSymbol !== stock.symbol) return;
    try { localStorage.setItem('tradex_chart_drawings_' + stock.symbol, JSON.stringify(manualDrawings)); }
    catch { /* Browser storage may be disabled. */ }
  }, [manualDrawings, stock.symbol, drawingsSymbol]);

  function updateIndicatorSetting(key, rawValue, minimum, maximum, integer = true) {
    const parsed = Number(rawValue);
    if (!Number.isFinite(parsed) || parsed < minimum || parsed > maximum) return;
    setIndicatorSettings(current => ({
      ...current,
      [key]: integer ? Math.round(parsed) : Math.round(parsed * 10) / 10,
    }));
  }

  const indicatorButtons = [
    ['ema20', `EMA ${indicatorSettings.emaFastPeriod}`],
    ['ema50', `EMA ${indicatorSettings.emaSlowPeriod}`],
    ['vwap', 'VWAP'],
    ['bollinger', `BB ${indicatorSettings.bollingerPeriod},${indicatorSettings.bollingerDeviations}`],
  ].map(([key, label]) => (
    <button key={key} className={'icon-tool ' + (indicators[key] ? 'active' : '')}
      onClick={() => setIndicators(current => ({ ...current, [key]: !current[key] }))}
      title={'Toggle ' + label}>{label}</button>
  ));

  useEffect(() => {
    setSavedChartTemplates(readChartTemplates(stock.symbol));
    setSelectedTemplate('');
    setTemplateName('');
  }, [stock.symbol]);

  function saveChartTemplate() {
    const name = templateName.trim();
    if (!name) return;
    const id = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    if (!id) return;
    const template = {
      id,
      name,
      range: chartRange,
      adjustmentMode,
      indicators: { ...indicators },
      indicatorSettings: { ...indicatorSettings },
      showZones,
    };
    const next = [...savedChartTemplates.filter(item => item.id !== id), template].slice(-20);
    setSavedChartTemplates(next);
    setSelectedTemplate(id);
    try { localStorage.setItem('tradex_chart_templates_' + stock.symbol, JSON.stringify(next)); }
    catch { /* Browser storage may be disabled. */ }
  }

  function applyChartTemplate() {
    const template = savedChartTemplates.find(item => item.id === selectedTemplate);
    if (!template) return;
    const allowedRanges = ['5m', '15m', '1H', '4H', '1D'];
    changeRange(allowedRanges.includes(template.range) ? template.range : '15m');
    setAdjustmentMode(template.adjustmentMode === 'adjusted' ? 'adjusted' : 'raw');
    setIndicators({
      ema20: Boolean(template.indicators?.ema20),
      ema50: Boolean(template.indicators?.ema50),
      vwap: Boolean(template.indicators?.vwap),
      bollinger: Boolean(template.indicators?.bollinger),
    });
    const settings = template.indicatorSettings || {};
    setIndicatorSettings({
      emaFastPeriod: Math.min(200, Math.max(2, Number(settings.emaFastPeriod) || 20)),
      emaSlowPeriod: Math.min(200, Math.max(2, Number(settings.emaSlowPeriod) || 50)),
      bollingerPeriod: Math.min(100, Math.max(5, Number(settings.bollingerPeriod) || 20)),
      bollingerDeviations: Math.min(4, Math.max(0.5, Number(settings.bollingerDeviations) || 2)),
    });
    setShowZones(template.showZones !== false);
    setDrawingTool('none');
    setDrawingAnchor(null);
  }

  function deleteChartTemplate() {
    if (!selectedTemplate) return;
    const next = savedChartTemplates.filter(item => item.id !== selectedTemplate);
    setSavedChartTemplates(next);
    setSelectedTemplate('');
    try { localStorage.setItem('tradex_chart_templates_' + stock.symbol, JSON.stringify(next)); }
    catch { /* Browser storage may be disabled. */ }
  }

  const chartTemplatePanel = <details className="chart-template-settings">
    <summary>Templates</summary>
    <div className="chart-template-menu">
      <label>Saved for {stock.symbol}
        <select aria-label="Saved chart templates" value={selectedTemplate} onChange={event => setSelectedTemplate(event.target.value)}>
          <option value="">Choose template</option>
          {savedChartTemplates.map(template => <option value={template.id} key={template.id}>{template.name}</option>)}
        </select>
      </label>
      <div className="chart-template-actions">
        <input aria-label="Chart template name" maxLength={40} placeholder="New template name" value={templateName} onChange={event => setTemplateName(event.target.value)}/>
        <button className="icon-tool" onClick={saveChartTemplate} disabled={!templateName.trim()}>Save</button>
      </div>
      <div className="chart-template-actions">
        <button className="icon-tool" onClick={applyChartTemplate} disabled={!selectedTemplate}>Apply</button>
        <button className="icon-tool" onClick={deleteChartTemplate} disabled={!selectedTemplate}>Delete</button>
      </div>
      <small>Stores timeframe, raw/adjusted mode, indicator visibility and EMA/Bollinger parameters on this device.</small>
    </div>
  </details>;

  const indicatorSettingsPanel = <details className="chart-indicator-settings">
    <summary>Params</summary>
    <div className="chart-indicator-settings-menu">
      <label>EMA fast<input aria-label="EMA fast period" type="number" min="2" max="200" step="1" value={indicatorSettings.emaFastPeriod}
        onChange={event => updateIndicatorSetting('emaFastPeriod', event.target.value, 2, 200)}/></label>
      <label>EMA slow<input aria-label="EMA slow period" type="number" min="2" max="200" step="1" value={indicatorSettings.emaSlowPeriod}
        onChange={event => updateIndicatorSetting('emaSlowPeriod', event.target.value, 2, 200)}/></label>
      <label>BB period<input aria-label="Bollinger period" type="number" min="5" max="100" step="1" value={indicatorSettings.bollingerPeriod}
        onChange={event => updateIndicatorSetting('bollingerPeriod', event.target.value, 5, 100)}/></label>
      <label>BB deviations<input aria-label="Bollinger deviations" type="number" min="0.5" max="4" step="0.1" value={indicatorSettings.bollingerDeviations}
        onChange={event => updateIndicatorSetting('bollingerDeviations', event.target.value, 0.5, 4, false)}/></label>
    </div>
  </details>;

  if (!candles.length) {
    return <div className="chart-wrap">
      <div className="chart-toolbar">
        <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
        <div className="chart-tools">
          {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => changeRange(value)} className={'time-btn ' + (chartRange === value ? 'active' : '')}>{value}</button>)}
          <label className="chart-adjustment-control"><span>Prices</span><select value={adjustmentMode} onChange={event => setAdjustmentMode(event.target.value)} aria-label="Historical price adjustment"><option value="raw">Raw</option><option value="adjusted">Adjusted</option></select></label>
          {indicatorButtons}{indicatorSettingsPanel}{chartTemplatePanel}
        </div>
      </div>
      <div className="empty-state">{chartSource === 'loading' ? 'Loading ' + (provider === 'yahoo' ? 'Yahoo Finance' : 'Upstox') + ' candles…' : 'No candle data returned by ' + (provider === 'yahoo' ? 'Yahoo Finance' : 'Upstox') + '. Switch providers or choose another interval. No sample candles are displayed.'}</div>
    </div>;
  }

  const w = 760, h = 280, left = 12, right = 58, top = 14, bottom = 25;
  const overlaysEnabled = adjustmentMode === 'raw';
  const levelValues = overlaysEnabled ? [
    ...orderBlocks.flatMap(zone => [Number(zone.low), Number(zone.high)]),
    ...(structure?.fair_value_gaps || []).flatMap(zone => [Number(zone.low), Number(zone.high)]),
    ...(structure?.structure_breaks || []).map(event => Number(event.level)),
    ...(structure?.liquidity_sweeps || []).map(event => Number(event.level)),
    ...manualLevels.map(level => Number(level.price)),
    ...manualDrawings.flatMap(drawing => [Number(drawing.p1), Number(drawing.p2)]),
    ...reviewAnnotations.map(annotation => Number(annotation.price)),
  ].filter(Number.isFinite) : [];
  const ema20 = emaSeries(candles, indicatorSettings.emaFastPeriod);
  const ema50 = emaSeries(candles, indicatorSettings.emaSlowPeriod);
  const vwap = chartRange === '1D' ? candles.map(() => null) : sessionVwapSeries(candles);
  const bollinger = bollingerSeries(candles, indicatorSettings.bollingerPeriod, indicatorSettings.bollingerDeviations);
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
  const last = candles[candles.length - 1].close;
  const priceLineY = y(last);
  const labels = Array.from({ length: 5 }, (_, index) => max - (max - min) * index / 4);

  function updateCrosshair(event) {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const localX = (event.clientX - rect.left) / rect.width * w;
    const localY = (event.clientY - rect.top) / rect.height * h;
    if (localX < left || localX > w - right || localY < top || localY > h - bottom) {
      setCrosshair(null);
      onCrosshairTimeChange?.(null);
      return;
    }
    const step = (w - left - right) / candles.length;
    const index = Math.max(0, Math.min(candles.length - 1, Math.round((localX - left - 3) / step)));
    const price = max - (localY - top) / (h - top - bottom) * (max - min);
    setCrosshair({ x: localX, y: localY, index, price });
    onCrosshairTimeChange?.(candles[index]?.time ?? null);
  }

  function handleChartClick(event) {
    if (!overlaysEnabled || drawingTool === 'none') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const localX = (event.clientX - rect.left) / rect.width * w;
    const localY = (event.clientY - rect.top) / rect.height * h;
    if (localX < left || localX > w - right || localY < top || localY > h - bottom) return;
    const price = max - (localY - top) / (h - top - bottom) * (max - min);
    const step = (w - left - right) / candles.length;
    const index = Math.max(0, Math.min(candles.length - 1, Math.round((localX - left - 3) / step)));

    if (drawingTool === 'horizontal') {
      setManualLevels(current => [...current, { id: Date.now(), price: Number(price.toFixed(2)) }].slice(-30));
      setDrawingTool('none');
      setDrawingAnchor(null);
      return;
    }

    const point = { index, price: Number(price.toFixed(2)) };
    if (!drawingAnchor) {
      setDrawingAnchor(point);
      return;
    }
    setManualDrawings(current => [...current, {
      id: Date.now(),
      type: drawingTool,
      x1: drawingAnchor.index,
      x2: point.index,
      p1: drawingAnchor.price,
      p2: point.price,
    }].slice(-30));
    setDrawingTool('none');
    setDrawingAnchor(null);
  }

  const crosshairCandle = crosshair ? candles[crosshair.index] : null;
  const sharedTimeValue = sharedCrosshairTime == null ? null : (() => {
    const numeric = Number(sharedCrosshairTime);
    if (Number.isFinite(numeric) && String(sharedCrosshairTime).trim() !== '') return numeric < 1e12 ? numeric * 1000 : numeric;
    const parsed = Date.parse(sharedCrosshairTime);
    return Number.isFinite(parsed) ? parsed : null;
  })();
  const sharedCrosshairIndex = sharedTimeValue == null ? -1 : candles.reduce((bestIndex, candle, index) => {
    const raw = candle.time ?? candle.timestamp;
    const numeric = Number(raw);
    const candleTime = Number.isFinite(numeric) && String(raw).trim() !== ''
      ? (numeric < 1e12 ? numeric * 1000 : numeric)
      : Date.parse(raw);
    if (!Number.isFinite(candleTime)) return bestIndex;
    if (bestIndex < 0) return index;
    const bestRaw = candles[bestIndex].time ?? candles[bestIndex].timestamp;
    const bestNumeric = Number(bestRaw);
    const bestTime = Number.isFinite(bestNumeric) && String(bestRaw).trim() !== ''
      ? (bestNumeric < 1e12 ? bestNumeric * 1000 : bestNumeric)
      : Date.parse(bestRaw);
    return Math.abs(candleTime - sharedTimeValue) < Math.abs(bestTime - sharedTimeValue) ? index : bestIndex;
  }, -1);
  const sharedCrosshairCandle = sharedCrosshairIndex >= 0 ? candles[sharedCrosshairIndex] : null;


  return <div className="chart-wrap">
    <div className="chart-toolbar">
      <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
      <div className="chart-tools">
        {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => changeRange(value)} className={'time-btn ' + (chartRange === value ? 'active' : '')}>{value}</button>)}
        <label className="chart-adjustment-control"><span>Prices</span><select value={adjustmentMode} onChange={event => setAdjustmentMode(event.target.value)} aria-label="Historical price adjustment"><option value="raw">Raw</option><option value="adjusted">Adjusted</option></select></label>
        {indicatorButtons}{indicatorSettingsPanel}{chartTemplatePanel}
        {overlaysEnabled && <button className={'icon-tool ' + (showZones ? 'active' : '')} onClick={() => setShowZones(value => !value)} title="Toggle smart money overlays">OB</button>}
        {overlaysEnabled && [
          ['horizontal', 'Level'],
          ['trendline', 'Trendline'],
          ['fibonacci', 'Fib'],
          ['rectangle', 'Rectangle'],
        ].map(([tool, label]) => <button key={tool} className={'icon-tool ' + (drawingTool === tool ? 'active' : '')}
          onClick={() => { setDrawingTool(current => current === tool ? 'none' : tool); setDrawingAnchor(null); }}
          title={tool === 'horizontal' ? 'Click once to add a horizontal price level' : 'Click two chart points to draw ' + label}>{label}</button>)}
        {overlaysEnabled && <button className="icon-tool" onClick={() => { setManualLevels([]); setManualDrawings([]); setDrawingAnchor(null); setDrawingTool('none'); }}
          disabled={!manualLevels.length && !manualDrawings.length} title="Clear saved drawings and horizontal levels">Clear</button>}
      </div>
    </div>
    <div className="chart-legend"><span><i className="dot green"/> Bullish candle</span><span><i className="dot red"/> Bearish candle</span>{overlaysEnabled && <><span><i className="legend-zone"/> Order block</span><span><i className="legend-fvg"/> FVG</span><span><i className="legend-break"/> BOS / CHoCH</span>{reviewAnnotations.length > 0 && <span>Saved SMC review levels</span>}</>}{indicators.ema20 && <span>EMA {indicatorSettings.emaFastPeriod}</span>}{indicators.ema50 && <span>EMA {indicatorSettings.emaSlowPeriod}</span>}{indicators.vwap && <span>Session VWAP</span>}{indicators.bollinger && <span>BB ({indicatorSettings.bollingerPeriod},{indicatorSettings.bollingerDeviations})</span>}</div>
    {drawingTool !== 'none' && <div className="chart-foot"><span>{drawingAnchor ? 'SECOND POINT · Click another candle/price point to finish the ' + drawingTool + '.' : drawingTool === 'horizontal' ? 'LEVEL TOOL · Click once inside the price area.' : drawingTool.toUpperCase() + ' TOOL · Click two points inside the price area.'}</span></div>}
    {crosshairCandle && <div className="chart-foot"><span>{crosshairCandle.time || 'Selected candle'} · O {Number(crosshairCandle.open).toFixed(2)} H {Number(crosshairCandle.high).toFixed(2)} L {Number(crosshairCandle.low).toFixed(2)} C {Number(crosshairCandle.close).toFixed(2)} · Cursor ₹{crosshair.price.toFixed(2)}</span></div>}
    {!crosshair && sharedCrosshairCandle && <div className="chart-foot"><span>SYNC · {sharedCrosshairCandle.time || 'Nearest candle'} · O {Number(sharedCrosshairCandle.open).toFixed(2)} H {Number(sharedCrosshairCandle.high).toFixed(2)} L {Number(sharedCrosshairCandle.low).toFixed(2)} C {Number(sharedCrosshairCandle.close).toFixed(2)}</span></div>}
    <svg className="price-svg" viewBox={'0 0 ' + w + ' ' + h} role="img" aria-label={stock.symbol + ' candlestick chart'}
      onMouseMove={updateCrosshair} onMouseLeave={() => { setCrosshair(null); onCrosshairTimeChange?.(null); }} onClick={handleChartClick}>
      {labels.map((value, index) => <g key={index}><line x1={left} x2={w - right + 4} y1={y(value)} y2={y(value)} stroke="#243040" strokeDasharray="3 5"/><text x={w - right + 9} y={y(value) + 4} fill="#718096" fontSize="10" fontFamily="DM Mono">{value.toFixed(2)}</text></g>)}
      {overlaysEnabled && showZones && <>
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
      {overlaysEnabled && showZones && (structure?.fair_value_gaps || []).slice(-6).map((gap, index) => {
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
      {overlaysEnabled && reviewAnnotations.map(annotation => {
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
      {overlaysEnabled && manualDrawings.map(drawing => {
        const x1 = x(drawing.x1);
        const x2 = x(drawing.x2);
        const y1 = y(Number(drawing.p1));
        const y2 = y(Number(drawing.p2));
        if (drawing.type === 'trendline') {
          return <g key={drawing.id}>
            <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="#79b8ff" strokeWidth="2"/>
            <circle cx={x1} cy={y1} r="3" fill="#79b8ff"/><circle cx={x2} cy={y2} r="3" fill="#79b8ff"/>
          </g>;
        }
        if (drawing.type === 'rectangle') {
          return <rect key={drawing.id} x={Math.min(x1, x2)} y={Math.min(y1, y2)}
            width={Math.max(1, Math.abs(x2 - x1))} height={Math.max(1, Math.abs(y2 - y1))}
            fill="#79b8ff" fillOpacity=".10" stroke="#79b8ff" strokeWidth="1.2" strokeDasharray="4 3"/>;
        }
        if (drawing.type === 'fibonacci') {
          const ratios = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
          return <g key={drawing.id}>
            {ratios.map(ratio => {
              const price = Number(drawing.p1) + (Number(drawing.p2) - Number(drawing.p1)) * ratio;
              return <g key={ratio}>
                <line x1={Math.min(x1, x2)} x2={Math.max(x1, x2)} y1={y(price)} y2={y(price)}
                  stroke="#c3a4ff" strokeWidth="1" strokeDasharray="4 3" opacity=".9"/>
                <text x={Math.max(x1, x2) + 4} y={y(price) + 3} fill="#c3a4ff" fontSize="8">{(ratio * 100).toFixed(1)}%</text>
              </g>;
            })}
          </g>;
        }
        return null;
      })}
      {overlaysEnabled && manualLevels.map(level => <g key={level.id}>
        <line x1={left} x2={w - right} y1={y(level.price)} y2={y(level.price)} stroke="#e5a85f" strokeWidth="1.2" strokeDasharray="5 4"/>
        <text x={left + 8} y={y(level.price) - 5} fill="#e5a85f" fontSize="9">USER LEVEL {Number(level.price).toFixed(2)}</text>
      </g>)}
      {!crosshair && sharedCrosshairIndex >= 0 && <line x1={x(sharedCrosshairIndex)} x2={x(sharedCrosshairIndex)} y1={top} y2={h - bottom} stroke="#d5deeb" strokeDasharray="3 4" opacity=".55"/>}
      {crosshair && <>
        <line x1={crosshair.x} x2={crosshair.x} y1={top} y2={h - bottom} stroke="#d5deeb" strokeDasharray="3 4" opacity=".65"/>
        <line x1={left} x2={w - right} y1={crosshair.y} y2={crosshair.y} stroke="#d5deeb" strokeDasharray="3 4" opacity=".65"/>
        <circle cx={x(crosshair.index) + candleW / 2} cy={y(crosshairCandle.close)} r="3" fill="#d5deeb" stroke="#172033" strokeWidth="1"/>
      </>}
    </svg>
    {adjustmentMode === 'adjusted' && <div className="chart-adjustment-notice">Adjusted OHLC is active. Smart Money zones and saved drawings are hidden because they remain in raw-price coordinates.</div>}
    <div className="chart-foot"><span>{chartSource.toUpperCase()} OHLC DATA · {chartRange} view · {adjustmentPolicy?.mode || 'RAW_PROVIDER_OHLC'} · {structure?.summary?.trend || (overlaysEnabled ? 'structure pending' : 'price overlays hidden')}</span><span>Last close <b>₹{Number(last).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</b></span></div>
    {adjustmentPolicy?.skipped_events?.length > 0 && <p className="chart-pagination-error">{adjustmentPolicy.skipped_events.length} corporate-action event(s) were not adjusted. See the Corporate Actions workspace and adjustment details.</p>}
    {(hasMoreCandles || isLoadingOlder) && <div className="chart-pagination"><button onClick={loadOlderCandles} disabled={isLoadingOlder || !hasMoreCandles}>{isLoadingOlder ? 'Loading older candles…' : 'Load older candles'}</button><span>{candles.length.toLocaleString('en-IN')} candles loaded</span></div>}
    {olderCandlesError && <p className="chart-pagination-error">{olderCandlesError}</p>}
  </div>;
}
