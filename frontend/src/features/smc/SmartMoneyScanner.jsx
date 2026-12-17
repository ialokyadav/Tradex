import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Activity, ArrowUpRight, BrainCircuit, RefreshCw } from 'lucide-react';
import { backtestSMC, createSMCReview, deleteSavedSMCScan, deleteSMCReview, getSavedSMCScans, getSMCAnalysis, getSMCMultiTimeframe, getSMCReviewJournal, saveSMCScan, scanSMC, updateSMCReview, evaluateSMCReviews, uploadSMCReviewEvidence, downloadSMCReviewEvidence, deleteSMCReviewEvidence } from './api';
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
  const [reviewRows, setReviewRows] = useState([]);
  const [reviewSummary, setReviewSummary] = useState({});
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewEvaluating, setReviewEvaluating] = useState(false);
  const [reviewSaving, setReviewSaving] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const [reviewThesis, setReviewThesis] = useState('');
  const [reviewInvalidation, setReviewInvalidation] = useState('');
  const [reviewTags, setReviewTags] = useState('');
  const [reviewTrackingHorizon, setReviewTrackingHorizon] = useState('8');
  const [reviewAnnotations, setReviewAnnotations] = useState([]);
  const [reviewAnnotationKind, setReviewAnnotationKind] = useState('ENTRY');
  const [reviewAnnotationPrice, setReviewAnnotationPrice] = useState('');
  const [reviewAnnotationLabel, setReviewAnnotationLabel] = useState('');
  const [reviewAnnotationNote, setReviewAnnotationNote] = useState('');

  const [reviewDrafts, setReviewDrafts] = useState({});
  const [reviewEvidenceDrafts, setReviewEvidenceDrafts] = useState({});
  const [reviewEvidenceUploading, setReviewEvidenceUploading] = useState({});
  const [reviewEvidencePreviews, setReviewEvidencePreviews] = useState({});
  const [reviewEvidencePreviewLoading, setReviewEvidencePreviewLoading] = useState({});
  const reviewEvidencePreviewUrls = useRef(new Map());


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

  async function loadReviewJournal() {
    const token = localStorage.getItem('tradex_token');
    if (!token) {
      setReviewRows([]);
      setReviewSummary({});
      setReviewError('Sign in to access your personal SMC review journal.');
      return;
    }
    setReviewLoading(true);
    setReviewError('');
    try {
      const data = await getSMCReviewJournal(token, { limit: 100 });
      const rows = data.results || [];
      setReviewRows(rows);
      setReviewSummary(data.summary || {});
      setReviewDrafts(Object.fromEntries(rows.map(item => [item.id, {
        status: item.status,
        outcome: item.outcome,
        review_note: item.review_note || '',
      }])));
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewLoading(false);
    }
  }

  function addReviewAnnotation() {
    const price = Number(reviewAnnotationPrice);
    if (!Number.isFinite(price) || price <= 0) {
      setReviewError('Enter a positive price for the annotation.');
      return;
    }
    if (reviewAnnotations.length >= 20) {
      setReviewError('A review can contain at most 20 price annotations.');
      return;
    }
    const kind = reviewAnnotationKind;
    const label = reviewAnnotationLabel.trim() || kind.replaceAll('_', ' ');
    const note = reviewAnnotationNote.trim();
    if (label.length > 32 || note.length > 120) {
      setReviewError('Annotation label is limited to 32 characters and note to 120.');
      return;
    }
    setReviewAnnotations(current => [...current, {
      kind,
      price: Number(price.toFixed(4)),
      label,
      note,
    }]);
    setReviewAnnotationPrice('');
    setReviewAnnotationLabel('');
    setReviewAnnotationNote('');
    setReviewError('');
  }

  async function saveCurrentReview() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to save a personal SMC review.'); return; }
    if (!analysis || !symbol) { setReviewError('Load a provider-backed symbol analysis first.'); return; }
    setReviewSaving(true);
    setReviewError('');
    try {
      await createSMCReview({
        symbol,
        provider,
        interval,
        thesis: reviewThesis,
        invalidation_condition: reviewInvalidation,
        tags: reviewTags.split(',').map(value => value.trim()).filter(Boolean),
        tracking_horizon_bars: Number(reviewTrackingHorizon),
        annotations: reviewAnnotations,
      }, token);
      setReviewThesis('');
      setReviewInvalidation('');
      setReviewTags('');
      setReviewAnnotations([]);
      await loadReviewJournal();
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewSaving(false);
    }
  }

  async function evaluateReviewFollowthrough() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to evaluate your personal SMC reviews.'); return; }
    setReviewEvaluating(true);
    setReviewError('');
    try {
      const result = await evaluateSMCReviews(token);
      await loadReviewJournal();
      const changed = (result.results || []).filter(item => item.updated).length;
      setReviewError(changed
        ? `Updated ${changed} review(s) from new provider candles.`
        : 'No new completed provider candles were available for pending reviews.');
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewEvaluating(false);
    }
  }

  async function saveReviewUpdate(id) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to update your personal SMC review.'); return; }
    const draft = reviewDrafts[id];
    if (!draft) return;
    setReviewSaving(true);
    setReviewError('');
    try {
      await updateSMCReview(id, {
        status: draft.status,
        outcome: draft.outcome,
        review_note: draft.review_note,
      }, token);
      await loadReviewJournal();
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewSaving(false);
    }
  }

  async function uploadReviewEvidence(reviewId, event) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file) return;
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to upload private screenshot evidence.'); input.value = ''; return; }
    setReviewEvidenceUploading(current => ({ ...current, [reviewId]: true }));
    setReviewError('');
    try {
      const caption = reviewEvidenceDrafts[reviewId]?.caption || '';
      await uploadSMCReviewEvidence(reviewId, file, caption, token);
      setReviewEvidenceDrafts(current => ({ ...current, [reviewId]: { caption: '' } }));
      await loadReviewJournal();
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewEvidenceUploading(current => ({ ...current, [reviewId]: false }));
      input.value = '';
    }
  }

  async function downloadReviewEvidence(evidenceId) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to download private screenshot evidence.'); return; }
    try {
      const result = await downloadSMCReviewEvidence(evidenceId, token);
      const url = window.URL.createObjectURL(result.blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = result.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setReviewError(err.message);
    }
  }

  async function toggleReviewEvidencePreview(evidenceId) {
    const existing = reviewEvidencePreviewUrls.current.get(evidenceId);
    if (existing) {
      window.URL.revokeObjectURL(existing);
      reviewEvidencePreviewUrls.current.delete(evidenceId);
      setReviewEvidencePreviews(current => {
        const next = { ...current };
        delete next[evidenceId];
        return next;
      });
      return;
    }

    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to preview private screenshot evidence.'); return; }
    setReviewEvidencePreviewLoading(current => ({ ...current, [evidenceId]: true }));
    setReviewError('');
    try {
      const result = await downloadSMCReviewEvidence(evidenceId, token);
      const url = window.URL.createObjectURL(result.blob);
      reviewEvidencePreviewUrls.current.set(evidenceId, url);
      setReviewEvidencePreviews(current => ({ ...current, [evidenceId]: url }));
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewEvidencePreviewLoading(current => ({ ...current, [evidenceId]: false }));
    }
  }

  async function removeReviewEvidence(evidenceId) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to delete private screenshot evidence.'); return; }
    try {
      const previewUrl = reviewEvidencePreviewUrls.current.get(evidenceId);
      if (previewUrl) {
        window.URL.revokeObjectURL(previewUrl);
        reviewEvidencePreviewUrls.current.delete(evidenceId);
        setReviewEvidencePreviews(current => {
          const next = { ...current };
          delete next[evidenceId];
          return next;
        });
      }
      await deleteSMCReviewEvidence(evidenceId, token);
      await loadReviewJournal();
    } catch (err) {
      setReviewError(err.message);
    }
  }

  async function removeReview(id) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setReviewError('Sign in to delete your personal SMC review.'); return; }
    setReviewError('');
    try {
      await deleteSMCReview(id, token);
      await loadReviewJournal();
    } catch (err) {
      setReviewError(err.message);
    }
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
  useEffect(() => { loadReviewJournal(); }, []);
  useEffect(() => () => {
    reviewEvidencePreviewUrls.current.forEach(url => window.URL.revokeObjectURL(url));
    reviewEvidencePreviewUrls.current.clear();
  }, []);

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
  const earlyWarning = analysis?.early_warning || {};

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
          {multiTimeframe.confluence && <div className="smc-mtf-confluence">
            <div><small>HORIZON-WEIGHTED AGREEMENT</small><strong>{multiTimeframe.confluence.label.replaceAll('_', ' ')}</strong></div>
            <div><b>{multiTimeframe.confluence.alignment_score}%</b><span>Directional alignment · not probability</span></div>
            <div><b>{multiTimeframe.confluence.net_directional_score > 0 ? '+' : ''}{multiTimeframe.confluence.net_directional_score}</b><span>Net directional score</span></div>
          </div>}
          <div className="smc-mtf-grid">{multiTimeframe.timeframes.map(frame => <article key={frame.interval}><small>{frame.interval.toUpperCase()}</small><strong className={frame.bias === 'bullish' ? 'up' : frame.bias === 'bearish' ? 'down' : ''}>{frame.bias.toUpperCase()}</strong><span>Score {frame.score}/100</span><span>Watch {String(frame.early_warning || 'WAIT').replaceAll('_', ' ')}</span><span>Support {money(frame.support)}</span><span>Resistance {money(frame.resistance)}</span></article>)}</div>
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
        <section className={`smc-prediction-watch ${earlyWarning.direction || 'neutral'}`}>
          <div>
            <small>PRE-MOVE WATCH · RULE-BASED</small>
            <strong>{(earlyWarning.event || 'WAIT').replaceAll('_', ' ')}</strong>
            <span>{(earlyWarning.reasons || ['Waiting for a qualifying setup.']).join(' · ')}</span>
          </div>
          <div className="smc-watch-meta">
            <b>{earlyWarning.compression ? 'RANGE COMPRESSION' : 'NO COMPRESSION'}</b>
            <span>{earlyWarning.nearest_resistance ? 'Resistance ' + money(earlyWarning.nearest_resistance.midpoint) : 'Resistance unavailable'}</span>
            <span>{earlyWarning.nearest_support ? 'Support ' + money(earlyWarning.nearest_support.midpoint) : 'Support unavailable'}</span>
          </div>
          <p>{earlyWarning.confirmation_required || 'Wait for price and volume confirmation. This watch state is not a trade entry.'}</p>
        </section>
        <div className="smart-money-grid smc-zone-grid">
          <EventList title="SUPPORT ZONES" subtitle="Confirmed swing-low clusters · nearest first" rows={analysis.support_zones} renderRow={(zone, index) =>
            <p key={'support-zone-' + index}><i className="smart-bull-dot"/><strong>{zone.touches} TOUCHES</strong><span>{money(zone.low)} – {money(zone.high)}</span><em>{zone.distance_atr} ATR</em></p>}/>
          <EventList title="RESISTANCE ZONES" subtitle="Confirmed swing-high clusters · nearest first" rows={analysis.resistance_zones} renderRow={(zone, index) =>
            <p key={'resistance-zone-' + index}><i className="smart-bear-dot"/><strong>{zone.touches} TOUCHES</strong><span>{money(zone.low)} – {money(zone.high)}</span><em>{zone.distance_atr} ATR</em></p>}/>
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

    <section className="panel smart-money-panel smc-review-panel">
      <div className="panel-heading">
        <div><h3>SMC signal review journal</h3><p>Capture the current provider-backed structure snapshot, thesis and invalidation level. Review outcomes later; no trades are placed.</p></div>
        <div className="smc-toolbar">
          <button className="control-btn" onClick={evaluateReviewFollowthrough} disabled={reviewEvaluating}>{reviewEvaluating ? 'Evaluating…' : 'Evaluate follow-through'}</button>
          <button className="refresh-btn" onClick={loadReviewJournal} disabled={reviewLoading}>{reviewLoading ? 'Loading…' : 'Refresh journal'}</button>
        </div>
      </div>
      <div className="smc-review-summary">
        <Metric label="TOTAL REVIEWS" value={reviewSummary.total ?? 0}/>
        <Metric label="OPEN" value={reviewSummary.open ?? 0}/>
        <Metric label="REVIEWED" value={reviewSummary.reviewed ?? 0}/>
        <Metric label="PENDING OUTCOME" value={reviewSummary.pending_outcome ?? 0}/>
        <Metric label="PENDING PRICE PATH" value={reviewSummary.pending_followthrough ?? 0}/>
      </div>
      <div className="smc-review-create">
        <div><b>Save current analysis · {symbol || 'No symbol selected'}</b><small>{analysis ? provider.toUpperCase() + ' · ' + interval + ' · ' + (summary.bias || 'unknown').toUpperCase() + ' · score ' + (summary.setup_score ?? '—') : 'Load a symbol analysis before saving.'}</small></div>
        <label>Trade thesis / context<textarea rows="3" maxLength="5000" value={reviewThesis} onChange={event=>setReviewThesis(event.target.value)} placeholder="Why does this setup matter? What confluence supports it?"/></label>
        <label>Invalidation condition<textarea rows="2" maxLength="2000" value={reviewInvalidation} onChange={event=>setReviewInvalidation(event.target.value)} placeholder="What price action or structure would invalidate the idea?"/></label>
        <label>Follow-through horizon<select className="select-dark" value={reviewTrackingHorizon} onChange={event=>setReviewTrackingHorizon(event.target.value)}><option value="2">2 candles</option><option value="4">4 candles</option><option value="8">8 candles</option><option value="12">12 candles</option><option value="20">20 candles</option><option value="30">30 candles</option><option value="50">50 candles</option></select></label>
        <div className="smc-review-annotation-builder">
          <b>Price annotations (optional)</b>
          <div className="smc-review-annotation-inputs">
            <label>Type<select className="select-dark" value={reviewAnnotationKind} onChange={event=>setReviewAnnotationKind(event.target.value)}><option value="ENTRY">Entry</option><option value="INVALIDATION">Invalidation</option><option value="SUPPORT">Support</option><option value="RESISTANCE">Resistance</option><option value="TARGET">Target</option><option value="NOTE">Note level</option></select></label>
            <label>Price<input type="number" min="0.01" step="any" value={reviewAnnotationPrice} onChange={event=>setReviewAnnotationPrice(event.target.value)} placeholder="e.g. 25150"/></label>
            <label>Label<input value={reviewAnnotationLabel} onChange={event=>setReviewAnnotationLabel(event.target.value)} maxLength="32" placeholder="Optional"/></label>
            <label>Note<input value={reviewAnnotationNote} onChange={event=>setReviewAnnotationNote(event.target.value)} maxLength="120" placeholder="Optional note"/></label>
            <button type="button" className="control-btn" onClick={addReviewAnnotation} disabled={reviewAnnotations.length >= 20}>Add level</button>
          </div>
          {reviewAnnotations.length > 0 && <div className="smc-review-tags">{reviewAnnotations.map((item,index)=><button type="button" key={index} onClick={()=>setReviewAnnotations(current=>current.filter((_,i)=>i!==index))}>{item.kind} · {money(item.price)} ×</button>)}</div>}
        </div>
        <label>Tags (comma-separated)<input value={reviewTags} onChange={event=>setReviewTags(event.target.value)} placeholder="BOS, demand, opening-range"/></label>
        <button className="refresh-btn" onClick={saveCurrentReview} disabled={reviewSaving || !analysis}>{reviewSaving ? 'Saving…' : 'Save analysis to review journal'}</button>
      </div>
      {reviewError && <div className="data-notice sample"><span>REVIEW JOURNAL</span>{reviewError}</div>}
      {reviewRows.length ? <div className="smc-review-list">
        {reviewRows.map(item => {
          const draft = reviewDrafts[item.id] || { status: item.status, outcome: item.outcome, review_note: item.review_note || '' };
          const snapshot = item.event_snapshot || {};
          return <article className="smc-review-card" key={item.id}>
            <div className="smc-review-card-head">
              <div><b>{item.symbol}</b><span>{item.provider.toUpperCase()} · {item.interval} · captured {new Date(item.captured_at).toLocaleString('en-IN')}</span></div>
              <div className="smc-review-badges"><span className={'side-pill ' + (item.bias === 'bullish' ? 'bullish' : item.bias === 'bearish' ? 'bearish' : 'neutral')}>{item.bias}</span><span>Score {item.setup_score ?? '—'}/100</span></div>
            </div>
            <div className="smc-review-levels">
              <span>Reference {money(item.reference_price)}</span><span>Support {money(item.support)}</span><span>Resistance {money(item.resistance)}</span>
            </div>
            {item.thesis && <p><b>Thesis:</b> {item.thesis}</p>}
            {item.invalidation_condition && <p><b>Invalidation:</b> {item.invalidation_condition}</p>}
            <div className="smc-review-events">
              <span>Market follow-through: <b>{item.market_followthrough}</b></span>
              <span>Observed candles: {item.observed_bars}/{item.tracking_horizon_bars}</span>
              <span>Price change: {item.price_change_percent == null ? '—' : (item.price_change_percent > 0 ? '+' : '') + item.price_change_percent + '%'}</span>
              <span>Latest: {money(item.latest_price)}</span>
              <span>OB {snapshot.order_blocks?.length || 0}</span>
              <span>BOS/CHoCH {snapshot.structure_breaks?.length || 0}</span>
              <span>FVG {snapshot.fair_value_gaps?.length || 0}</span>
              <span>Sweeps {snapshot.liquidity_sweeps?.length || 0}</span>
            </div>
            {item.tags?.length > 0 && <div className="smc-review-tags">{item.tags.map(tag=><span key={tag}>{tag}</span>)}</div>}
            {item.annotations?.length > 0 && <div className="smc-review-annotations">
              {item.annotations.map((annotation,index)=><span key={index} className={'smc-annotation-' + annotation.kind.toLowerCase()}>
                <b>{annotation.kind}</b> · {money(annotation.price)} {annotation.label !== annotation.kind ? '· ' + annotation.label : ''}{annotation.note ? ' · ' + annotation.note : ''}
              </span>)}
            </div>}
            <div className="smc-review-evidence">
              <b>Screenshot evidence</b>
              <div className="smc-review-evidence-upload">
                <label>Caption<input value={reviewEvidenceDrafts[item.id]?.caption || ''} maxLength="240" onChange={event=>setReviewEvidenceDrafts(current=>({...current,[item.id]:{caption:event.target.value}}))} placeholder="What does this chart screenshot show?"/></label>
                <label>Upload PNG / JPEG / WebP (max 5 MB)<input type="file" accept="image/png,image/jpeg,image/webp" onChange={event=>uploadReviewEvidence(item.id,event)} disabled={Boolean(reviewEvidenceUploading[item.id]) || (item.evidence?.length || 0) >= 5}/></label>
                <small>{reviewEvidenceUploading[item.id] ? 'Uploading private evidence…' : (item.evidence?.length || 0) + ' / 5 attachments'}</small>
              </div>
              {item.evidence?.length > 0 && <div className="smc-review-evidence-list">{item.evidence.map(evidence=><div key={evidence.id}>
                <span><b>{evidence.original_name}</b><small>{evidence.caption || 'No caption'} · {(evidence.size_bytes / 1024).toFixed(0)} KB · {new Date(evidence.uploaded_at).toLocaleString('en-IN')}</small></span>
                <span>
                  <button type="button" className="control-btn" onClick={()=>toggleReviewEvidencePreview(evidence.id)} disabled={Boolean(reviewEvidencePreviewLoading[evidence.id])}>{reviewEvidencePreviewLoading[evidence.id] ? 'Loading…' : reviewEvidencePreviews[evidence.id] ? 'Hide preview' : 'Preview'}</button>
                  <button type="button" className="control-btn" onClick={()=>downloadReviewEvidence(evidence.id)}>Download</button>
                  <button type="button" className="control-btn" onClick={()=>removeReviewEvidence(evidence.id)}>Delete</button>
                </span>
                {reviewEvidencePreviews[evidence.id] && <img className="smc-review-evidence-preview" src={reviewEvidencePreviews[evidence.id]} alt={evidence.caption || evidence.original_name}/>}
              </div>)}</div>}
            </div>
            <div className="smc-review-edit">
              <label>Status<select className="select-dark" value={draft.status} onChange={event=>setReviewDrafts(current=>({...current,[item.id]:{...draft,status:event.target.value}}))}><option value="OPEN">Open</option><option value="REVIEWED">Reviewed</option><option value="ARCHIVED">Archived</option></select></label>
              <label>Outcome<select className="select-dark" value={draft.outcome} onChange={event=>setReviewDrafts(current=>({...current,[item.id]:{...draft,outcome:event.target.value}}))}><option value="PENDING">Not reviewed</option><option value="WORKED">Worked as expected</option><option value="FAILED">Invalidated / failed</option><option value="UNCLEAR">Unclear</option><option value="NOT_TAKEN">Not traded</option></select></label>
              <label className="smc-review-note">Review note<textarea rows="2" maxLength="5000" value={draft.review_note} onChange={event=>setReviewDrafts(current=>({...current,[item.id]:{...draft,review_note:event.target.value}}))} placeholder="What happened after the setup was captured?"/></label>
              <div><button className="refresh-btn" onClick={()=>saveReviewUpdate(item.id)} disabled={reviewSaving}>{reviewSaving ? 'Saving…' : 'Save review'}</button><button className="control-btn" onClick={()=>removeReview(item.id)}>Delete</button></div>
            </div>
          </article>;
        })}
      </div> : <div className="empty-state">{reviewLoading ? 'Loading personal SMC reviews…' : 'No SMC reviews saved yet. Capture the selected symbol analysis to start a private review history.'}</div>}
      <p className="local-note">The event snapshot is a point-in-time provider-derived analytical view. Market follow-through is calculated from only the next configured number of new provider candle closes and remains separate from the human review outcome. It does not prove institutional order ownership, actual execution or realized trade performance. Private screenshot evidence can be previewed or downloaded by the review owner. TradeX stores these images as user-provided evidence and does not OCR or automatically interpret their contents.</p>
    </section>
  </div>;
}
