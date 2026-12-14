import React, { useEffect, useMemo, useState } from 'react';

const API = import.meta.env.VITE_API_BASE || '';
const fmt = value => value == null ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const money = value => value == null ? '—' : '₹' + fmt(value);

export default function OptionsTerminal({ provider = 'upstox' }) {
  const [chain, setChain] = useState(null);
  const [recommendation, setRecommendation] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('chain');
  const [expiry, setExpiry] = useState('');
  const [training, setTraining] = useState(false);
  const [trainingResult, setTrainingResult] = useState(null);
  const [payoff, setPayoff] = useState(null);
  const [expiryData, setExpiryData] = useState(null);
  const [riskResult, setRiskResult] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [alertResults, setAlertResults] = useState([]);
  const [alertForm, setAlertForm] = useState({ alert_type: 'PRICE', operator: 'ABOVE', threshold: '', symbol: 'NIFTY', option_type: 'CE', strike: '' });
  const [riskForm, setRiskForm] = useState({ capital: '100000', risk_percent: '1', entry: '100', stop_loss: '75', lot_size: '25', daily_pnl: '0', max_daily_loss: '3000' });
  const [legs, setLegs] = useState([{ type: 'CE', side: 'BUY', strike: '26000', premium: '100', quantity: '1' }]);
  const [scenario, setScenario] = useState('26000');

  async function loadChain() {
    setLoading(true); setError(''); setChain(null); setRecommendation(null);
    try {
      const query = new URLSearchParams({ provider });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/chain/?${query}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Option-chain feed unavailable.');
      setChain(data);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }

  async function loadAI() {
    setLoading(true); setError(''); setRecommendation(null);
    try {
      const query = new URLSearchParams({ provider });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/ai/recommendation/?${query}`);
      const data = await response.json();
      setRecommendation(data);
      if (!response.ok) setError(data.reason || data.detail || 'AI recommendation unavailable.');
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }

  useEffect(() => { loadChain(); }, [provider]);

  async function trainModel() {
    setTraining(true); setTrainingResult(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/ai/train/?`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider, interval: '15min' }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Model training failed.');
      setTrainingResult(data.metrics);
    } catch (err) { setError(err.message); }
    finally { setTraining(false); }
  }

  async function loadExpiry() {
    setExpiryData(null); setError('');
    try { const query = new URLSearchParams({ provider }); if (expiry) query.set('expiry', expiry); const response = await fetch(`${API}/api/options/expiry/?${query}`); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Expiry analytics unavailable.'); setExpiryData(data); } catch (err) { setError(err.message); }
  }

  async function loadAlerts() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to create and manage personal smart alerts.'); return; }
    try { const response = await fetch(`${API}/api/options/alerts/`, { headers: { Authorization: `Token ${token}` } }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Unable to load alerts.'); setAlerts(data); } catch (err) { setError(err.message); }
  }

  async function createAlert(event) {
    event.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to create personal alerts.'); return; }
    try { const response = await fetch(`${API}/api/options/alerts/`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` }, body: JSON.stringify({ ...alertForm, provider, threshold: Number(alertForm.threshold), strike: alertForm.strike ? Number(alertForm.strike) : null }) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Unable to create alert.'); setAlertForm({...alertForm,threshold:'',strike:''}); await loadAlerts(); } catch (err) { setError(err.message); }
  }

  async function checkAlerts() {
    const token = localStorage.getItem('tradex_token');
    if (!token) return;
    try { const response = await fetch(`${API}/api/options/alerts/check/`, { method: 'POST', headers: { Authorization: `Token ${token}` } }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Alert check failed.'); setAlertResults(data.results || []); await loadAlerts(); } catch (err) { setError(err.message); }
  }

  async function deleteAlert(id) {
    const token = localStorage.getItem('tradex_token');
    try { const response = await fetch(`${API}/api/options/alerts/${id}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } }); if (!response.ok && response.status !== 204) throw new Error('Unable to delete alert.'); await loadAlerts(); } catch (err) { setError(err.message); }
  }

  async function calculateRisk() {
    setRiskResult(null); setError('');
    try { const response = await fetch(`${API}/api/options/risk/calculate/`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(Object.entries(riskForm).map(([key,value]) => [key, Number(value)]))) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Risk calculation failed.'); setRiskResult(data); } catch (err) { setError(err.message); }
  }

  async function calculatePayoff() {
    setPayoff(null); setError('');
    try {
      const center = Number(scenario);
      const response = await fetch(`${API}/api/options/strategy/payoff/`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ legs: legs.map(item => ({ ...item, strike: Number(item.strike), premium: Number(item.premium), quantity: Number(item.quantity) })), expiry_spots: [center * .95, center * .975, center, center * 1.025, center * 1.05] }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Payoff calculation failed.');
      setPayoff(data.scenarios);
    } catch (err) { setError(err.message); }
  }

  useEffect(() => {
    if (tab !== 'alerts') return undefined;
    loadAlerts();
    const timer = setInterval(checkAlerts, 30000);
    return () => clearInterval(timer);
  }, [tab, provider]);

  const rows = chain?.chain || [];
  const selected = useMemo(() => rows.find(row => row.strike === chain?.atm_strike) || rows[0], [rows, chain]);
  const active = provider === 'upstox' ? 'UPSTOX BROKER SNAPSHOT' : 'YAHOO FINANCE · OPTIONS UNAVAILABLE';

  return <div className="options-terminal">
    <div className="options-hero">
      <div><span className="options-eyebrow">TRADEX / DERIVATIVES</span><h2>NIFTY Options Terminal</h2><p>Broker-sourced option chain, Greeks, payoff analysis and explainable AI recommendations.</p></div>
      <div className="options-source"><i className={chain ? 'source-dot' : 'source-dot offline'}/><span>{active}</span><small>{chain ? `As of ${new Date(chain.retrieved_at).toLocaleTimeString('en-IN')}` : provider === 'yahoo' ? 'Unavailable on Yahoo' : 'Waiting for provider'}</small></div>
    </div>

    <div className="options-tabs">
      {['chain','greeks','strategy','expiry','risk','alerts','ai'].map(item => <button key={item} className={tab === item ? 'active' : ''} onClick={() => setTab(item)}>{item === 'ai' ? 'AI Assistant' : item === 'chain' ? 'Option Chain' : item === 'greeks' ? 'Greeks' : item === 'strategy' ? 'Strategy Builder' : item === 'expiry' ? 'Expiry & Volatility' : item === 'risk' ? 'Risk Manager' : item === 'alerts' ? 'Smart Alerts' : 'Risk Manager'}</button>)}
    </div>

    {error && <div className="options-error">{error}</div>}
    {loading && <div className="options-empty">Loading data from {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'}…</div>}

    {tab === 'chain' && <>
      <div className="options-toolbar">
        <label>Underlying <b>NIFTY 50</b></label>
        <label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="YYYY-MM-DD (blank = nearest)" /></label>
        <button onClick={loadChain}>Refresh chain</button>
      </div>
      {chain && <>
        <div className="options-kpis">
          <div><small>NIFTY SPOT</small><b>{fmt(chain.spot)}</b></div>
          <div><small>ATM STRIKE</small><b>{fmt(chain.atm_strike)}</b></div>
          <div><small>PUT/CALL RATIO</small><b>{fmt(chain.analytics?.pcr)}</b></div>
          <div><small>MAX PAIN</small><b>{fmt(chain.analytics?.max_pain)}</b></div>
          <div><small>EXPIRY</small><b>{chain.expiry}</b></div>
        </div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th colSpan="12">CALL OPTIONS</th><th className="strike-col">STRIKE</th><th colSpan="12">PUT OPTIONS</th></tr><tr><th>LTP</th><th>CHG</th><th>BID</th><th>ASK</th><th>VOL</th><th>OI</th><th>OI Δ</th><th>IV</th><th>DELTA</th><th>GAMMA</th><th>THETA</th><th>VEGA</th><th className="strike-col">PRICE</th><th>VEGA</th><th>THETA</th><th>GAMMA</th><th>DELTA</th><th>IV</th><th>OI</th><th>OI Δ</th><th>VOL</th><th>BID</th><th>ASK</th><th>CHG</th><th>LTP</th></tr></thead><tbody>{rows.map(row => <tr key={row.strike} className={row.strike === chain.atm_strike ? 'atm' : ''}><td>{fmt(row.call.ltp)}</td><td>{fmt(row.call.change)}</td><td>{fmt(row.call.bid)}</td><td>{fmt(row.call.ask)}</td><td>{fmt(row.call.volume)}</td><td>{fmt(row.call.oi)}</td><td>{fmt(row.call.change_oi)}</td><td>{fmt(row.call.iv)}</td><td>{fmt(row.call.delta)}</td><td>{fmt(row.call.gamma)}</td><td>{fmt(row.call.theta)}</td><td>{fmt(row.call.vega)}</td><td className="strike-col">{fmt(row.strike)}</td><td>{fmt(row.put.vega)}</td><td>{fmt(row.put.theta)}</td><td>{fmt(row.put.gamma)}</td><td>{fmt(row.put.delta)}</td><td>{fmt(row.put.iv)}</td><td>{fmt(row.put.oi)}</td><td>{fmt(row.put.change_oi)}</td><td>{fmt(row.put.volume)}</td><td>{fmt(row.put.bid)}</td><td>{fmt(row.put.ask)}</td><td>{fmt(row.put.change)}</td><td>{fmt(row.put.ltp)}</td></tr>)}</tbody></table></div>
        <p className="options-footnote">Highest call OI: {fmt(chain.analytics?.highest_call_oi_strike)} · Highest put OI: {fmt(chain.analytics?.highest_put_oi_strike)}. Data is shown only when the selected provider returns it.</p>
      </>}
      {!chain && !loading && <div className="options-empty">No option-chain data is available from this provider. Yahoo Finance does not provide this supported NIFTY chain integration.</div>}
    </>}

    {tab === 'greeks' && <>
      <div className="options-kpis">
        <div><small>ATM CALL DELTA</small><b>{fmt(selected?.call?.delta)}</b></div><div><small>ATM CALL GAMMA</small><b>{fmt(selected?.call?.gamma)}</b></div><div><small>ATM CALL THETA</small><b>{fmt(selected?.call?.theta)}</b></div><div><small>ATM CALL VEGA</small><b>{fmt(selected?.call?.vega)}</b></div><div><small>ATM CALL IV</small><b>{fmt(selected?.call?.iv)}</b></div>
      </div>
      <div className="options-empty">Greeks displayed above are broker-returned Upstox values for the ATM call. If unavailable, TradeX leaves the field blank rather than inventing it. The API also exposes Black–Scholes–Merton calculations with explicit assumptions at /api/options/greeks/.</div>
    </>}

    {tab === 'strategy' && <>
      {legs.map((leg,index) => <div className="options-toolbar strategy-inputs" key={index}>
        <label>Leg {index+1} <select value={leg.type} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,type:e.target.value}:item))}><option>CE</option><option>PE</option></select></label>
        <label>Side <select value={leg.side} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,side:e.target.value}:item))}><option>BUY</option><option>SELL</option></select></label>
        <label>Strike <input type="number" value={leg.strike} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,strike:e.target.value}:item))}/></label>
        <label>Premium <input type="number" value={leg.premium} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,premium:e.target.value}:item))}/></label>
        <label>Qty <input type="number" min="1" value={leg.quantity} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,quantity:e.target.value}:item))}/></label>
        {legs.length>1 && <button onClick={()=>setLegs(legs.filter((_,i)=>i!==index))}>Remove leg</button>}
      </div>)}
      <div className="options-toolbar"><label>Expiry spot center <input type="number" value={scenario} onChange={e => setScenario(e.target.value)}/></label><button onClick={()=>setLegs([...legs,{type:'PE',side:'BUY',strike:'25800',premium:'100',quantity:'1'}])} disabled={legs.length>=8}>Add option leg</button><button onClick={calculatePayoff}>Calculate payoff</button></div>
      <div className="options-empty">Payoff uses the premium and quantity you enter. Use broker quotes to fill these values; this calculator does not assume a lot size or margin requirement.</div>
      {payoff && <div className="options-kpis">{payoff.map(point => <div key={point.spot}><small>EXPIRY SPOT {fmt(point.spot)}</small><b className={point.pnl >= 0 ? 'positive' : 'negative'}>{money(point.pnl)}</b></div>)}</div>}
    </>}

    {tab === 'expiry' && <>
      <div className="options-toolbar"><label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="YYYY-MM-DD (blank = nearest)" /></label><button onClick={loadExpiry}>Load expiry analytics</button></div>
      {expiryData ? <div className="options-kpis"><div><small>DAYS TO EXPIRY</small><b>{expiryData.days_to_expiry}</b></div><div><small>ATM IV</small><b>{expiryData.atm_iv_annualized == null ? '—' : (expiryData.atm_iv_annualized*100).toFixed(2)+'%'}</b></div><div><small>EXPECTED MOVE</small><b>{expiryData.expected_move_points == null ? '—' : fmt(expiryData.expected_move_points)+' pts'}</b></div><div><small>HISTORICAL VOL</small><b>{expiryData.historical_volatility_annualized == null ? '—' : (expiryData.historical_volatility_annualized*100).toFixed(2)+'%'}</b></div><div><small>IV RANK / PERCENTILE</small><b>Unavailable</b></div></div> : <div className="options-empty">IV Rank and IV Percentile require a retained historical IV series. TradeX will not estimate them from one snapshot.</div>}
    </>}

    {tab === 'risk' && <>
      <div className="options-toolbar strategy-inputs">
        {Object.entries(riskForm).map(([key,value]) => <label key={key}>{key.replaceAll('_',' ')}<input type="number" value={value} onChange={e => setRiskForm({...riskForm,[key]:e.target.value})}/></label>)}
        <button onClick={calculateRisk}>Calculate position risk</button>
      </div>
      {riskResult && <><div className="options-kpis"><div><small>RISK BUDGET</small><b>{money(riskResult.risk_budget)}</b></div><div><small>QUANTITY</small><b>{fmt(riskResult.quantity_units)}</b></div><div><small>LOTS</small><b>{fmt(riskResult.lots)}</b></div><div><small>LOSS AT STOP</small><b>{money(riskResult.max_loss_at_stop)}</b></div><div><small>STATUS</small><b>{riskResult.status}</b></div></div>{riskResult.warnings.map((warning,index)=><div className="options-error" key={index}>{warning}</div>)}</>}
    </>}

    {tab === 'alerts' && <>
      <form className="options-toolbar strategy-inputs" onSubmit={createAlert}>
        <label>Alert type <select value={alertForm.alert_type} onChange={e=>setAlertForm({...alertForm,alert_type:e.target.value})}><option value="PRICE">Underlying price</option><option value="OPTION_PREMIUM">Option premium</option><option value="PCR">PCR</option><option value="OI">Open interest</option><option value="IV">Implied volatility</option></select></label>
        <label>Condition <select value={alertForm.operator} onChange={e=>setAlertForm({...alertForm,operator:e.target.value})}><option value="ABOVE">Above</option><option value="BELOW">Below</option></select></label>
        <label>Threshold <input required type="number" step="any" value={alertForm.threshold} onChange={e=>setAlertForm({...alertForm,threshold:e.target.value})}/></label>
        {alertForm.alert_type !== 'PCR' && <label>Underlying <input value={alertForm.symbol} onChange={e=>setAlertForm({...alertForm,symbol:e.target.value.toUpperCase()})}/></label>}
        {['OPTION_PREMIUM','OI','IV'].includes(alertForm.alert_type) && <><label>Option <select value={alertForm.option_type} onChange={e=>setAlertForm({...alertForm,option_type:e.target.value})}><option>CE</option><option>PE</option></select></label><label>Strike <input required type="number" value={alertForm.strike} onChange={e=>setAlertForm({...alertForm,strike:e.target.value})}/></label></>}
        <button type="submit">Create alert</button><button type="button" onClick={checkAlerts}>Check now</button>
      </form>
      <div className="options-empty">Alerts are account-scoped and one-shot. Active alerts are checked while this workspace is open; the app polls every 30 seconds. Option-chain alerts require Upstox.</div>
      {alertResults.filter(item=>item.triggered).map(item=><div className="options-error" key={item.id}>ALERT TRIGGERED · {item.symbol} · {item.alert_type} = {fmt(item.value)}</div>)}
      {alerts.length ? alerts.map(alert=><div className="options-toolbar" key={alert.id}><b>{alert.symbol} · {alert.alert_type}</b><span>{alert.operator} {alert.threshold}</span><span>{alert.is_active ? 'ACTIVE' : alert.triggered_at ? 'TRIGGERED' : 'PAUSED'}</span><button onClick={()=>deleteAlert(alert.id)}>Delete</button></div>) : <div className="options-empty">No saved alerts. Sign in to create your first alert.</div>}
    </>}

    {tab === 'ai' && <>
      <div className="ai-options-actions"><button onClick={trainModel} disabled={training}>{training ? 'Training model…' : 'Train / refresh XGBoost model'}</button><button onClick={loadAI}>Generate recommendation</button></div>
      <div className="options-empty">Training uses historical NIFTY candles from the selected provider, with chronological 70/10/20 train/validation/holdout partitions. Holdout metrics are reported separately; model scores are not calibrated probabilities. SHAP explanations are included when the optional SHAP dependency is installed.</div>
      {trainingResult && <div className="options-kpis"><div><small>HOLDOUT ACCURACY</small><b>{(trainingResult.accuracy*100).toFixed(1)}%</b></div><div><small>BALANCED ACCURACY</small><b>{(trainingResult.balanced_accuracy*100).toFixed(1)}%</b></div><div><small>LOG LOSS</small><b>{fmt(trainingResult.log_loss)}</b></div><div><small>HOLDOUT ROWS</small><b>{trainingResult.untouched_holdout_rows}</b></div></div>}
      {recommendation && <div className="ai-recommendation"><div className="ai-recommendation-head"><span>MODEL OUTPUT</span><b className={recommendation.signal === 'CE' ? 'positive' : recommendation.signal === 'PE' ? 'negative' : ''}>{recommendation.signal}</b><small>{recommendation.status}</small></div><p>{recommendation.reason}</p>{recommendation.option && <div className="options-kpis"><div><small>CONTRACT</small><b>{recommendation.option.strike} {recommendation.option.type}</b></div><div><small>ENTRY</small><b>{money(recommendation.entry)}</b></div><div><small>STOP LOSS</small><b>{money(recommendation.stop_loss)}</b></div>{recommendation.targets.map((target,index)=><div key={target}><small>TARGET {index+1}</small><b>{money(target)}</b></div>)}</div>}<ul>{(recommendation.explanations || []).map((line,index)=><li key={index}>{line}</li>)}</ul><small>Execution: recommendation only. No order is sent to Upstox.</small></div>}
    </>}
  </div>;
}
