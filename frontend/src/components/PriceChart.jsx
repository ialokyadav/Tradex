import React, { useEffect, useState } from 'react';

export default function PriceChart({ stock, provider }) {
  const [range, setRange] = useState('15m');
  const [showZones, setShowZones] = useState(true);
  const [candles, setCandles] = useState([]);
  const [chartSource, setChartSource] = useState('loading');
  const [orderBlocks, setOrderBlocks] = useState([]);
  const [structure, setStructure] = useState(null);
  const API = import.meta.env.VITE_API_BASE || '';

  useEffect(() => {
    let alive = true;
    const interval = ({ '5m': '5min', '15m': '15min', '1H': '1h', '4H': '4h', '1D': '1day' })[range] || '15min';
    setCandles([]);
    setChartSource('loading');
    setStructure(null);
    setOrderBlocks([]);

    const refresh = () => Promise.allSettled([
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
    ]).then(results => {
      if (!alive) return;
      const candleResult = results[0];
      const zoneResult = results[1];
      const structureResult = results[2];

      if (structureResult.status === 'fulfilled') {
        setStructure(structureResult.value);
        setOrderBlocks(structureResult.value.order_blocks || []);
      } else {
        setStructure(null);
        setOrderBlocks(zoneResult.status === 'fulfilled' ? (zoneResult.value.zones || []) : []);
      }

      if (candleResult.status === 'fulfilled' && candleResult.value.candles?.length > 5) {
        setCandles(candleResult.value.candles);
        setChartSource(candleResult.value.source || provider);
      } else {
        setCandles([]);
        setChartSource('unavailable');
      }
    });

    refresh();
    const timer = setInterval(refresh, 60000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [stock.symbol, range, provider, API]);

  if (!candles.length) {
    return <div className="chart-wrap">
      <div className="chart-toolbar">
        <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
        <div className="chart-tools">
          {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => setRange(value)} className={'time-btn ' + (range === value ? 'active' : '')}>{value}</button>)}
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
  ].filter(Number.isFinite);
  const min = Math.min(...candles.map(candle => candle.low), Number(stock.low), ...levelValues) * 0.998;
  const max = Math.max(...candles.map(candle => candle.high), Number(stock.high), ...levelValues) * 1.002;
  const y = value => top + (max - value) / (max - min) * (h - top - bottom);
  const x = index => left + index * ((w - left - right) / candles.length) + 3;
  const candleW = Math.max(4, (w - left - right) / candles.length * 0.48);
  const last = candles[candles.length - 1].close;
  const priceLineY = y(last);
  const labels = Array.from({ length: 5 }, (_, index) => max - (max - min) * index / 4);

  return <div className="chart-wrap">
    <div className="chart-toolbar">
      <div className="symbol-meta"><span className="symbol-mark">{stock.symbol.slice(0, 1)}</span><div><strong>{stock.symbol}</strong><small>{stock.name}</small></div></div>
      <div className="chart-tools">
        {['5m', '15m', '1H', '4H', '1D'].map(value => <button key={value} onClick={() => setRange(value)} className={'time-btn ' + (range === value ? 'active' : '')}>{value}</button>)}
        <button className={'icon-tool ' + (showZones ? 'active' : '')} onClick={() => setShowZones(value => !value)} title="Toggle smart money overlays">OB</button>
      </div>
    </div>
    <div className="chart-legend"><span><i className="dot green"/> Bullish candle</span><span><i className="dot red"/> Bearish candle</span><span><i className="legend-zone"/> Order block</span><span><i className="legend-fvg"/> FVG</span><span><i className="legend-break"/> BOS / CHoCH</span></div>
    <svg className="price-svg" viewBox={'0 0 ' + w + ' ' + h} role="img" aria-label={stock.symbol + ' candlestick chart'}>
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
    </svg>
    <div className="chart-foot"><span>{chartSource.toUpperCase()} OHLC DATA · {range} view · {structure?.summary?.trend || 'structure pending'}</span><span>Last close <b>₹{Number(last).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</b></span></div>
  </div>;
}
