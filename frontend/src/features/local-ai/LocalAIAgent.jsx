import React, { useEffect, useMemo, useState } from 'react';
import { Activity, Bot, BrainCircuit, CircleAlert, Cpu, Play, RefreshCw, Send, ShieldCheck, Sparkles, Trash2, Wifi, WifiOff } from 'lucide-react';
import './local-ai.css';

export default function LocalAIAgent({ apiBase = '', provider = 'upstox', user, onLogin }) {
  const [status, setStatus] = useState(null);
  const [report, setReport] = useState(null);
  const [messages, setMessages] = useState([]);
  const [includeMarketPulse, setIncludeMarketPulse] = useState(false);
  const [pulseSymbol, setPulseSymbol] = useState('NIFTY');
  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [riskSettings, setRiskSettings] = useState({ paper_capital: '', risk_percent: 0.5, max_daily_loss_percent: 2, max_exposure_percent: 50, max_open_positions: 3, max_trades_per_day: 5, auto_paper_enabled: false, kill_switch_enabled: false, ai_watchlist_monitor_enabled: false, ai_watchlist_provider: 'upstox', ai_watchlist_interval: '15min', ai_watchlist_min_score: 70 });
  const [positions, setPositions] = useState([]);
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [chatHistoryBusy, setChatHistoryBusy] = useState(false);
  const [scanInterval, setScanInterval] = useState('15min');
  const [scanSymbols, setScanSymbols] = useState('');
  const [selectedModel, setSelectedModel] = useState('');
  const [modelOptions, setModelOptions] = useState([]);
  const [modelInstalled, setModelInstalled] = useState(false);
  const [scanHistory, setScanHistory] = useState([]);
  const [scanHistoryBusy, setScanHistoryBusy] = useState(false);
  const [optionRecommendation, setOptionRecommendation] = useState(null);
  const [optionsBusy, setOptionsBusy] = useState(false);
  const [optionsError, setOptionsError] = useState('');
  const [optionsCapital, setOptionsCapital] = useState('');
  const [currentOptionsExposure, setCurrentOptionsExposure] = useState('');
  const [optionRisk, setOptionRisk] = useState(null);
  const [optionRiskBusy, setOptionRiskBusy] = useState(false);
  const [optionRiskError, setOptionRiskError] = useState('');
  const [paperSignals, setPaperSignals] = useState([]);
  const [paperSignalSummary, setPaperSignalSummary] = useState(null);
  const [paperSignalBusy, setPaperSignalBusy] = useState(false);
  const [paperSignalError, setPaperSignalError] = useState('');
  const [paperSignalNotice, setPaperSignalNotice] = useState('');

  const token = useMemo(() => localStorage.getItem('tradex_token') || '', [user]);
  const headers = { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Token ' + token } : {}) };

  async function request(path, body) {
    const response = await fetch(apiBase + path, {
      method: body ? 'POST' : 'GET',
      headers: body ? headers : {},
      ...(body ? { body: JSON.stringify(body) } : {}),
      cache: 'no-store',
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'Local AI request failed.');
    return data;
  }

  async function refreshStatus() {
    try {
      setStatus(await request('/api/local-ai/status/'));
    } catch (err) {
      setError(err.message);
    }
  }

  async function privateRequest(path, method = 'GET', body = null) {
    const response = await fetch(apiBase + path, {
      method, headers,
      ...(body ? { body: JSON.stringify(body) } : {}),
      cache: 'no-store',
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'TradeX request failed.');
    return data;
  }

  async function loadPaperState() {
    if (!user || !token) return;
    try {
      const [settingsData, positionsData, modelData] = await Promise.all([
        privateRequest('/api/local-ai/risk/settings/'),
        privateRequest('/api/local-ai/paper/positions/'),
      ]);
      setRiskSettings({ ...settingsData, paper_capital: settingsData.paper_capital ?? '' });
      setPositions(positionsData.results || []);
      setSelectedModel(modelData.selected_model || '');
      setModelOptions(modelData.installed_models || []);
      setModelInstalled(Boolean(modelData.model_installed));
    } catch (err) { setError(err.message); }
  }


  async function loadScanHistory() {
    if (!user || !token) { setScanHistory([]); return; }
    setScanHistoryBusy(true);
    try {
      const data = await privateRequest('/api/local-ai/history/scans/');
      setScanHistory(data.results || []);
    } catch (err) { setError(err.message); }
    finally { setScanHistoryBusy(false); }
  }

  function restoreScan(run) {
    setReport({ ...run.report, scan_run_id: run.id, scan_scope: run.scan_scope, symbols_scanned: run.symbols });
  }

  async function deleteScan(runId) {
    try {
      await privateRequest('/api/local-ai/history/scans/' + runId + '/', 'DELETE');
      setScanHistory(items => items.filter(item => item.id !== runId));
    } catch (err) { setError(err.message); }
  }

  async function loadChatHistory(selectedId = null) {
    if (!user || !token) { setMessages([]); setConversationId(null); setConversations([]); setSelectedModel(''); setModelOptions([]); setModelInstalled(false); setScanHistory([]); setPaperSignals([]); setPaperSignalSummary(null); return; }
    setChatHistoryBusy(true);
    try {
      const suffix = selectedId ? '?conversation_id=' + selectedId : '';
      const data = await privateRequest('/api/local-ai/chat/history/' + suffix);
      setConversationId(data.conversation?.id || null);
      setConversations(data.conversations || []);
      setMessages(data.messages || []);
    } catch (err) { setError(err.message); }
    finally { setChatHistoryBusy(false); }
  }

  function startNewChat() {
    setConversationId(null);
    setMessages([]);
    setError('');
  }

  async function selectConversation(id) {
    if (id) await loadChatHistory(id);
  }

  async function clearChat() {
    if (!user || !token || !conversationId) return;
    try {
      const suffix = '?conversation_id=' + conversationId;
      await privateRequest('/api/local-ai/chat/history/' + suffix, 'DELETE');
      setMessages([]);
      setConversations(items => items.filter(item => item.id !== conversationId));
      setConversationId(null);
    } catch (err) { setError(err.message); }
  }

  useEffect(() => { loadChatHistory(); loadScanHistory(); }, [user, token]);

  async function changeLocalModel(model) {
    const previous = selectedModel;
    setSelectedModel(model);
    try {
      const result = await privateRequest('/api/local-ai/model/', 'POST', { model });
      setSelectedModel(result.selected_model);
    } catch (err) {
      setSelectedModel(previous);
      setError(err.message);
    }
  }

  async function saveRiskSettings(event) {
    event.preventDefault();
    if (!user || !token) { onLogin?.(); return; }
    setSettingsBusy(true); setError('');
    try {
      const payload = {
        ...riskSettings,
        paper_capital: riskSettings.paper_capital === '' ? null : Number(riskSettings.paper_capital),
        risk_percent: Number(riskSettings.risk_percent),
        max_daily_loss_percent: Number(riskSettings.max_daily_loss_percent),
        max_exposure_percent: Number(riskSettings.max_exposure_percent),
        max_open_positions: Number(riskSettings.max_open_positions),
        max_trades_per_day: Number(riskSettings.max_trades_per_day),
        ai_watchlist_min_score: Number(riskSettings.ai_watchlist_min_score),
      };
      const saved = await privateRequest('/api/local-ai/risk/settings/', 'POST', payload);
      setRiskSettings({ ...saved, paper_capital: saved.paper_capital ?? '' });
      await loadPaperState();
      await loadScanHistory();
    } catch (err) { setError(err.message); }
    finally { setSettingsBusy(false); }
  }

  useEffect(() => { refreshStatus(); }, []);
  useEffect(() => { loadPaperState(); loadPaperSignals(); }, [user, token]);

  async function runOptionsIntelligence() {
    setOptionsBusy(true);
    setOptionsError('');
    setOptionRisk(null);
    setOptionRiskError('');
    try {
      const query = '?provider=' + encodeURIComponent(provider) + '&interval=' + encodeURIComponent(scanInterval);
      const response = await fetch(apiBase + '/api/options/ai/recommendation/' + query, { cache: 'no-store' });
      const data = await response.json().catch(() => ({}));
      if (!response.ok && data.signal !== 'NO TRADE') throw new Error(data.detail || 'Options intelligence is unavailable.');
      setOptionRecommendation(data);
    } catch (err) {
      setOptionRecommendation(null);
      setOptionsError(err.message);
    } finally { setOptionsBusy(false); }
  }

  async function loadPaperSignals() {
    if (!user || !token) { setPaperSignals([]); setPaperSignalSummary(null); return; }
    try {
      const data = await privateRequest('/api/options/paper-signals/');
      setPaperSignals(data.results || []);
      setPaperSignalSummary({ outcome_counts: data.outcome_counts || {}, premium_counts: data.premium_counts || {}, scope_note: data.scope_note });
    } catch (err) { setPaperSignalError(err.message); }
  }

  async function saveOptionPaperSignal() {
    if (!user || !token) { onLogin?.(); return; }
    setPaperSignalBusy(true); setPaperSignalError(''); setPaperSignalNotice('');
    try {
      const data = await privateRequest('/api/options/paper-signals/', 'POST', {
        provider, interval: scanInterval,
        expiry: optionRecommendation?.option?.expiry,
        horizon_bars: 8,
      });
      setPaperSignalNotice(data.detail || 'Paper signal saved.');
      await loadPaperSignals();
    } catch (err) { setPaperSignalError(err.message); }
    finally { setPaperSignalBusy(false); }
  }

  async function evaluatePaperSignals() {
    if (!user || !token) { onLogin?.(); return; }
    setPaperSignalBusy(true); setPaperSignalError(''); setPaperSignalNotice('');
    try {
      const data = await privateRequest('/api/options/paper-signals/evaluate/', 'POST', {});
      setPaperSignalNotice(data.detail || ('Evaluated ' + (data.count || 0) + ' pending paper signals.'));
      await loadPaperSignals();
    } catch (err) { setPaperSignalError(err.message); }
    finally { setPaperSignalBusy(false); }
  }

  async function calculateOptionRiskSize() {
    if (!user || !token) { onLogin?.(); return; }
    if (!optionRecommendation?.option || optionRecommendation.signal === 'NO TRADE') return;
    if (provider !== 'upstox') {
      setOptionRiskError('A supported Upstox contract master is required for exchange lot-size validation.');
      return;
    }
    const capital = Number(optionsCapital);
    if (!Number.isFinite(capital) || capital <= 0) {
      setOptionRiskError('Enter a valid capital amount for risk sizing.');
      return;
    }
    setOptionRiskBusy(true); setOptionRiskError(''); setOptionRisk(null);
    try {
      const expiry = optionRecommendation.option.expiry;
      if (!expiry) throw new Error('Recommendation does not include a verified contract expiry.');
      const contractResponse = await fetch(apiBase + '/api/options/contracts/?provider=upstox&expiry=' + encodeURIComponent(expiry), { cache: 'no-store' });
      const contractData = await contractResponse.json().catch(() => ({}));
      if (!contractResponse.ok) throw new Error(contractData.detail || 'Live option contract master is unavailable.');
      const contract = (contractData.contracts || []).find(item => item.instrument_key === optionRecommendation.option.instrument_key);
      if (!contract || !Number.isInteger(Number(contract.lot_size)) || Number(contract.lot_size) <= 0) {
        throw new Error('The selected instrument is missing a valid exchange lot size. Position sizing was blocked.');
      }
      const riskPolicy = await privateRequest('/api/options/risk/settings/');
      if (riskPolicy.settings?.max_exposure != null && currentOptionsExposure.trim() === '') {
        throw new Error('Your saved policy has a maximum exposure limit. Enter your current open options exposure so the calculator can apply it.');
      }
      const result = await privateRequest('/api/options/risk/calculate/', 'POST', {
        capital,
        entry: Number(optionRecommendation.entry),
        stop_loss: Number(optionRecommendation.stop_loss),
        lot_size: Number(contract.lot_size),
        exposure: currentOptionsExposure.trim() === '' ? 0 : Number(currentOptionsExposure),
        side: 'BUY',
      });
      setOptionRisk({ ...result, lot_size: Number(contract.lot_size), freeze_quantity: Number(contract.freeze_quantity || 0) });
    } catch (err) { setOptionRiskError(err.message); }
    finally { setOptionRiskBusy(false); }
  }

  async function runAgent() {
    if (!user || !token) { onLogin?.(); return; }
    setBusy(true); setError('');
    try {
      const symbols = scanSymbols.split(',').map(value => value.trim().toUpperCase()).filter(Boolean).slice(0, 50);
      const data = await request('/api/local-ai/agent/run/', { provider, interval: scanInterval, limit: 25, ...(symbols.length ? { symbols } : {}) });
      setReport(data);
      await loadPaperState();
      await loadScanHistory();
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  async function runWatchlistAgent() {
    if (!user || !token) { onLogin?.(); return; }
    setBusy(true); setError('');
    try {
      const data = await request('/api/local-ai/agent/watchlist/', { provider, interval: scanInterval });
      setReport(data);
      await loadPaperState();
      await loadScanHistory();
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  async function sendMessage(event) {
    event.preventDefault();
    const message = prompt.trim();
    if (!message || busy) return;
    if (!user || !token) { onLogin?.(); return; }
    setMessages(items => [...items, { role: 'user', content: message }]);
    setPrompt(''); setBusy(true); setError('');
    try {
      const data = await request('/api/local-ai/chat/', {
        message,
        conversation_id: conversationId,
        provider,
        include_market_pulse: includeMarketPulse,
        pulse_symbol: pulseSymbol,
        context: { provider: report?.provider || provider, scan_scope: report?.scan_scope || 'MARKET_SCAN', symbols_scanned: report?.symbols_scanned || [], candidates: report?.equity_candidates || [], option_contracts: report?.option_contracts || [], paper_positions: positions, option_recommendation: optionRecommendation, option_risk_sizing: optionRisk },
      });
      setConversationId(data.conversation_id);
      setMessages(items => [...items, (data.messages || []).slice(-1)[0] || { role: 'assistant', content: data.answer, model: data.model }]);
      setConversations(items => [{ id: data.conversation_id, title: message.slice(0, 117) }, ...items.filter(item => item.id !== data.conversation_id)].slice(0, 30));
    } catch (err) {
      setError(err.message);
      setMessages(items => [...items, { role: 'assistant', content: 'I could not reach your local Ollama model. Check that Ollama is running and the model is installed.' }]);
    } finally { setBusy(false); }
  }

  const ollama = status?.ollama;
  const money = value => value == null ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });

  return <div className="local-ai-workspace">
    <section className="local-ai-hero">
      <div className="local-ai-hero-copy">
        <div className="local-ai-eyebrow"><Sparkles size={13}/> PRIVATE LOCAL INTELLIGENCE</div>
        <h2>TradeX AI Agent</h2>
        <p>Local Ollama reasoning with provider-backed Indian market scans. Quantitative signals stay separate from AI explanations.</p>
      </div>
      <div className="local-ai-state"><span className={ollama?.available ? 'state-dot online' : 'state-dot'}/><b>{ollama?.available ? 'OLLAMA REACHABLE' : 'OLLAMA OFFLINE'}</b><small>{ollama?.configured_model || 'qwen2.5:3b'}</small></div>
    </section>

    <div className="local-ai-status-grid">
      <div className="local-ai-status-card"><Cpu size={17}/><span>LOCAL MODEL</span><b>{!ollama?.available ? 'Not connected' : modelInstalled ? 'Installed' : 'Model missing'}</b><small>{selectedModel || ollama?.configured_model || 'Checking model…'}</small><button type="button" className="local-ai-refresh-model" onClick={() => { refreshStatus(); loadPaperState(); }}>Refresh local AI</button></div>
      <div className="local-ai-status-card"><Activity size={17}/><span>MARKET DATA</span><b>{provider === 'upstox' ? 'Upstox selected' : 'Yahoo Finance selected'}</b><small>No synthetic prices · source errors stay visible</small></div>
      <div className="local-ai-status-card"><ShieldCheck size={17}/><span>EXECUTION</span><b className="warning-text">Paper only</b><small>Automatic live orders are locked</small></div>
    </div>

    {!user && <div className="local-ai-notice"><CircleAlert size={16}/> Sign in to run scans and chat with your private agent. <button onClick={onLogin}>Sign in</button></div>}
    {error && <div className="local-ai-error"><CircleAlert size={15}/>{error}</div>}


    <section className="panel local-ai-risk-panel">
      <div className="panel-heading"><div><h3>Automatic paper-trading controls</h3><p>These settings authorize simulated equity entries only. Live broker orders remain disabled.</p></div><span className="side-pill neutral">PAPER ONLY</span></div>
      <form className="local-ai-risk-form" onSubmit={saveRiskSettings}>
        <label>Paper capital (₹)<input type="number" min="1" step="1000" value={riskSettings.paper_capital} onChange={e => setRiskSettings(v => ({...v, paper_capital: e.target.value}))} placeholder="Set test capital"/></label>
        <label>Risk per trade (%)<input type="number" min="0.01" max="2" step="0.05" value={riskSettings.risk_percent} onChange={e => setRiskSettings(v => ({...v, risk_percent: e.target.value}))}/></label>
        <label>Daily loss limit (%)<input type="number" min="0.1" max="20" step="0.1" value={riskSettings.max_daily_loss_percent} onChange={e => setRiskSettings(v => ({...v, max_daily_loss_percent: e.target.value}))}/></label>
        <label>Max exposure (%)<input type="number" min="0.1" max="100" step="1" value={riskSettings.max_exposure_percent} onChange={e => setRiskSettings(v => ({...v, max_exposure_percent: e.target.value}))}/></label>
        <label>Max open positions<input type="number" min="1" max="20" step="1" value={riskSettings.max_open_positions} onChange={e => setRiskSettings(v => ({...v, max_open_positions: e.target.value}))}/></label>
        <label>Max entries per day<input type="number" min="1" max="50" step="1" value={riskSettings.max_trades_per_day} onChange={e => setRiskSettings(v => ({...v, max_trades_per_day: e.target.value}))}/></label>
        <label className="local-ai-toggle"><input type="checkbox" checked={riskSettings.auto_paper_enabled} onChange={e => setRiskSettings(v => ({...v, auto_paper_enabled: e.target.checked}))}/> Enable automatic paper entries</label>
        <label className="local-ai-toggle kill"><input type="checkbox" checked={riskSettings.kill_switch_enabled} onChange={e => setRiskSettings(v => ({...v, kill_switch_enabled: e.target.checked}))}/> Emergency kill switch</label>
        <div className="local-ai-monitor-divider"><b>Scheduled AI watchlist monitoring</b><small>Runs only when the local scan command is scheduled. Disabled by default; does not place broker orders.</small></div>
        <label className="local-ai-toggle"><input type="checkbox" checked={riskSettings.ai_watchlist_monitor_enabled} onChange={e => setRiskSettings(v => ({...v, ai_watchlist_monitor_enabled: e.target.checked}))}/> Enable scheduled watchlist scans</label>
        <label>Monitor provider<select value={riskSettings.ai_watchlist_provider} onChange={e => setRiskSettings(v => ({...v, ai_watchlist_provider: e.target.value}))}><option value="upstox">Upstox</option><option value="yahoo">Yahoo Finance</option></select></label>
        <label>Monitor timeframe<select value={riskSettings.ai_watchlist_interval} onChange={e => setRiskSettings(v => ({...v, ai_watchlist_interval: e.target.value}))}><option value="5min">5 minutes</option><option value="15min">15 minutes</option><option value="30min">30 minutes</option><option value="1h">1 hour</option><option value="4h">4 hours</option><option value="1day">1 day</option></select></label>
        <label>Minimum setup score<input type="number" min="50" max="95" step="1" value={riskSettings.ai_watchlist_min_score} onChange={e => setRiskSettings(v => ({...v, ai_watchlist_min_score: e.target.value}))}/></label>
        <div className="local-ai-risk-actions"><small>Hard cap: 2% risk per position. Scheduled scans require a local scheduler; paper entries still need their separate opt-in.</small><button className="primary-btn" disabled={settingsBusy || !user}>{settingsBusy ? 'Saving…' : 'Save risk controls'}</button></div>
      </form>
    </section>

    <section className="panel local-ai-positions-panel">
      <div className="panel-heading"><div><h3>Paper positions</h3><p>Provider-marked simulated positions · excludes fees and slippage</p></div><span className="side-pill neutral">{positions.filter(p => p.status === 'OPEN').length} OPEN</span></div>
      <div className="local-ai-table-wrap"><table className="stock-table"><thead><tr><th>SYMBOL</th><th>SIDE</th><th>QTY</th><th>ENTRY</th><th>MARK</th><th>STOP / TARGET</th><th>STATUS</th></tr></thead><tbody>
        {positions.map(p => <tr key={p.id}><td><b>{p.symbol}</b><small className="local-ai-provider">{p.provider}</small></td><td><span className={'side-pill ' + (p.side === 'LONG' ? 'bullish' : 'bearish')}>{p.side}</span></td><td>{p.quantity}</td><td className="mono">{money(p.entry_price)}</td><td className="mono">{money(p.current_price)}</td><td className="mono">{money(p.stop_loss)} / {money(p.target_price)}</td><td>{p.status}</td></tr>)}
      </tbody></table>{!positions.length && <div className="empty-state">No paper positions yet. Configure capital and enable automatic paper entries to start a simulation.</div>}</div>
    </section>
    <div className="local-ai-grid">
      <section className="panel local-ai-scan-panel">
        <div className="panel-heading"><div><h3>Autonomous market scan</h3><p>Equities plus available options contracts · {scanInterval} scan</p></div><span className="side-pill neutral">SCAN</span></div>
        <div className="local-ai-scan-body">
          <div className="local-ai-scan-summary"><div><small>ACTIVE SOURCE</small><b>{provider.toUpperCase()}</b></div><div><small>INSTRUMENTS</small><b>Stocks + Upstox options</b></div><div><small>LIVE ORDERS</small><b>Disabled</b></div></div>
          <div className="local-ai-scan-controls">
            <label>Timeframe<select value={scanInterval} onChange={event => setScanInterval(event.target.value)}><option value="5min">5 minutes</option><option value="15min">15 minutes</option><option value="30min">30 minutes</option><option value="1h">1 hour</option><option value="4h">4 hours</option><option value="1day">1 day</option></select></label>
            <label>Symbols (optional)<input value={scanSymbols} onChange={event => setScanSymbols(event.target.value)} placeholder="RELIANCE, TCS, INFY"/></label>
          </div>
          <div className="local-ai-run-actions">
            <button className="primary-btn local-ai-run" onClick={runAgent} disabled={busy}>
              {busy ? <RefreshCw size={15} className="spin"/> : <Play size={15}/>} {busy ? 'Scanning…' : 'Run market scan'}
            </button>
            <button className="local-ai-watchlist-run" onClick={runWatchlistAgent} disabled={busy || !user} title="Scan only symbols saved in your TradeX watchlist">
              <Activity size={14}/> Scan my watchlist
            </button>
          </div>
          {!ollama?.available && <small className="local-ai-hint">Start Ollama locally before running the agent. Market scans use TradeX quantitative services; AI chat requires Ollama.</small>}
          {scanHistory.length > 0 && <div className="local-ai-scan-history">
            <div className="local-ai-history-heading"><b>Recent AI scans</b><small>{scanHistoryBusy ? 'Refreshing…' : 'Private · last 30 runs'}</small></div>
            {scanHistory.slice(0, 8).map(item => <div className="local-ai-history-row" key={item.id}>
              <button type="button" onClick={() => restoreScan(item)}><b>{item.scan_scope === 'USER_WATCHLIST' ? 'Watchlist' : 'Market scan'}</b><small>{item.provider.toUpperCase()} · {item.interval} · {item.symbols?.length || 0} custom symbols</small><small>{new Date(item.created_at).toLocaleString()}</small></button>
              <button type="button" className="local-ai-history-delete" onClick={() => deleteScan(item.id)} title="Delete scan history"><Trash2 size={12}/></button>
            </div>)}
          </div>}
          {report && <>
            <div className="local-ai-report-head"><div><b>Scan completed</b><small>{report.provider?.toUpperCase()} · {report.scan_scope === 'USER_WATCHLIST' ? 'YOUR WATCHLIST' : 'MARKET SCAN'} · {report.status}</small></div><span className="side-pill neutral">NO ORDERS</span></div>
            <div className="local-ai-result-kpis"><div><small>EQUITY SETUPS</small><b>{report.equity_candidates?.length || 0}</b></div><div><small>OPTION CONTRACTS</small><b>{report.option_contracts?.length || 0}</b></div></div>
            <div className="local-ai-table-wrap"><table className="stock-table"><thead><tr><th>SYMBOL</th><th>BIAS</th><th>SCORE</th><th>LAST PRICE</th></tr></thead><tbody>
              {(report.equity_candidates || []).map(row => <tr key={row.symbol}><td><b>{row.symbol}</b></td><td><span className={'side-pill ' + row.bias}>{row.bias}</span></td><td>{row.score}/100</td><td className="mono">{money(row.last_price)}</td></tr>)}
            </tbody></table>{!report.equity_candidates?.length && <div className="empty-state">No equity candidates met the 70/100 screening threshold.</div>}</div>
            <div className="local-ai-options-list"><b>Options contracts passing quote/liquidity filters</b>
              {(report.option_contracts || []).slice(0, 8).map((row, index) => <div key={row.instrument_key || index}><span>{row.strike} {row.option_type}</span><small>Bid {money(row.bid)} · Ask {money(row.ask)} · OI {money(row.open_interest)}</small><strong>{row.score}</strong></div>)}
              {!report.option_contracts?.length && <small>{provider === 'yahoo' ? 'Yahoo Finance mode does not provide a supported live options chain in this scanner.' : 'No contracts passed the live quote and liquidity filters.'}</small>}
            </div>
            {report.paper_execution && <div className="local-ai-paper-result">
              <b>Automatic paper cycle · {report.paper_execution.mode}</b>
              <div><span>Opened: <strong>{report.paper_execution.opened?.length || 0}</strong></span><span>Closed: <strong>{report.paper_execution.closed?.length || 0}</strong></span><span>Blocked/skipped: <strong>{report.paper_execution.skipped?.length || 0}</strong></span></div>
              {report.paper_execution.skipped?.slice(0, 4).map((item, index) => <small key={index}>{item}</small>)}
              <small>{report.paper_execution.options_execution}</small>
            </div>}
            <div className="local-ai-execution-lock"><ShieldCheck size={15}/><span>{report.execution_block}</span></div>
          </>}
        </div>
      </section>

      <section className="panel local-ai-chat-panel">
        <div className="panel-heading"><div><h3><Bot size={15}/> LogicGrid · Local market assistant</h3><p>Private conversation history · Ollama on this Mac</p></div><div className="local-ai-chat-tools"><select className="local-ai-model-select" value={selectedModel || ollama?.configured_model || ''} onChange={event => changeLocalModel(event.target.value)} disabled={!modelOptions.length} aria-label="Local AI model">{selectedModel && !modelOptions.includes(selectedModel) && <option value={selectedModel}>{selectedModel} · not installed</option>}{(modelOptions.length ? modelOptions : [selectedModel || ollama?.configured_model || 'qwen2.5:3b']).map(model => <option key={model} value={model}>{model}</option>)}</select><select className="local-ai-conversation-select" value={conversationId || ''} onChange={event => selectConversation(event.target.value)} aria-label="Conversation history"><option value="">New conversation</option>{conversations.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select><button type="button" className="local-ai-clear-chat" onClick={startNewChat} title="Start a new conversation">New</button><button type="button" className="local-ai-clear-chat" onClick={clearChat} disabled={!conversationId || chatHistoryBusy} title="Delete this conversation"><Trash2 size={13}/> Delete</button></div></div>
        <div className="local-ai-chat-log">
          {!messages.length && <div className="local-ai-chat-empty">{chatHistoryBusy ? <small>Loading your private conversation…</small> : null}<BrainCircuit size={25}/><b>Ask your market assistant</b><p>Try: “Explain the strongest setups in my latest scan and list their invalidation risks.”</p></div>}
          {messages.map((item, index) => <div key={index} className={'local-ai-message ' + item.role}><span>{item.role === 'user' ? 'YOU' : 'LOGICGRID AI'}</span><p>{item.content}</p>{item.model && <small>{item.model} · local inference</small>}</div>)}
          {busy && <div className="local-ai-thinking"><span/> Thinking locally…</div>}
        </div>
        <div className="local-ai-quick-prompts">
          <button type="button" onClick={() => setPrompt('Explain the strongest setups in my latest scan, including evidence, invalidation and reasons to avoid a trade.')}>Explain scan</button>
          <button type="button" onClick={() => setPrompt('Review my current paper positions, unrealized risk and exposure. Flag any risk-limit concerns.')}>Review paper risk</button>
          <button type="button" onClick={() => { setIncludeMarketPulse(true); setPrompt('Analyze ${pulseSymbol} using the latest Market Pulse evidence. Separate observed data from interpretation, identify conflicting signals, and state what would invalidate the view. If evidence is stale or incomplete, say NO TRADE.'); }}>NIFTY Pulse analysis</button>
          <button type="button" onClick={() => setPrompt('Explain my latest CE/PE/NO TRADE recommendation, its contract-quality evidence, invalidation and reasons to abstain.')}>Options checklist</button>
        </div>
        <div className="local-ai-pulse-context-row"><label className="local-ai-pulse-context-toggle"><input type="checkbox" checked={includeMarketPulse} onChange={event => setIncludeMarketPulse(event.target.checked)}/><span>Attach live Market Pulse data (indices, FII/DII, participant OI and index options)</span></label><select aria-label="Market Pulse index" value={pulseSymbol} onChange={event => setPulseSymbol(event.target.value)}><option value="NIFTY">NIFTY</option><option value="BANKNIFTY">BANK NIFTY</option></select></div>
        <form className="local-ai-chat-form" onSubmit={sendMessage}><input value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="Ask LogicGrid…" maxLength={2000} disabled={!modelInstalled}/><button className="primary-btn" disabled={busy || !prompt.trim() || !modelInstalled}><Send size={15}/></button></form>
      </section>
    </div>
    <section className="panel local-ai-options-intelligence">
      <div className="panel-heading"><div><h3><BrainCircuit size={15}/> NIFTY Options Intelligence</h3><p>Directional model + live contract quality gates · recommendation only</p></div><span className="side-pill neutral">{provider.toUpperCase()}</span></div>
      <div className="local-ai-options-intelligence-body">
        <div className="local-ai-options-intelligence-actions">
          <small>Uses the selected provider and timeframe ({scanInterval}). Yahoo mode returns NO TRADE when no supported live NSE option chain is available.</small>
          <button className="primary-btn" onClick={runOptionsIntelligence} disabled={optionsBusy}>{optionsBusy ? <RefreshCw size={14} className="spin"/> : <Activity size={14}/>} {optionsBusy ? 'Evaluating…' : 'Evaluate NIFTY options'}</button>
        </div>
        {optionsError && <div className="local-ai-error"><CircleAlert size={14}/>{optionsError}</div>}
        {optionRecommendation && <div className="local-ai-option-recommendation">
          <div className="local-ai-option-signal-head"><div><b>{optionRecommendation.signal || 'NO TRADE'}</b><small>{optionRecommendation.status || 'UNAVAILABLE'}</small></div><span className="side-pill neutral">{optionRecommendation.execution || 'RECOMMENDATION ONLY'}</span></div>
          <p>{optionRecommendation.reason || optionRecommendation.detail || 'No valid directional recommendation was returned.'}</p>
          {optionRecommendation.option && <div className="local-ai-option-contract">
            <div><small>CONTRACT</small><b>{optionRecommendation.option.strike} {optionRecommendation.option.type} · {optionRecommendation.option.expiry || 'Expiry unavailable'}</b></div>
            <div><small>INSTRUMENT</small><b>{optionRecommendation.option.instrument_key}</b></div>
            <div><small>ENTRY · ASK</small><b>{money(optionRecommendation.entry)}</b></div>
            <div><small>STOP LOSS</small><b>{money(optionRecommendation.stop_loss)}</b></div>
            <div><small>RISK / UNIT</small><b>{money(optionRecommendation.risk_per_unit)}</b></div>
            <div><small>QUOTE AGE</small><b>{optionRecommendation.option.quote_age_seconds == null ? '—' : Number(optionRecommendation.option.quote_age_seconds).toFixed(1) + 's'}</b></div>
          </div>}
          {optionRecommendation.targets?.length > 0 && <div className="local-ai-option-targets">{optionRecommendation.targets.map((target, index) => <div key={index}><small>TARGET {index + 1} · {index + 1}R</small><b>{money(target)}</b></div>)}</div>}
          {optionRecommendation.option && <div className="local-ai-option-sizing">
            <div className="local-ai-option-sizing-controls">
              <label>Capital for risk sizing (₹)<input type="number" min="1" step="1000" value={optionsCapital} onChange={event => setOptionsCapital(event.target.value)} placeholder="Enter your capital"/></label>
              <label>Current open options exposure (₹)<input type="number" min="0" step="1000" value={currentOptionsExposure} onChange={event => setCurrentOptionsExposure(event.target.value)} placeholder="Required if exposure cap is set"/></label>
              <button className="primary-btn" onClick={calculateOptionRiskSize} disabled={optionRiskBusy || !user || !optionsCapital}>{optionRiskBusy ? 'Calculating…' : 'Calculate risk-sized quantity'}</button>
            </div>
            <small>Uses the live Upstox contract lot size and your saved options risk policy. Enter existing exposure when you have an exposure cap. Calculation only; no order is placed.</small>
            {optionRiskError && <div className="local-ai-error"><CircleAlert size={13}/>{optionRiskError}</div>}
            {optionRisk && <div className="local-ai-option-risk-result">
              <div><small>QUANTITY</small><b>{optionRisk.quantity_units}</b></div>
              <div><small>LOTS</small><b>{optionRisk.lots} × {optionRisk.lot_size}</b></div>
              <div><small>MAX LOSS AT STOP</small><b>{money(optionRisk.max_loss_at_stop)}</b></div>
              <div><small>RISK BUDGET</small><b>{money(optionRisk.risk_budget)}</b></div>
              <div><small>POLICY RISK</small><b>{optionRisk.effective_risk_percent}%</b></div>
              <div><small>STATUS</small><b>{optionRisk.status}</b></div>
              {optionRisk.warnings?.map((warning, index) => <small className="local-ai-option-risk-warning" key={index}>{warning}</small>)}
            </div>}
          </div>}
          {optionRecommendation.model && <div className="local-ai-option-model"><b>Directional model scores (not calibrated probabilities)</b><span>Bullish {optionRecommendation.model.bullish_score == null ? '—' : (Number(optionRecommendation.model.bullish_score) * 100).toFixed(1) + '%'}</span><span>Bearish {optionRecommendation.model.bearish_score == null ? '—' : (Number(optionRecommendation.model.bearish_score) * 100).toFixed(1) + '%'}</span><span>Neutral {optionRecommendation.model.neutral_score == null ? '—' : (Number(optionRecommendation.model.neutral_score) * 100).toFixed(1) + '%'}</span></div>}
          {optionRecommendation.explanations?.length > 0 && <ul className="local-ai-option-explanations">{optionRecommendation.explanations.slice(0, 8).map((item, index) => <li key={index}>{item}</li>)}</ul>}
          {optionRecommendation.liquidity && <small className="local-ai-option-liquidity">Liquidity gate: {optionRecommendation.liquidity.eligible_contracts || 0} eligible · {optionRecommendation.liquidity.rejected_contracts || 0} rejected. Spread, quote age, displayed depth, OI and Greeks are checked.</small>}
        </div>}
        {!optionRecommendation && !optionsError && <div className="empty-state">No options recommendation loaded. Run the evaluator to request fresh provider data.</div>}
        <div className="local-ai-paper-signal-tracking">
          <div className="local-ai-paper-signal-heading"><b>Paper signal journal</b><span>Outcome tracking · no live orders</span></div>
          <div className="local-ai-paper-signal-actions">
            <button type="button" onClick={saveOptionPaperSignal} disabled={paperSignalBusy || !optionRecommendation?.option || !user}>Save fresh recommendation</button>
            <button type="button" onClick={evaluatePaperSignals} disabled={paperSignalBusy || !user || !paperSignals.some(item => item.outcome === 'PENDING' || item.premium_status === 'PENDING')}>Evaluate pending signals</button>
          </div>
          {paperSignalError && <div className="local-ai-error"><CircleAlert size={13}/>{paperSignalError}</div>}
          {paperSignalNotice && <small className="local-ai-paper-signal-notice">{paperSignalNotice}</small>}
          {paperSignalSummary && <div className="local-ai-paper-signal-counts"><span>Direction: {Object.entries(paperSignalSummary.outcome_counts).map(([key, value]) => key + ' ' + value).join(' · ')}</span><span>Premium: {Object.entries(paperSignalSummary.premium_counts).map(([key, value]) => key + ' ' + value).join(' · ')}</span></div>}
          {paperSignals.slice(0, 6).map(item => <div className="local-ai-paper-signal-row" key={item.id}>
            <div><b>{item.signal} {item.strike} · {item.expiry}</b><small>{item.provider.toUpperCase()} · {item.interval} · {new Date(item.created_at).toLocaleString()}</small></div>
            <div><span>{item.outcome}</span><small>Premium: {item.premium_status}{item.premium_return_percent == null ? '' : ' · ' + Number(item.premium_return_percent).toFixed(2) + '%'}</small></div>
          </div>)}
          {paperSignalSummary?.scope_note && <small className="local-ai-paper-signal-scope">{paperSignalSummary.scope_note}</small>}
        </div>
        <div className="local-ai-execution-lock"><ShieldCheck size={14}/><span>CE/PE/NO TRADE is research output only. No option order is submitted, and missing/stale quotes or incomplete Greeks must result in NO TRADE.</span></div>
      </div>
    </section>

    <div className="local-ai-safety"><ShieldCheck size={16}/><div><b>Execution safety lock is active</b><p>This build scans and explains real provider data but does not place broker orders. Upstox Analytics Tokens are read-only; live execution needs a separately authorized order credential, an order adapter, verified instrument mapping, exchange-compliant controls and end-to-end broker tests. No order has been placed.</p></div></div>
  </div>;
}
