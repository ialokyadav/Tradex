import React, { useCallback, useEffect, useState } from 'react';
import { Activity, BrainCircuit, CheckCircle2, Clock3, RefreshCw, ShieldCheck } from 'lucide-react';

function prettyModelType(value) {
  return value === 'nifty_direction' ? 'NIFTY direction classifier'
    : value === 'nifty_option_premium' ? 'NIFTY option-premium regressor'
    : String(value || 'Unknown model').replaceAll('_', ' ');
}

function displayDate(value) {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

function metricSummary(model) {
  const metrics = model.metrics || {};
  if (model.model_type === 'nifty_direction') {
    return [
      ['Balanced accuracy', metrics.balanced_accuracy],
      ['Log loss', metrics.log_loss],
      ['Holdout rows', metrics.untouched_holdout_rows],
    ].filter(([, value]) => value !== undefined && value !== null);
  }
  return [
    ['Holdout MAE', metrics.mae_return],
    ['Directional accuracy', metrics.directional_accuracy_percent],
    ['Holdout rows', metrics.untouched_holdout_rows],
  ].filter(([, value]) => value !== undefined && value !== null);
}

export default function AIModelRegistry({ apiBase = '', provider = 'upstox', user, onLogin }) {
  const [models, setModels] = useState([]);
  const [activeVersions, setActiveVersions] = useState({});
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const request = useCallback(async (path, options = {}) => {
    const token = localStorage.getItem('tradex_token');
    const response = await fetch(apiBase + path, {
      ...options,
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(token ? { Authorization: 'Token ' + token } : {}),
        ...(options.headers || {}),
      },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || 'TradeX model service is unavailable.');
    return data;
  }, [apiBase]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [registry, drift] = await Promise.all([
        request('/api/options/ai/models/'),
        request('/api/options/ai/models/drift/'),
      ]);
      setModels(Array.isArray(registry.models) ? registry.models : []);
      setActiveVersions(registry.active_versions || {});
      setReports(Array.isArray(drift.reports) ? drift.reports : []);
    } catch (err) {
      setError(err.message || 'Unable to load model registry.');
    } finally {
      setLoading(false);
    }
  }, [request]);

  useEffect(() => { refresh(); }, [refresh]);

  async function activate(model) {
    if (!user || !localStorage.getItem('tradex_token')) {
      onLogin?.();
      return;
    }
    setWorking(model.version);
    setError('');
    setNotice('');
    try {
      await request('/api/options/ai/models/', {
        method: 'POST',
        body: JSON.stringify({ model_type: model.model_type, version: model.version }),
      });
      setNotice('Model version activated. New forecasts will use this version when provider and timeframe match.');
      await refresh();
    } catch (err) {
      setError(err.message || 'Unable to activate model version.');
    } finally {
      setWorking('');
    }
  }

  async function runDriftCheck() {
    if (!user || !localStorage.getItem('tradex_token')) {
      onLogin?.();
      return;
    }
    setWorking('drift');
    setError('');
    setNotice('');
    try {
      const data = await request('/api/options/ai/models/drift/', {
        method: 'POST',
        body: JSON.stringify({ provider }),
      });
      const detected = (data.reports || []).filter(item => item.status === 'DRIFT_DETECTED').length;
      setNotice((data.reports || []).length
        ? 'Drift check completed: ' + detected + ' model(s) flagged for review. No model was retrained or deactivated.'
        : 'No active models matched this provider. No synthetic data was used.');
      await refresh();
    } catch (err) {
      setError(err.message || 'Unable to run drift check.');
    } finally {
      setWorking('');
    }
  }

  return <div className="ai-model-registry">
    <div className="section-row">
      <div className="section-caption"><span className="section-number">AI</span><div><h2>Model registry & drift</h2><p>Versioned local artifacts · {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'} source scope</p></div></div>
      <div className="ai-model-actions">
        <button className="control-btn" onClick={refresh} disabled={loading}><RefreshCw size={14}/> Refresh</button>
        <button className="primary-btn" onClick={runDriftCheck} disabled={working === 'drift'}><Activity size={14}/>{working === 'drift' ? 'Checking…' : 'Run drift check'}</button>
      </div>
    </div>
    <div className="data-notice connected"><span><ShieldCheck size={13}/> LOCAL MODEL GOVERNANCE</span>New training runs become candidates when an active version already exists. Activation is explicit. Drift checks use new real observations and never retrain, deactivate or place orders.</div>
    {error && <div className="ai-model-message error">{error}</div>}
    {notice && <div className="ai-model-message">{notice}</div>}
    {loading ? <section className="panel provider-empty"><div className="empty-state">Loading local model registry…</div></section> : <>
      <div className="ai-model-summary">
        <div className="panel"><span>Registered versions</span><strong>{models.length}</strong></div>
        <div className="panel"><span>Active versions</span><strong>{Object.keys(activeVersions).length}</strong></div>
        <div className="panel"><span>Drift reports</span><strong>{reports.length}</strong></div>
      </div>
      <div className="ai-model-list">
        {models.map(model => {
          const active = model.status === 'ACTIVE';
          const metrics = metricSummary(model);
          return <section className="panel ai-model-card" key={model.model_type + ':' + model.version}>
            <div className="ai-model-card-head">
              <div><h3><BrainCircuit size={16}/>{prettyModelType(model.model_type)}</h3><p>{model.provider?.toUpperCase()} {model.interval ? '· ' + model.interval : '· option-chain archive'} · Version {model.version}</p></div>
              <span className={'ai-model-status ' + String(model.status || '').toLowerCase()}>{model.status}</span>
            </div>
            <div className="ai-model-meta"><span><Clock3 size={12}/> Trained {displayDate(model.trained_at)}</span><span>SHA-256 {String(model.sha256 || '').slice(0, 12) || 'not recorded'}…</span></div>
            <div className="ai-model-metrics">{metrics.length ? metrics.map(([label, value]) => <div key={label}><small>{label}</small><b>{typeof value === 'number' ? value.toFixed(4) : value}</b></div>) : <span>Holdout metrics unavailable.</span>}</div>
            {model.latest_drift && <div className="ai-model-drift"><b>Latest drift check: {model.latest_drift.status}</b><span>{displayDate(model.latest_drift.checked_at)}</span>{model.latest_drift.reasons?.length > 0 && <small>{model.latest_drift.reasons.join(', ')}</small>}</div>}
            {!active && <button className="secondary-btn" onClick={() => activate(model)} disabled={Boolean(working)}>{working === model.version ? 'Activating…' : model.status === 'SUPERSEDED' ? 'Reactivate version' : 'Activate candidate'}</button>}
            {active && <div className="ai-model-active"><CheckCircle2 size={14}/> Active for {model.provider}{model.interval ? ' / ' + model.interval : ''}</div>}
          </section>;
        })}
        {!models.length && <section className="panel provider-empty"><div className="empty-state"><b>No registered model artifacts yet</b><p>Train using real provider data. The first registered version becomes active; later versions require explicit activation.</p></div></section>}
      </div>
      <section className="panel ai-drift-history">
        <div className="panel-heading"><div><h3>Drift history</h3><p>New-data performance checks only</p></div></div>
        {reports.length ? reports.slice(0, 20).map((report, index) => <div className="ai-drift-row" key={report.version + ':' + report.checked_at + ':' + index}><span className={'ai-model-status ' + String(report.status || '').toLowerCase()}>{report.status}</span><b>{prettyModelType(report.model_type)}</b><span>{report.provider?.toUpperCase()} · {report.version}</span><time>{displayDate(report.checked_at)}</time></div>) : <div className="empty-state">No drift reports recorded. Run a check after enough new real observations are available.</div>}
      </section>
    </>}
  </div>;
}
