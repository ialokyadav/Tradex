import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useMarketData } from '../market/MarketDataContext';
import { overlayQuoteWithLiveTick } from '../market/marketDataUtils.js';
import { MARKET_WIDGET_REFRESH_OPTIONS, getMarketWidgetFreshness, normalizeMarketWidgetRefreshInterval } from '../market/marketWidgetRefreshPolicy.js';

const API = import.meta.env.VITE_API_BASE || '';
const CONTRACT_MASTER_REFRESH_OPTIONS = [0, 3600, 21600, 43200, 86400];
const BROKER_MARGIN_REFRESH_OPTIONS = [0, 300, 900];
const normalizeBrokerMarginRefreshInterval = value => BROKER_MARGIN_REFRESH_OPTIONS.includes(Number(value)) ? Number(value) : 300;
const brokerMarginRefreshLabel = seconds => seconds === 0 ? 'Off' : seconds === 300 ? '5 minutes' : '15 minutes';
const normalizeContractMasterRefreshInterval = value => {
  const parsed = Number(value);
  return CONTRACT_MASTER_REFRESH_OPTIONS.includes(parsed) ? parsed : 21600;
};
const contractRefreshLabel = seconds => seconds === 0 ? 'Off' : seconds === 3600 ? '1 hour' : seconds === 21600 ? '6 hours' : seconds === 43200 ? '12 hours' : '24 hours';
const fmt = value => value == null ? '—' : Number(value).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const money = value => value == null ? '—' : '₹' + fmt(value);
const premiumAttributionLabel = item => {
  const explanation = item && item.explainability;
  if (!explanation || !explanation.available) return explanation?.reason || 'Not available';
  return (explanation.feature_attributions || [])
    .slice(0, 3)
    .map(feature => {
      const sign = feature.contribution >= 0 ? '+' : '';
      return feature.feature + ' ' + sign + fmt(feature.contribution);
    })
    .join(' · ');
};

export default function OptionsTerminal({ provider = 'upstox' }) {
  const { ticks: liveTicks, status: liveFeedStatus } = useMarketData();
  const [chain, setChain] = useState(null);
  const [chainRefreshSeconds, setChainRefreshSeconds] = useState(() => {
    try { return normalizeMarketWidgetRefreshInterval(localStorage.getItem('tradex_options_chain_refresh_seconds'), provider); }
    catch { return normalizeMarketWidgetRefreshInterval(null, provider); }
  });
  const [chainUpdatedAt, setChainUpdatedAt] = useState(null);
  const [chainFreshnessNow, setChainFreshnessNow] = useState(Date.now());
  const [chainRefreshError, setChainRefreshError] = useState('');
  const [chainRefreshing, setChainRefreshing] = useState(false);
  const chainRefreshInFlightRef = useRef(false);
  const [scannerData, setScannerData] = useState(null);
  const [scannerLoading, setScannerLoading] = useState(false);
  const [scannerRefreshSeconds, setScannerRefreshSeconds] = useState(() => {
    try { return normalizeMarketWidgetRefreshInterval(localStorage.getItem('tradex_options_scanner_refresh_seconds'), provider); }
    catch { return normalizeMarketWidgetRefreshInterval(null, provider); }
  });
  const [scannerUpdatedAt, setScannerUpdatedAt] = useState(null);
  const [scannerFreshnessNow, setScannerFreshnessNow] = useState(Date.now());
  const [scannerRefreshError, setScannerRefreshError] = useState('');
  const [scannerRefreshing, setScannerRefreshing] = useState(false);
  const scannerRefreshInFlightRef = useRef(false);
  const [scannerType, setScannerType] = useState('all');
  const [scannerMinOi, setScannerMinOi] = useState('0');
  const [scannerMinVolume, setScannerMinVolume] = useState('0');
  const [scannerMaxSpread, setScannerMaxSpread] = useState('5');
  const [scannerMaxAtmDistance, setScannerMaxAtmDistance] = useState('1.5');
  const [scannerMinIv, setScannerMinIv] = useState('20');
  const [scannerMaxIv, setScannerMaxIv] = useState('15');
  const [scannerMinVolumeOiRatio, setScannerMinVolumeOiRatio] = useState('0.5');
  const [scannerMinScore, setScannerMinScore] = useState('0');
  const [scannerActivityWeight, setScannerActivityWeight] = useState('12');
  const [scannerOiWeight, setScannerOiWeight] = useState('0.5');
  const [scannerIvBonus, setScannerIvBonus] = useState('10');
  const [savedScans, setSavedScans] = useState([]);
  const [savedScanName, setSavedScanName] = useState('');
  const [savedScanLoading, setSavedScanLoading] = useState(false);
  const [contracts, setContracts] = useState(null);
  const [contractsLoading, setContractsLoading] = useState(false);
  const [contractsRefreshSeconds, setContractsRefreshSeconds] = useState(() => {
    try { return normalizeContractMasterRefreshInterval(localStorage.getItem('tradex_options_contracts_refresh_seconds')); }
    catch { return 21600; }
  });
  const [contractsUpdatedAt, setContractsUpdatedAt] = useState(null);
  const [contractsFreshnessNow, setContractsFreshnessNow] = useState(Date.now());
  const [contractsRefreshError, setContractsRefreshError] = useState('');
  const [contractsRefreshing, setContractsRefreshing] = useState(false);
  const contractsRefreshInFlightRef = useRef(false);
  const [chainWindow, setChainWindow] = useState('all');
  const [historyData, setHistoryData] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyRefreshSeconds, setHistoryRefreshSeconds] = useState(() => {
    try {
      const saved = localStorage.getItem('tradex_options_history_refresh_seconds');
      return saved == null ? 300 : normalizeMarketWidgetRefreshInterval(saved, provider);
    } catch { return 300; }
  });
  const [historyCheckedAt, setHistoryCheckedAt] = useState(null);
  const [historyFreshnessNow, setHistoryFreshnessNow] = useState(Date.now());
  const [historyRefreshError, setHistoryRefreshError] = useState('');
  const [historyRefreshing, setHistoryRefreshing] = useState(false);
  const historyRefreshInFlightRef = useRef(false);
  const [historyFilter, setHistoryFilter] = useState({ strike: '', option_type: 'CE' });
  const [chargeResult, setChargeResult] = useState(null);
  const [marginProduct, setMarginProduct] = useState('I');
  const [marginContracts, setMarginContracts] = useState([]);
  const [marginContractsLoading, setMarginContractsLoading] = useState(false);
  const [marginContractSearch, setMarginContractSearch] = useState('');
  const [marginLegs, setMarginLegs] = useState([{ instrument_key: '', quantity: '', transaction_type: 'BUY', price: '' }]);
  const [marginEstimate, setMarginEstimate] = useState(null);
  const [marginEstimateLoading, setMarginEstimateLoading] = useState(false);
  const [brokerPortfolioMargin, setBrokerPortfolioMargin] = useState(null);
  const [brokerPortfolioMarginLoading, setBrokerPortfolioMarginLoading] = useState(false);
  const [brokerPortfolioMarginRefreshSeconds, setBrokerPortfolioMarginRefreshSeconds] = useState(() => {
    try {
      const saved = localStorage.getItem('tradex_options_broker_margin_refresh_seconds');
      return saved == null ? 300 : normalizeBrokerMarginRefreshInterval(saved);
    } catch { return 300; }
  });
  const [brokerPortfolioMarginCheckedAt, setBrokerPortfolioMarginCheckedAt] = useState(null);
  const [brokerPortfolioMarginFreshnessNow, setBrokerPortfolioMarginFreshnessNow] = useState(Date.now());
  const [brokerPortfolioMarginRefreshError, setBrokerPortfolioMarginRefreshError] = useState('');
  const brokerPortfolioMarginInFlightRef = useRef(false);
  const [brokerFundsSnapshot, setBrokerFundsSnapshot] = useState(null);
  const [brokerFundsLoading, setBrokerFundsLoading] = useState(false);
  const [brokerFundsCheckedAt, setBrokerFundsCheckedAt] = useState(null);
  const [brokerFundsFreshnessNow, setBrokerFundsFreshnessNow] = useState(Date.now());
  const [brokerFundsRefreshError, setBrokerFundsRefreshError] = useState('');
  const brokerFundsInFlightRef = useRef(false);
  const [brokerTradeHistory, setBrokerTradeHistory] = useState(null);
  const [brokerTradeHistoryLoading, setBrokerTradeHistoryLoading] = useState(false);
  const [brokerTradeHistoryError, setBrokerTradeHistoryError] = useState('');
  const [brokerTradeStartDate, setBrokerTradeStartDate] = useState(() => {
    const now = new Date();
    return `${now.getFullYear() - (now.getMonth() < 3 ? 1 : 0)}-04-01`;
  });
  const [brokerTradeEndDate, setBrokerTradeEndDate] = useState(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  });
  const [brokerTradeSegment, setBrokerTradeSegment] = useState('FO');
  const [brokerTradePage, setBrokerTradePage] = useState(1);
  const [brokerTradePageSize, setBrokerTradePageSize] = useState(100);
  const [localBrokerFills, setLocalBrokerFills] = useState(null);
  const [localBrokerFillsLoading, setLocalBrokerFillsLoading] = useState(false);
  const [brokerFillsImporting, setBrokerFillsImporting] = useState(false);
  const [brokerFillsLinking, setBrokerFillsLinking] = useState(false);
  const [brokerFillsMessage, setBrokerFillsMessage] = useState('');
  const [brokerFillsError, setBrokerFillsError] = useState('');
  const [selectedBrokerFillIds, setSelectedBrokerFillIds] = useState([]);
  const [brokerFillJournalTradeId, setBrokerFillJournalTradeId] = useState('');
  const [brokerFillLinkRole, setBrokerFillLinkRole] = useState('ENTRY');
  const [brokerChargeSegment, setBrokerChargeSegment] = useState('FO');
  const [brokerTradeCharges, setBrokerTradeCharges] = useState(null);
  const [brokerTradeChargesLoading, setBrokerTradeChargesLoading] = useState(false);
  const [brokerTradeChargesError, setBrokerTradeChargesError] = useState('');
  const [chargeSchedule, setChargeSchedule] = useState({ brokerage_per_order: '0', exchange_transaction_percent: '0', stt_percent: '0', gst_percent: '0', sebi_per_crore: '0', stamp_duty_percent: '0' });
  const [greeksSurface, setGreeksSurface] = useState(null);
  const [strategyPresets, setStrategyPresets] = useState([]);
  const [selectedPreset, setSelectedPreset] = useState('');
  const [comparisonPreset, setComparisonPreset] = useState('bull_call_spread');
  const [strategyComparison, setStrategyComparison] = useState(null);
  const [recommendation, setRecommendation] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('chain');
  const [expiry, setExpiry] = useState('');
  const chainQueryRef = useRef({ provider, expiry });
  chainQueryRef.current = { provider, expiry };
  const historyQueryRef = useRef({ provider, expiry: '', historyFilter: { strike: '', option_type: 'CE' } });
  historyQueryRef.current = { provider, expiry, historyFilter };
  const contractsQueryRef = useRef({ provider, expiry });
  contractsQueryRef.current = { provider, expiry };
  const [training, setTraining] = useState(false);
  const [trainingResult, setTrainingResult] = useState(null);
  const [premiumTraining, setPremiumTraining] = useState(false);
  const [premiumTrainingResult, setPremiumTrainingResult] = useState(null);
  const [premiumForecast, setPremiumForecast] = useState(null);
  const [premiumForecastLoading, setPremiumForecastLoading] = useState(false);
  const [payoff, setPayoff] = useState(null);
  const [payoffRisk, setPayoffRisk] = useState(null);
  const [calendarSpreadForm, setCalendarSpreadForm] = useState({
    target_date: '', spot: '', risk_free_rate_percent: '7', charges: '0',
    near_expiry: '', near_option_type: 'CE', near_side: 'SELL', near_strike: '', near_entry_premium: '', near_quantity: '1', near_iv_percent: '',
    far_expiry: '', far_option_type: 'CE', far_side: 'BUY', far_strike: '', far_entry_premium: '', far_quantity: '1', far_iv_percent: '',
  });
  const [calendarSpreadResult, setCalendarSpreadResult] = useState(null);
  const [calendarSpreadLoading, setCalendarSpreadLoading] = useState(false);
  const [expiryData, setExpiryData] = useState(null);
  const [expiryRefreshSeconds, setExpiryRefreshSeconds] = useState(() => {
    try { return normalizeMarketWidgetRefreshInterval(localStorage.getItem('tradex_options_expiry_refresh_seconds'), provider); }
    catch { return normalizeMarketWidgetRefreshInterval(null, provider); }
  });
  const [expiryUpdatedAt, setExpiryUpdatedAt] = useState(null);
  const [expiryFreshnessNow, setExpiryFreshnessNow] = useState(Date.now());
  const [expiryRefreshError, setExpiryRefreshError] = useState('');
  const [expiryRefreshing, setExpiryRefreshing] = useState(false);
  const [expiryLoading, setExpiryLoading] = useState(false);
  const expiryRefreshInFlightRef = useRef(false);
  const [riskResult, setRiskResult] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [alertEvents, setAlertEvents] = useState([]);
  const [journalData, setJournalData] = useState(null);
  const [journalForm, setJournalForm] = useState({ underlying: 'NIFTY', expiry: '', strike: '', option_type: 'CE', side: 'BUY', quantity: '1', entry_premium: '', charges: '0', strategy_id: '', setup: '', entry_notes: '', tags: '', paper_signal_id: '' });
  const [journalReviewDrafts, setJournalReviewDrafts] = useState({});
  const [journalEvidenceFiles, setJournalEvidenceFiles] = useState({});
  const [journalEvidenceBusy, setJournalEvidenceBusy] = useState({});
  const [exitPremiums, setExitPremiums] = useState({});
  const [brokerPortfolio, setBrokerPortfolio] = useState(null);
  const [brokerPortfolioLoading, setBrokerPortfolioLoading] = useState(false);
  const [brokerPortfolioGreeks, setBrokerPortfolioGreeks] = useState(null);
  const [brokerHoldingsRisk, setBrokerHoldingsRisk] = useState(null);
  const [brokerAggregateRisk, setBrokerAggregateRisk] = useState(null);
  const [brokerAggregateRiskLoading, setBrokerAggregateRiskLoading] = useState(false);
  const [portfolioRiskRefreshSeconds, setPortfolioRiskRefreshSeconds] = useState(() => {
    try {
      const saved = localStorage.getItem('tradex_portfolio_risk_refresh_seconds');
      const parsed = saved == null ? 300 : Number(saved);
      return [0, 60, 300, 900].includes(parsed) ? parsed : 300;
    } catch { return 300; }
  });
  const [portfolioRiskCheckedAt, setPortfolioRiskCheckedAt] = useState(null);
  const [portfolioRiskFreshnessNow, setPortfolioRiskFreshnessNow] = useState(Date.now());
  const [portfolioRiskRefreshError, setPortfolioRiskRefreshError] = useState('');
  const [portfolioRiskRefreshing, setPortfolioRiskRefreshing] = useState(false);
  const portfolioRiskRefreshInFlightRef = useRef(false);
  const portfolioRiskProviderRef = useRef(provider);
  portfolioRiskProviderRef.current = provider;
  const [brokerHoldingsRiskLoading, setBrokerHoldingsRiskLoading] = useState(false);
  const [brokerPortfolioGreeksLoading, setBrokerPortfolioGreeksLoading] = useState(false);
  const [brokerPortfolioStress, setBrokerPortfolioStress] = useState(null);
  const [brokerPortfolioStressLoading, setBrokerPortfolioStressLoading] = useState(false);
  const [portfolioPositions, setPortfolioPositions] = useState([{ spot: '', strike: '', days: '', iv: '', mark_premium: '', type: 'CE', side: 'BUY', quantity: '1', contract_multiplier: '1' }]);
  const [portfolioResult, setPortfolioResult] = useState(null);
  const [portfolioStress, setPortfolioStress] = useState(null);
  const [correlationSymbols, setCorrelationSymbols] = useState('NIFTY 50, RELIANCE, TCS, HDFCBANK, ICICIBANK');
  const [correlationWeights, setCorrelationWeights] = useState('40, 25, 15, 10, 10');
  const [portfolioCorrelation, setPortfolioCorrelation] = useState(null);
  const [correlationLoading, setCorrelationLoading] = useState(false);
  const [alertResults, setAlertResults] = useState([]);
  const [paperSignals, setPaperSignals] = useState([]);
  const [paperStats, setPaperStats] = useState({});
  const [paperPremiumStats, setPaperPremiumStats] = useState({});
  const [paperHorizon, setPaperHorizon] = useState('8');
  const [paperSaving, setPaperSaving] = useState(false);
  const [paperEvaluating, setPaperEvaluating] = useState(false);
  const [paperEvaluationResults, setPaperEvaluationResults] = useState([]);
  const [alertForm, setAlertForm] = useState({ alert_type: 'PRICE', operator: 'ABOVE', threshold: '', symbol: 'NIFTY', option_type: 'CE', strike: '', email_on_trigger: false, smc_event: 'BOS', smc_bias: 'ANY', interval: '15min' });
  const [riskForm, setRiskForm] = useState({ side: 'BUY', capital: '100000', risk_percent: '1', entry: '100', stop_loss: '75', lot_size: '25' });
  const [riskPolicy, setRiskPolicy] = useState({ risk_percent: '1', default_lot_size: '25', max_daily_loss: '', max_weekly_loss: '', max_trades_per_day: '', cooldown_minutes: '0', max_exposure: '', kill_switch_enabled: false });
  const [riskContext, setRiskContext] = useState(null);
  const [riskPolicySaving, setRiskPolicySaving] = useState(false);
  const [riskPresets, setRiskPresets] = useState([]);
  const [riskPresetName, setRiskPresetName] = useState('');
  const [editingRiskPreset, setEditingRiskPreset] = useState(null);
  const [riskPresetsLoading, setRiskPresetsLoading] = useState(false);
  const [riskPresetSaving, setRiskPresetSaving] = useState(false);
  const [strategyRiskBudgets, setStrategyRiskBudgets] = useState([]);
  const [strategyBudgetForm, setStrategyBudgetForm] = useState({ strategy_id: 'long_call', risk_percent: '1', max_daily_loss: '', max_open_trades: '', enabled: true });
  const [editingStrategyBudget, setEditingStrategyBudget] = useState(null);
  const [strategyBudgetSaving, setStrategyBudgetSaving] = useState(false);
  const [riskStrategyId, setRiskStrategyId] = useState('');
  const [legs, setLegs] = useState([{ type: 'CE', side: 'BUY', strike: '', premium: '', quantity: '1' }]);
  const [scenario, setScenario] = useState('');

  const loadChain = useCallback(async ({ silent = false } = {}) => {
    if (chainRefreshInFlightRef.current) return;
    chainRefreshInFlightRef.current = true;
    if (silent) setChainRefreshing(true);
    else { setLoading(true); setError(''); }
    setChainRefreshError('');
    try {
      const query = new URLSearchParams({ provider });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(API + '/api/options/chain/?' + query);
      const data = await response.json();
      if (chainQueryRef.current.provider !== provider || chainQueryRef.current.expiry !== expiry) return false;
      if (!response.ok) throw new Error(data.detail || 'Option-chain feed unavailable.');
      if (!Array.isArray(data?.chain) || !Number.isFinite(Number(data?.spot))) throw new Error('Option-chain response failed validation; the last successful snapshot has been retained.');
      setChain(data);
      setChainUpdatedAt(new Date());
      setChainFreshnessNow(Date.now());
      setRecommendation(null);
      return true;
    } catch (err) {
      setChainRefreshError(err.message || 'Option-chain refresh failed.');
      if (!chain) setError(err.message || 'Option-chain feed unavailable.');
      return false;
    } finally {
      chainRefreshInFlightRef.current = false;
      if (silent) setChainRefreshing(false);
      else setLoading(false);
    }
  }, [provider, expiry, chain]);

  async function loadSavedScans() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setSavedScans([]); return; }
    try {
      const response = await fetch(`${API}/api/options/scanner/saved/`, { headers: { Authorization: `Token ${token}` } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load saved scanner configurations.');
      setSavedScans(data);
    } catch (err) { setError(err.message); }
  }

  async function saveScannerConfig() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to save personal scanner configurations.'); return; }
    if (!savedScanName.trim()) { setError('Enter a name for this scanner configuration.'); return; }
    setSavedScanLoading(true);
    try {
      const response = await fetch(`${API}/api/options/scanner/saved/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ name: savedScanName.trim(), provider, expiry, filters: { scan_type: scannerType, min_oi: scannerMinOi, min_volume: scannerMinVolume, max_spread_percent: scannerMaxSpread, max_quote_age_seconds: 60, limit: 50, max_atm_distance_percent: scannerMaxAtmDistance, min_iv: scannerMinIv, max_iv: scannerMaxIv, min_volume_oi_ratio: scannerMinVolumeOiRatio, min_score: scannerMinScore, activity_weight: scannerActivityWeight, oi_change_weight: scannerOiWeight, iv_bonus: scannerIvBonus } }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save scanner configuration.');
      setSavedScanName('');
      await loadSavedScans();
    } catch (err) { setError(err.message); }
    finally { setSavedScanLoading(false); }
  }

  function applySavedScanner(scanId) {
    const scan = savedScans.find(item => String(item.id) === String(scanId));
    if (!scan) return;
    setScannerType(scan.filters.scan_type || 'all');
    setScannerMinOi(String(scan.filters.min_oi ?? 0));
    setScannerMinVolume(String(scan.filters.min_volume ?? 0));
    setScannerMaxSpread(String(scan.filters.max_spread_percent ?? 5));
    setScannerMaxAtmDistance(String(scan.filters.max_atm_distance_percent ?? 1.5));
    setScannerMinIv(String(scan.filters.min_iv ?? 20));
    setScannerMaxIv(String(scan.filters.max_iv ?? 15));
    setScannerMinVolumeOiRatio(String(scan.filters.min_volume_oi_ratio ?? 0.5));
    setScannerMinScore(String(scan.filters.min_score ?? 0));
    setScannerActivityWeight(String(scan.filters.activity_weight ?? 12));
    setScannerOiWeight(String(scan.filters.oi_change_weight ?? 0.5));
    setScannerIvBonus(String(scan.filters.iv_bonus ?? 10));
    setExpiry(scan.expiry || '');
  }

  async function deleteSavedScanner(scanId) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to manage saved scanner configurations.'); return; }
    try {
      const response = await fetch(`${API}/api/options/scanner/saved/${scanId}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } });
      if (!response.ok && response.status !== 204) { const data = await response.json(); throw new Error(data.detail || 'Unable to delete saved scanner configuration.'); }
      await loadSavedScans();
    } catch (err) { setError(err.message); }
  }
  const loadScanner = useCallback(async ({ silent = false } = {}) => {
    if (scannerRefreshInFlightRef.current || provider !== 'upstox') return;
    scannerRefreshInFlightRef.current = true;
    if (silent) setScannerRefreshing(true);
    else { setScannerLoading(true); setError(''); }
    setScannerRefreshError('');
    try {
      const query = new URLSearchParams({
        provider, scan_type: scannerType, min_oi: scannerMinOi,
        min_volume: scannerMinVolume, max_spread_percent: scannerMaxSpread,
        max_quote_age_seconds: '60', limit: '50',
        max_atm_distance_percent: scannerMaxAtmDistance, min_iv: scannerMinIv,
        max_iv: scannerMaxIv, min_volume_oi_ratio: scannerMinVolumeOiRatio,
        min_score: scannerMinScore, activity_weight: scannerActivityWeight,
        oi_change_weight: scannerOiWeight, iv_bonus: scannerIvBonus,
      });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/scanner/?${query}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Live options scanner unavailable.');
      setScannerData(data);
      setScannerUpdatedAt(new Date());
      setScannerFreshnessNow(Date.now());
    } catch (err) {
      setScannerRefreshError(err.message || 'Options scanner refresh failed.');
      if (!scannerData) setError(err.message || 'Live options scanner unavailable.');
    } finally {
      scannerRefreshInFlightRef.current = false;
      if (silent) setScannerRefreshing(false);
      else setScannerLoading(false);
    }
  }, [provider, scannerType, scannerMinOi, scannerMinVolume, scannerMaxSpread, scannerMaxAtmDistance, scannerMinIv, scannerMaxIv, scannerMinVolumeOiRatio, scannerMinScore, scannerActivityWeight, scannerOiWeight, scannerIvBonus, expiry, scannerData]);

  async function loadMarginContracts() {
    if (provider !== 'upstox') {
      setMarginContracts([]);
      setError('The official multi-asset contract master is available only through Upstox.');
      return;
    }
    setMarginContractsLoading(true);
    setError('');
    try {
      const response = await fetch(`${API}/api/options/contracts/?provider=upstox&scope=margin`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Upstox multi-asset contract master unavailable.');
      setMarginContracts(data.contracts || []);
      setMarginContractSearch('');
    } catch (err) { setError(err.message); }
    finally { setMarginContractsLoading(false); }
  }

  async function estimateBrokerMargin(event) {
    event.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to request your account-linked Upstox margin estimate.'); return; }
    if (provider !== 'upstox') { setError('Official broker margin estimates require Upstox. Yahoo Finance has no margin API.'); return; }
    const selectedContracts = marginLegs.map(leg => marginContracts.find(item => item.instrument_key === leg.instrument_key));
    if (selectedContracts.some(item => !item)) { setError('Select a supported equity/index F&O, currency future or commodity future contract for every margin leg.'); return; }
    setMarginEstimateLoading(true); setMarginEstimate(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/risk/margin-estimate/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({
          provider: 'upstox', product: marginProduct,
          instruments: marginLegs.map(leg => ({
            instrument_key: leg.instrument_key,
            quantity: Number(leg.quantity),
            transaction_type: leg.transaction_type,
            ...(leg.price ? { price: Number(leg.price) } : {}),
          })),
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Upstox margin estimate unavailable.');
      setMarginEstimate(data);
    } catch (err) { setError(err.message); }
    finally { setMarginEstimateLoading(false); }
  }

  const loadBrokerFundsSnapshot = useCallback(async ({ silent = false } = {}) => {
    if (brokerFundsInFlightRef.current) return;
    const token = localStorage.getItem('tradex_token');
    if (!token) {
      const message = 'Sign in to request your Upstox account funds and margin breakdown.';
      setBrokerFundsRefreshError(message);
      if (!silent) setError(message);
      return;
    }
    if (provider !== 'upstox') {
      const message = 'Account funds and margin are available only through Upstox.';
      setBrokerFundsRefreshError(message);
      if (!silent) setError(message);
      return;
    }
    brokerFundsInFlightRef.current = true;
    setBrokerFundsLoading(true);
    if (!silent) setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/funds/`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Upstox account funds unavailable.');
      setBrokerFundsSnapshot(data);
      setBrokerFundsCheckedAt(new Date());
      setBrokerFundsFreshnessNow(Date.now());
      setBrokerFundsRefreshError('');
    } catch (err) {
      const message = err.message || 'Upstox account funds unavailable.';
      setBrokerFundsRefreshError(message);
      if (!silent) setError(message);
    } finally {
      brokerFundsInFlightRef.current = false;
      setBrokerFundsLoading(false);
    }
  }, [provider]);

  const estimateLiveBrokerPortfolioMargin = useCallback(async ({ silent = false } = {}) => {
    if (brokerPortfolioMarginInFlightRef.current) return;
    const token = localStorage.getItem('tradex_token');
    if (!token) {
      const message = 'Sign in to request your account-linked Upstox portfolio margin estimate.';
      setBrokerPortfolioMarginRefreshError(message);
      if (!silent) setError(message);
      return;
    }
    if (provider !== 'upstox') {
      const message = 'Live broker portfolio margin requires Upstox. Yahoo Finance has no account margin API.';
      setBrokerPortfolioMarginRefreshError(message);
      if (!silent) setError(message);
      return;
    }
    brokerPortfolioMarginInFlightRef.current = true;
    setBrokerPortfolioMarginLoading(true);
    if (!silent) setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/margin-estimate/`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Live broker portfolio margin estimate unavailable.');
      setBrokerPortfolioMargin(data);
      setBrokerPortfolioMarginCheckedAt(new Date());
      setBrokerPortfolioMarginFreshnessNow(Date.now());
      setBrokerPortfolioMarginRefreshError('');
    } catch (err) {
      const message = err.message || 'Live broker portfolio margin estimate unavailable.';
      setBrokerPortfolioMarginRefreshError(message);
      if (!silent) setError(message);
    } finally {
      brokerPortfolioMarginInFlightRef.current = false;
      setBrokerPortfolioMarginLoading(false);
    }
  }, [provider]);

  function updateMarginLeg(index, field, value) {
    setMarginLegs(current => current.map((leg, i) => {
      if (i !== index) return leg;
      const next = { ...leg, [field]: value };
      if (field === 'instrument_key') {
        const contract = marginContracts.find(item => item.instrument_key === value);
        if (contract) next.quantity = String(contract.lot_size);
      }
      return next;
    }));
  }

  const loadContracts = useCallback(async ({ silent = false } = {}) => {
    if (contractsRefreshInFlightRef.current) return;
    if (provider !== 'upstox') {
      setContracts(null);
      setContractsUpdatedAt(null);
      setContractsRefreshError('Yahoo Finance does not provide this NIFTY derivatives contract master.');
      return;
    }
    contractsRefreshInFlightRef.current = true;
    if (silent) setContractsRefreshing(true);
    else { setContractsLoading(true); setError(''); }
    setContractsRefreshError('');
    try {
      const query = new URLSearchParams({ provider: 'upstox' });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/contracts/?${query}`);
      const data = await response.json();
      if (contractsQueryRef.current.provider !== 'upstox' || contractsQueryRef.current.expiry !== expiry) return;
      if (!response.ok) throw new Error(data.detail || 'Upstox contract master unavailable.');
      if (!data || !Array.isArray(data.contracts) || data.contracts.length === 0 || !data.source || !String(data.source).toLowerCase().includes('upstox')) {
        throw new Error('Contract master integrity check failed: expected an Upstox-sourced contract list.');
      }
      const keys = new Set();
      for (const item of data.contracts) {
        const valid = item && typeof item.instrument_key === 'string' && item.instrument_key.trim()
          && typeof item.expiry === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item.expiry)
          && ['CE', 'PE'].includes(String(item.instrument_type).toUpperCase())
          && Number.isFinite(Number(item.strike_price)) && Number(item.strike_price) >= 0
          && Number.isFinite(Number(item.lot_size)) && Number(item.lot_size) > 0
          && Number.isFinite(Number(item.tick_size)) && Number(item.tick_size) > 0
          && Number.isFinite(Number(item.freeze_quantity)) && Number(item.freeze_quantity) > 0;
        if (!valid || keys.has(item.instrument_key)) {
          throw new Error('Contract master integrity check failed: invalid or duplicate instrument specification. The previous valid snapshot has been retained.');
        }
        keys.add(item.instrument_key);
      }
      setContracts(data);
      setContractsUpdatedAt(new Date());
      setContractsFreshnessNow(Date.now());
    } catch (err) {
      setContractsRefreshError(err.message || 'Contract master refresh failed.');
      if (!contracts) setError(err.message || 'Upstox contract master unavailable.');
    } finally {
      contractsRefreshInFlightRef.current = false;
      if (silent) setContractsRefreshing(false);
      else setContractsLoading(false);
    }
  }, [provider, expiry, contracts]);

  function exportChainCsv() {
    if (!chain?.chain?.length) return;
    const header = [
      'expiry','spot','strike',
      'call_instrument_key','call_ltp','call_bid','call_ask','call_volume','call_oi','call_iv','call_delta','call_gamma','call_theta','call_vega',
      'put_instrument_key','put_ltp','put_bid','put_ask','put_volume','put_oi','put_iv','put_delta','put_gamma','put_theta','put_vega',
    ];
    const rows = chain.chain.map(row => [
      chain.expiry, chain.spot, row.strike,
      row.call?.instrument_key,row.call?.ltp,row.call?.bid,row.call?.ask,row.call?.volume,row.call?.oi,row.call?.iv,row.call?.delta,row.call?.gamma,row.call?.theta,row.call?.vega,
      row.put?.instrument_key,row.put?.ltp,row.put?.bid,row.put?.ask,row.put?.volume,row.put?.oi,row.put?.iv,row.put?.delta,row.put?.gamma,row.put?.theta,row.put?.vega,
    ]);
    const encode = value => {
      const text = value == null ? '' : String(value);
      return /[",\r\n]/.test(text) ? `"${text.replaceAll('"','""')}"` : text;
    };
    const csv = [header, ...rows].map(row => row.map(encode).join(',')).join('\r\n');
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `tradex-nifty-options-${chain.expiry}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function loadOptionJournal() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setJournalData(null); setError('Sign in to use your personal options journal.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/`, { headers: { Authorization: `Token ${token}` } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load options journal.');
      setJournalData(data);
    } catch (err) { setError(err.message); }
  }

  async function createOptionTrade(event) {
    event.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to save an options journal trade.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ ...journalForm, tags: journalForm.tags.split(',').map(tag => tag.trim()).filter(Boolean), paper_signal_id: journalForm.paper_signal_id || null, quantity: Number(journalForm.quantity), strike: Number(journalForm.strike), entry_premium: Number(journalForm.entry_premium), charges: Number(journalForm.charges) }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save journal trade.');
      setJournalForm({ underlying: 'NIFTY', expiry: '', strike: '', option_type: 'CE', side: 'BUY', quantity: '1', entry_premium: '', charges: '0', strategy_id: '', setup: '', entry_notes: '', tags: '', paper_signal_id: '' });
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
  }

  async function closeOptionTrade(id, currentCharges) {
    const token = localStorage.getItem('tradex_token');
    const exitPremium = exitPremiums[id];
    if (!token || !exitPremium) { setError('Enter an actual exit premium and sign in before closing this record.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/${id}/close/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ exit_premium: Number(exitPremium), charges: Number(currentCharges) }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to close journal trade.');
      setExitPremiums({...exitPremiums,[id]:''});
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
  }


  async function saveOptionTradeReview(id) {
    const token = localStorage.getItem('tradex_token');
    const draft = journalReviewDrafts[id] || {};
    if (!token) { setError('Sign in to save your journal review.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/${id}/review/`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({
          tags: String(draft.tags || '').split(',').map(tag => tag.trim()).filter(Boolean),
          review_status: draft.review_status || 'PENDING',
          review_notes: draft.review_notes || '',
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save journal review.');
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
  }

  async function uploadOptionTradeEvidence(id) {
    const token = localStorage.getItem('tradex_token');
    const file = journalEvidenceFiles[id];
    if (!token || !file) { setError('Choose a screenshot and sign in before uploading.'); return; }
    const form = new FormData();
    form.append('file', file);
    setJournalEvidenceBusy({...journalEvidenceBusy, [id]: true});
    try {
      const response = await fetch(`${API}/api/options/journal/${id}/evidence/`, {
        method: 'POST', headers: { Authorization: `Token ${token}` }, body: form,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to upload trade screenshot.');
      setJournalEvidenceFiles({...journalEvidenceFiles, [id]: null});
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
    finally { setJournalEvidenceBusy({...journalEvidenceBusy, [id]: false}); }
  }

  async function openOptionTradeEvidence(evidenceId) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to view private trade evidence.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/evidence/${evidenceId}/`, {
        headers: { Authorization: `Token ${token}` },
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || 'Unable to open private screenshot.');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const opened = window.open(url, '_blank', 'noopener,noreferrer');
      if (!opened) {
        const link = document.createElement('a');
        link.href = url;
        link.download = 'tradex-trade-evidence';
        link.click();
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) { setError(err.message); }
  }

  async function deleteOptionTradeEvidence(evidenceId) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to delete private trade evidence.'); return; }
    try {
      const response = await fetch(`${API}/api/options/journal/evidence/${evidenceId}/`, {
        method: 'DELETE', headers: { Authorization: `Token ${token}` },
      });
      if (!response.ok && response.status !== 204) throw new Error('Unable to delete trade screenshot.');
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
  }

  async function deleteOptionTrade(id) {
    const token = localStorage.getItem('tradex_token');
    try {
      const response = await fetch(`${API}/api/options/journal/${id}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } });
      if (!response.ok && response.status !== 204) throw new Error('Unable to delete journal trade.');
      await loadOptionJournal();
    } catch (err) { setError(err.message); }
  }

  async function loadBrokerTradeCharges() {
    const token = localStorage.getItem('tradex_token');
    if (!token || provider !== 'upstox') return;
    setBrokerTradeChargesLoading(true);
    setBrokerTradeChargesError('');
    setBrokerTradeCharges(null);
    try {
      const query = new URLSearchParams({
        start_date: brokerTradeStartDate,
        end_date: brokerTradeEndDate,
        segment: brokerChargeSegment,
        provider: 'upstox',
      });
      const response = await fetch(`${API}/api/options/portfolio/broker/trade-charges/?${query}`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Official broker trade charges are unavailable.');
      setBrokerTradeCharges(data);
    } catch (err) { setBrokerTradeChargesError(err.message); }
    finally { setBrokerTradeChargesLoading(false); }
  }

  async function loadBrokerTradeHistory(page = 1) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setBrokerTradeHistoryError('Sign in to view your Upstox executed fills.'); return; }
    if (provider !== 'upstox') { setBrokerTradeHistoryError('Executed broker fills are available only through Upstox.'); return; }
    setBrokerTradeHistoryLoading(true);
    setBrokerTradeHistoryError('');
    try {
      const query = new URLSearchParams({
        start_date: brokerTradeStartDate,
        end_date: brokerTradeEndDate,
        segment: brokerTradeSegment,
        page_number: String(page),
        page_size: String(brokerTradePageSize),
      });
      const response = await fetch(`${API}/api/options/portfolio/broker/trades/?${query}`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load Upstox executed fills.');
      setBrokerTradeHistory(data);
      setBrokerTradePage(page);
    } catch (err) { setBrokerTradeHistoryError(err.message); }
    finally { setBrokerTradeHistoryLoading(false); }
  }

  async function loadLocalBrokerFills() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setBrokerFillsError('Sign in to view locally imported broker fills.'); return; }
    setLocalBrokerFillsLoading(true);
    setBrokerFillsError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/fills/?limit=500`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load local broker fills.');
      setLocalBrokerFills(data);
    } catch (err) { setBrokerFillsError(err.message); }
    finally { setLocalBrokerFillsLoading(false); }
  }

  async function importBrokerTradeHistoryPage() {
    const token = localStorage.getItem('tradex_token');
    if (!token || !brokerTradeHistory) return;
    setBrokerFillsImporting(true);
    setBrokerFillsError('');
    setBrokerFillsMessage('');
    try {
      const query = new URLSearchParams({
        start_date: brokerTradeStartDate,
        end_date: brokerTradeEndDate,
        segment: brokerTradeSegment,
        page_number: String(brokerTradePage),
        page_size: String(brokerTradePageSize),
      });
      const response = await fetch(`${API}/api/options/portfolio/broker/fills/import/?${query}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to import broker fills.');
      setBrokerFillsMessage(`Imported ${data.created} new fills; refreshed ${data.updated} existing fills. ${data.skipped_rows?.length || 0} rows skipped.`);
      await loadLocalBrokerFills();
    } catch (err) { setBrokerFillsError(err.message); }
    finally { setBrokerFillsImporting(false); }
  }

  async function linkSelectedBrokerFills() {
    const token = localStorage.getItem('tradex_token');
    if (!token || !selectedBrokerFillIds.length || !brokerFillJournalTradeId) return;
    setBrokerFillsLinking(true);
    setBrokerFillsError('');
    setBrokerFillsMessage('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/fills/link/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({
          journal_trade_id: Number(brokerFillJournalTradeId),
          role: brokerFillLinkRole,
          fill_ids: selectedBrokerFillIds,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to link selected fills.');
      setBrokerFillsMessage(data.detail || 'Broker fills linked to journal trade.');
      setSelectedBrokerFillIds([]);
      await Promise.all([loadLocalBrokerFills(), loadOptionJournal()]);
    } catch (err) { setBrokerFillsError(err.message); }
    finally { setBrokerFillsLinking(false); }
  }

  async function loadBrokerPortfolio() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to sync your Upstox portfolio.'); return; }
    if (provider !== 'upstox') { setError('Broker portfolio sync is available only through Upstox.'); return; }
    setBrokerPortfolioLoading(true); setBrokerPortfolio(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/?provider=upstox`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Upstox portfolio snapshot unavailable.');
      setBrokerPortfolio(data);
    } catch (err) { setError(err.message); }
    finally { setBrokerPortfolioLoading(false); }
  }

  async function loadBrokerAggregateRisk() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to calculate your combined Upstox portfolio exposure.'); return; }
    if (provider !== 'upstox') { setError('Broker cross-asset risk is available only through Upstox.'); return; }
    setBrokerAggregateRiskLoading(true); setBrokerAggregateRisk(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/aggregate-risk/`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Combined broker portfolio risk unavailable.');
      setBrokerAggregateRisk(data);
    } catch (err) { setError(err.message); }
    finally { setBrokerAggregateRiskLoading(false); }
  }

  async function refreshBrokerRisk({ silent = false } = {}) {
    const requestProvider = provider;
    const token = localStorage.getItem('tradex_token');
    if (!token) {
      setPortfolioRiskRefreshError('Sign in to sync live broker risk.');
      return false;
    }
    if (provider !== 'upstox' || portfolioRiskRefreshInFlightRef.current) return false;

    portfolioRiskRefreshInFlightRef.current = true;
    setPortfolioRiskRefreshing(true);
    if (!silent) setPortfolioRiskRefreshError('');
    try {
      const headers = { Authorization: `Token ${token}` };
      const [aggregateResponse, greeksResponse] = await Promise.all([
        fetch(`${API}/api/options/portfolio/broker/aggregate-risk/`, { headers }),
        fetch(`${API}/api/options/portfolio/broker/greeks/`, { headers }),
      ]);
      const [aggregateData, greeksData] = await Promise.all([
        aggregateResponse.json(),
        greeksResponse.json(),
      ]);
      if (portfolioRiskProviderRef.current !== requestProvider || requestProvider !== 'upstox') return false;
      const failures = [];
      if (!aggregateResponse.ok) failures.push(aggregateData.detail || 'Cross-asset risk unavailable.');
      else if (!['AVAILABLE', 'PARTIAL'].includes(aggregateData.status)) failures.push(aggregateData.detail || 'Cross-asset risk snapshot is not available.');
      if (!greeksResponse.ok) failures.push(greeksData.detail || 'Portfolio Greeks unavailable.');
      else if (!['AVAILABLE', 'PARTIAL', 'NO_ELIGIBLE_NIFTY_OPTIONS', 'NO_FRESH_ELIGIBLE_QUOTES'].includes(greeksData.status)) failures.push(greeksData.detail || 'Portfolio Greeks snapshot is not available.');

      if (aggregateResponse.ok && ['AVAILABLE', 'PARTIAL'].includes(aggregateData.status)) {
        setBrokerAggregateRisk(aggregateData);
      }
      if (greeksResponse.ok && ['AVAILABLE', 'PARTIAL', 'NO_ELIGIBLE_NIFTY_OPTIONS', 'NO_FRESH_ELIGIBLE_QUOTES'].includes(greeksData.status)) {
        setBrokerPortfolioGreeks(greeksData);
        const positions = greeksData.positions || [];
        if (positions.length) {
          const stressResponse = await fetch(`${API}/api/options/portfolio/stress/`, {
            method: 'POST',
            headers: { ...headers, 'Content-Type': 'application/json' },
            body: JSON.stringify({
              positions: positions.map(item => ({
                spot: item.spot,
                strike: item.strike,
                days: item.days_to_expiry,
                iv: item.iv_decimal,
                mark_premium: item.last_price,
                type: item.type,
                side: item.side,
                quantity: item.quantity_units,
                contract_multiplier: 1,
              })),
            }),
          });
          const stressData = await stressResponse.json();
          if (portfolioRiskProviderRef.current !== requestProvider) return false;
          if (stressResponse.ok) setBrokerPortfolioStress(stressData);
          else failures.push(stressData.detail || 'Fresh portfolio stress scenarios unavailable.');
        } else {
          setBrokerPortfolioStress(null);
        }
      }

      if (failures.length) {
        setPortfolioRiskRefreshError(failures.join(' '));
        return false;
      }
      setPortfolioRiskCheckedAt(new Date());
      setPortfolioRiskFreshnessNow(Date.now());
      setPortfolioRiskRefreshError('');
      return true;
    } catch (err) {
      setPortfolioRiskRefreshError(err.message || 'Live portfolio risk refresh failed.');
      return false;
    } finally {
      portfolioRiskRefreshInFlightRef.current = false;
      setPortfolioRiskRefreshing(false);
    }
  }

  async function loadBrokerHoldingsRisk() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to analyze your Upstox equity and ETF holdings.'); return; }
    if (provider !== 'upstox') { setError('Broker holdings analysis is available only through Upstox.'); return; }
    setBrokerHoldingsRiskLoading(true); setBrokerHoldingsRisk(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/holdings-risk/`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Upstox equity/ETF holdings analysis unavailable.');
      setBrokerHoldingsRisk(data);
    } catch (err) { setError(err.message); }
    finally { setBrokerHoldingsRiskLoading(false); }
  }

  async function loadBrokerPortfolioGreeks() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to calculate Greeks from your Upstox positions.'); return; }
    if (provider !== 'upstox') { setError('Live broker Greeks are available only through Upstox.'); return; }
    setBrokerPortfolioGreeksLoading(true); setBrokerPortfolioGreeks(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/portfolio/broker/greeks/`, {
        headers: { Authorization: `Token ${token}` },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Live broker portfolio Greeks unavailable.');
      setBrokerPortfolioGreeks(data);
    } catch (err) { setError(err.message); }
    finally { setBrokerPortfolioGreeksLoading(false); }
  }

  async function stressTestBrokerPortfolio() {
    const token = localStorage.getItem('tradex_token');
    const livePositions = brokerPortfolioGreeks?.positions || [];
    if (!token) { setError('Sign in to stress-test your Upstox positions.'); return; }
    if (!livePositions.length) { setError('Calculate fresh broker Greeks before running a broker-synced stress test.'); return; }
    setBrokerPortfolioStressLoading(true); setBrokerPortfolioStress(null); setError('');
    try {
      const positions = livePositions.map(item => ({
        spot: item.spot,
        strike: item.strike,
        days: item.days_to_expiry,
        iv: item.iv_decimal,
        mark_premium: item.last_price,
        type: item.type,
        side: item.side,
        quantity: item.quantity_units,
        contract_multiplier: 1,
      }));
      const response = await fetch(`${API}/api/options/portfolio/stress/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ positions }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Broker-synced portfolio stress test failed.');
      setBrokerPortfolioStress(data);
    } catch (err) { setError(err.message); }
    finally { setBrokerPortfolioStressLoading(false); }
  }

  async function calculatePortfolioGreeks() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to calculate your personal portfolio exposure.'); return; }
    setPortfolioResult(null); setError('');
    try {
      const positions = portfolioPositions.map(item => ({
        ...item, spot: Number(item.spot), strike: Number(item.strike), days: Number(item.days),
        iv: Number(item.iv), quantity: Number(item.quantity), contract_multiplier: Number(item.contract_multiplier),
      }));
      const response = await fetch(`${API}/api/options/portfolio/greeks/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ positions }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Portfolio Greeks calculation failed.');
      setPortfolioResult(data);
    } catch (err) { setError(err.message); }
  }

  async function calculatePortfolioStress() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to run portfolio stress scenarios.'); return; }
    setPortfolioStress(null); setError('');
    try {
      const positions = portfolioPositions.map(item => ({
        ...item,
        spot: Number(item.spot), strike: Number(item.strike), days: Number(item.days),
        iv: Number(item.iv), mark_premium: Number(item.mark_premium),
        quantity: Number(item.quantity), contract_multiplier: Number(item.contract_multiplier),
      }));
      const response = await fetch(`${API}/api/options/portfolio/stress/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ positions }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Portfolio stress calculation failed.');
      setPortfolioStress(data);
    } catch (err) { setError(err.message); }
  }

  async function calculatePortfolioCorrelation() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to calculate portfolio correlation.'); return; }
    const symbols = correlationSymbols.split(',').map(value => value.trim().toUpperCase()).filter(Boolean);
    if (symbols.length < 2 || symbols.length > 12) {
      setError('Enter between two and twelve comma-separated symbols.');
      return;
    }
    const weightValues = correlationWeights.split(',').map(value => value.trim()).filter(Boolean);
    if (weightValues.length !== symbols.length || weightValues.some(value => !Number.isFinite(Number(value)))) {
      setError('Enter one finite signed weight percentage for each symbol, in the same order.');
      return;
    }
    const weights = Object.fromEntries(symbols.map((symbol, index) => [symbol, Number(weightValues[index])]));
    if (Object.values(weights).every(value => value === 0)) {
      setError('At least one portfolio weight must be non-zero.');
      return;
    }
    setCorrelationLoading(true); setPortfolioCorrelation(null); setError('');
    try {
      const response = await fetch(API + '/api/options/portfolio/correlation/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify({ provider, symbols, weights, outputsize: 120 }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Portfolio correlation is unavailable.');
      setPortfolioCorrelation(data);
    } catch (err) { setError(err.message); }
    finally { setCorrelationLoading(false); }
  }

  const loadHistory = useCallback(async ({ silent = false } = {}) => {
    if (provider !== 'upstox') {
      setHistoryRefreshError('Yahoo Finance does not provide this archived Upstox option-chain history.');
      return false;
    }
    if (!silent) { setHistoryLoading(true); setError(''); }
    setHistoryRefreshError('');
    try {
      const query = new URLSearchParams({ provider: 'upstox', limit: '100' });
      if (expiry) query.set('expiry', expiry);
      if (historyFilter.strike) {
        query.set('strike', historyFilter.strike);
        query.set('option_type', historyFilter.option_type);
      }
      const response = await fetch(`${API}/api/options/history/?${query}`);
      const data = await response.json();
      const currentQuery = historyQueryRef.current;
      if (currentQuery.provider !== provider || currentQuery.expiry !== expiry || currentQuery.historyFilter.strike !== historyFilter.strike || currentQuery.historyFilter.option_type !== historyFilter.option_type) return false;
      if (!response.ok) throw new Error(data.detail || 'Upstox option history unavailable.');
      const validHistory = data?.kind === 'CONTRACT_HISTORY'
        ? Array.isArray(data.points)
        : Array.isArray(data?.snapshots);
      if (!validHistory) throw new Error('Archive response failed validation. The last successful history view has been retained.');
      setHistoryData(data);
      setHistoryCheckedAt(new Date());
      setHistoryFreshnessNow(Date.now());
      return true;
    } catch (err) {
      setHistoryRefreshError(err.message || 'Option history refresh failed.');
      if (!historyData) setError(err.message || 'Upstox option history unavailable.');
      return false;
    } finally {
      if (!silent) setHistoryLoading(false);
    }
  }, [provider, expiry, historyFilter, historyData]);

  const refreshHistory = useCallback(async ({ silent = false } = {}) => {
    if (historyRefreshInFlightRef.current) return false;
    if (provider !== 'upstox') return loadHistory({ silent });
    historyRefreshInFlightRef.current = true;
    setHistoryRefreshing(true);
    try {
      // The history archive is append-only and captures real broker chain responses.
      // Fetch a fresh chain first so this refresh can create a new real snapshot.
      const captured = await loadChain({ silent: true });
      if (!captured) {
        setHistoryRefreshError('Could not capture a fresh Upstox chain; the archived history remains unchanged.');
        return false;
      }
      return await loadHistory({ silent });
    } finally {
      historyRefreshInFlightRef.current = false;
      setHistoryRefreshing(false);
    }
  }, [provider, loadChain, loadHistory]);

  async function loadStrategyPresets() {
    try {
      const response = await fetch(`${API}/api/options/strategy/presets/`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Strategy presets unavailable.');
      setStrategyPresets(data.presets || []);
    } catch (err) { setError(err.message); }
  }

  function applyStrategyPreset() {
    const preset = strategyPresets.find(item => item.id === selectedPreset);
    if (!preset) return;
    if (preset.legs.some(leg => leg.type === 'EQ')) {
      setLegs(preset.legs.map(leg => ({
        type: leg.type,
        side: leg.side,
        strike: '',
        premium: '',
        quantity: String(leg.ratio || 1),
      })));
      setPayoff(null);
      setChargeResult(null);
      setError('Equity-leg presets need actual stock and matching option quotes for the same underlying. No NIFTY chain prices are auto-filled; enter each leg manually.');
      setTab('strategy');
      return;
    }
    const rows = chain?.chain || [];
    const atmIndex = rows.findIndex(row => row.strike === chain?.atm_strike);
    if (atmIndex < 0) { setError('Load the Upstox option chain before applying a preset.'); return; }
    const prepared = preset.legs.map(leg => {
      if (leg.type === 'EQ') {
        return { type: 'EQ', side: leg.side, strike: '', premium: '', quantity: String(leg.ratio || 1) };
      }
      const row = rows[atmIndex + leg.strike_offset];
      const quote = row?.[leg.type === 'CE' ? 'call' : 'put'];
      return {
        type: leg.type,
        side: leg.side,
        strike: row ? String(row.strike) : '',
        premium: quote?.ltp == null ? '' : String(quote.ltp),
        quantity: String(leg.ratio || 1),
      };
    });
    if (prepared.some(leg => leg.type !== 'EQ' && !leg.strike)) {
      setError('The selected preset needs strikes outside the returned option-chain range.');
      return;
    }
    setLegs(prepared);
    setPayoff(null);
    setChargeResult(null);
    setError('');
    setTab('strategy');
  }

  async function compareStrategies() {
    setStrategyComparison(null); setError('');
    try {
      if (!chain?.chain?.length) throw new Error('Load the Upstox NIFTY option chain before comparing strategies.');
      const currentLegs = legs.map(item => ({
        type: item.type,
        side: item.side,
        strike: Number(item.strike || 0),
        premium: Number(item.premium),
        quantity: Number(item.quantity),
      }));
      if (currentLegs.some(item => (item.type !== 'EQ' && (!Number.isFinite(item.strike) || item.strike <= 0)) || !Number.isFinite(item.premium) || item.premium < 0 || (item.type === 'EQ' && item.premium <= 0) || !Number.isFinite(item.quantity) || item.quantity <= 0)) {
        throw new Error('Complete every current strategy leg using actual strikes, premiums and quantities.');
      }
      const preset = strategyPresets.find(item => item.id === comparisonPreset);
      if (!preset) throw new Error('Choose a comparison preset.');
      if (preset.legs.some(leg => leg.type === 'EQ')) throw new Error('Covered-call and protective-put presets need a manually supplied stock entry price; use the strategy editor instead of auto-comparing them.');
      const rows = chain.chain;
      const atmIndex = rows.findIndex(row => row.strike === chain.atm_strike);
      const presetLegs = preset.legs.map(leg => {
        const row = rows[atmIndex + leg.strike_offset];
        const quote = row?.[leg.type === 'CE' ? 'call' : 'put'];
        return {
          type: leg.type,
          side: leg.side,
          strike: Number(row?.strike),
          premium: Number(quote?.ltp),
          quantity: Number(leg.ratio || 1),
        };
      });
      if (presetLegs.some(item => !Number.isFinite(item.strike) || !Number.isFinite(item.premium) || item.premium < 0)) {
        throw new Error('The comparison preset requires a strike or live premium outside the returned chain range.');
      }
      const center = Number(scenario || chain.spot);
      if (!Number.isFinite(center) || center <= 0) throw new Error('Enter a valid expiry spot center.');
      const expirySpots = [0.90, 0.95, 0.975, 1, 1.025, 1.05, 1.10].map(factor => Number((center * factor).toFixed(2)));
      const response = await fetch(API + '/api/options/strategy/compare/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          expiry_spots: expirySpots,
          strategies: [
            { name: 'Current strategy', legs: currentLegs },
            { name: preset.name, legs: presetLegs },
          ],
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Strategy comparison failed.');
      setStrategyComparison(data);
    } catch (err) { setError(err.message); }
  }

  async function calculateCharges() {
    if (legs.some(item => item.type === 'EQ')) { setError('The options charge estimator does not model stock-leg brokerage or statutory charges. Enter a complete manual total charge in the strategy analysis instead.'); return; }
    setChargeResult(null); setError('');
    try {
      const center = Number(scenario || chain?.spot || 0);
      const expirySpots = center > 0 ? [center * .95, center * .975, center, center * 1.025, center * 1.05] : [];
      const response = await fetch(`${API}/api/options/strategy/charges/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          legs: legs.map(item => ({ ...item, strike: Number(item.strike), premium: Number(item.premium), quantity: Number(item.quantity) })),
          schedule: Object.fromEntries(Object.entries(chargeSchedule).map(([key, value]) => [key, Number(value)])),
          expiry_spots: expirySpots,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Charge calculation failed.');
      setChargeResult(data);
    } catch (err) { setError(err.message); }
  }

  async function calculateSurface() {
    setGreeksSurface(null); setError('');
    try {
      if (!chain || !selected) throw new Error('Load a broker option chain first.');
      const rawIv = selected.call?.iv;
      const iv = rawIv == null ? null : Number(rawIv) > 1 ? Number(rawIv) / 100 : Number(rawIv);
      if (!iv || iv <= 0) throw new Error('The selected chain row does not contain call IV.');
      const expiryDate = new Date(chain.expiry + 'T15:30:00+05:30');
      const days = Math.max(1, (expiryDate.getTime() - Date.now()) / 86400000);
      const query = new URLSearchParams({
        spot: String(chain.spot), strike: String(selected.strike), days: String(days),
        iv: String(iv), type: 'CE', points: '5', spot_range_pct: '5', iv_range_pct: '30',
      });
      const response = await fetch(`${API}/api/options/greeks/surface/?${query}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Greeks sensitivity surface unavailable.');
      setGreeksSurface(data);
    } catch (err) { setError(err.message); }
  }

  async function trainPremiumModel() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to train the options-premium model.'); return; }
    setPremiumTraining(true); setPremiumTrainingResult(null); setError('');
    try {
      const response = await fetch(`${API}/api/options/ai/premium/train/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` },
        body: JSON.stringify({ provider, expiry: expiry || undefined }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Options-premium model training failed.');
      setPremiumTrainingResult(data);
    } catch (err) { setError(err.message); }
    finally { setPremiumTraining(false); }
  }

  async function loadPremiumForecast() {
    setPremiumForecastLoading(true); setPremiumForecast(null); setError('');
    try {
      const query = new URLSearchParams({ provider });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/ai/premium/forecast/?${query}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Options-premium forecasts unavailable.');
      setPremiumForecast(data);
    } catch (err) { setError(err.message); }
    finally { setPremiumForecastLoading(false); }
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


  async function loadPaperSignals() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setPaperSignals([]); setError('Sign in to use your personal paper-signal tracker.'); return; }
    try {
      const response = await fetch(API + '/api/options/paper-signals/', { headers: { Authorization: 'Token ' + token } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load paper signals.');
      setPaperSignals(data.results || []);
      setPaperStats(data.outcome_counts || {});
      setPaperPremiumStats(data.premium_counts || {});
    } catch (err) { setError(err.message); }
  }

  async function savePaperSignal() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in before saving a paper signal.'); return; }
    setPaperSaving(true); setError('');
    try {
      const response = await fetch(API + '/api/options/paper-signals/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify({ provider, interval: '15min', expiry: expiry || undefined, horizon_bars: Number(paperHorizon) }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || data.recommendation?.reason || 'Unable to save paper signal.');
      setTab('paper');
      await loadPaperSignals();
    } catch (err) { setError(err.message); }
    finally { setPaperSaving(false); }
  }

  async function evaluatePaperSignals() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to evaluate your paper signals.'); return; }
    setPaperEvaluating(true); setError('');
    try {
      const response = await fetch(API + '/api/options/paper-signals/evaluate/', {
        method: 'POST',
        headers: { Authorization: 'Token ' + token },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Paper-signal evaluation failed.');
      setPaperEvaluationResults(data.results || []);
      await loadPaperSignals();
    } catch (err) { setError(err.message); }
    finally { setPaperEvaluating(false); }
  }

  useEffect(() => {
    setChain(null);
    setChainUpdatedAt(null);
    setChainRefreshError('');
    loadChain();
  }, [provider]);

  useEffect(() => {
    setChainRefreshSeconds(current => normalizeMarketWidgetRefreshInterval(current, provider));
  }, [provider]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_chain_refresh_seconds', String(chainRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [chainRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'chain' || chainRefreshSeconds === 0) return undefined;
    const interval = normalizeMarketWidgetRefreshInterval(chainRefreshSeconds, provider);
    const timer = window.setInterval(() => loadChain({ silent: true }), interval * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, expiry, chainRefreshSeconds, loadChain]);

  useEffect(() => {
    if (!chainUpdatedAt) return undefined;
    const timer = window.setInterval(() => setChainFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [chainUpdatedAt]);

  useEffect(() => {
    setScannerRefreshSeconds(current => normalizeMarketWidgetRefreshInterval(current, provider));
  }, [provider]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_scanner_refresh_seconds', String(scannerRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [scannerRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'scanner' || provider !== 'upstox' || scannerRefreshSeconds === 0 || !scannerData) return undefined;
    const interval = normalizeMarketWidgetRefreshInterval(scannerRefreshSeconds, provider);
    const timer = window.setInterval(() => loadScanner({ silent: true }), interval * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, expiry, scannerRefreshSeconds, scannerData, loadScanner]);

  useEffect(() => {
    if (!scannerUpdatedAt) return undefined;
    const timer = window.setInterval(() => setScannerFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [scannerUpdatedAt]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_broker_margin_refresh_seconds', String(brokerPortfolioMarginRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [brokerPortfolioMarginRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'margin' || provider !== 'upstox' || brokerPortfolioMarginRefreshSeconds === 0) return undefined;
    estimateLiveBrokerPortfolioMargin({ silent: true });
    const timer = window.setInterval(
      () => estimateLiveBrokerPortfolioMargin({ silent: true }),
      brokerPortfolioMarginRefreshSeconds * 1000,
    );
    return () => window.clearInterval(timer);
  }, [tab, provider, brokerPortfolioMarginRefreshSeconds, estimateLiveBrokerPortfolioMargin]);

  useEffect(() => {
    if (tab !== 'margin' || provider !== 'upstox' || brokerPortfolioMarginRefreshSeconds === 0) return undefined;
    loadBrokerFundsSnapshot({ silent: true });
    const timer = window.setInterval(
      () => loadBrokerFundsSnapshot({ silent: true }),
      brokerPortfolioMarginRefreshSeconds * 1000,
    );
    return () => window.clearInterval(timer);
  }, [tab, provider, brokerPortfolioMarginRefreshSeconds, loadBrokerFundsSnapshot]);

  useEffect(() => {
    if (!brokerFundsCheckedAt) return undefined;
    const timer = window.setInterval(() => setBrokerFundsFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [brokerFundsCheckedAt]);

  useEffect(() => {
    if (!brokerPortfolioMarginCheckedAt) return undefined;
    const timer = window.setInterval(() => setBrokerPortfolioMarginFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [brokerPortfolioMarginCheckedAt]);

  useEffect(() => {
    setExpiryRefreshSeconds(current => normalizeMarketWidgetRefreshInterval(current, provider));
  }, [provider]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_expiry_refresh_seconds', String(expiryRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [expiryRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'expiry' || expiryRefreshSeconds === 0 || !expiryData) return undefined;
    const interval = normalizeMarketWidgetRefreshInterval(expiryRefreshSeconds, provider);
    const timer = window.setInterval(() => loadExpiry({ silent: true }), interval * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, expiry, expiryRefreshSeconds, expiryData, loadExpiry]);

  useEffect(() => {
    if (!expiryUpdatedAt) return undefined;
    const timer = window.setInterval(() => setExpiryFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [expiryUpdatedAt]);

  const chainFreshness = getMarketWidgetFreshness(chainUpdatedAt, chainFreshnessNow, provider, Boolean(chain));
  const expiryFreshness = getMarketWidgetFreshness(expiryUpdatedAt, expiryFreshnessNow, provider, Boolean(expiryData));
  const scannerFreshness = getMarketWidgetFreshness(scannerUpdatedAt, scannerFreshnessNow, provider, Boolean(scannerData));
  const brokerPortfolioMarginAgeSeconds = brokerPortfolioMarginCheckedAt
    ? Math.max(0, Math.floor((brokerPortfolioMarginFreshnessNow - brokerPortfolioMarginCheckedAt.getTime()) / 1000))
    : null;
  const brokerPortfolioMarginIsStale = brokerPortfolioMarginRefreshSeconds > 0
    && brokerPortfolioMarginAgeSeconds !== null
    && brokerPortfolioMarginAgeSeconds > brokerPortfolioMarginRefreshSeconds * 2;
  const brokerFundsAgeSeconds = brokerFundsCheckedAt
    ? Math.max(0, Math.floor((brokerFundsFreshnessNow - brokerFundsCheckedAt.getTime()) / 1000))
    : null;
  const brokerFundsIsStale = brokerPortfolioMarginRefreshSeconds > 0
    && brokerFundsAgeSeconds !== null
    && brokerFundsAgeSeconds > brokerPortfolioMarginRefreshSeconds * 2;
  const brokerCashMarginUsed = brokerFundsSnapshot?.funds?.available_to_trade?.cash_available_to_trade?.margin_used?.total;
  const brokerPledgeMarginUsed = brokerFundsSnapshot?.funds?.available_to_trade?.pledge_available_to_trade?.margin_used?.total;
  const brokerReportedMarginUsed = brokerCashMarginUsed != null && brokerPledgeMarginUsed != null
    && Number.isFinite(Number(brokerCashMarginUsed)) && Number.isFinite(Number(brokerPledgeMarginUsed))
    ? Number(brokerCashMarginUsed) + Number(brokerPledgeMarginUsed)
    : null;
  const brokerCalculatedMargin = brokerPortfolioMargin?.margin?.final_margin;
  const brokerMarginComparisonAvailable = brokerFundsSnapshot?.status === 'AVAILABLE'
    && brokerPortfolioMargin?.status === 'BROKER_ESTIMATE'
    && brokerReportedMarginUsed !== null
    && brokerCalculatedMargin != null
    && Number.isFinite(Number(brokerCalculatedMargin));
  const brokerMarginComparisonDifference = brokerMarginComparisonAvailable
    ? Number(brokerCalculatedMargin) - brokerReportedMarginUsed
    : null;
  const historyAgeSeconds = historyCheckedAt ? Math.max(0, Math.floor((historyFreshnessNow - historyCheckedAt.getTime()) / 1000)) : null;
  const historyIsStale = historyAgeSeconds !== null && historyAgeSeconds > (historyRefreshSeconds || 300) * 2;
  const contractsAgeSeconds = contractsUpdatedAt ? Math.max(0, Math.floor((contractsFreshnessNow - contractsUpdatedAt.getTime()) / 1000)) : null;
  const contractsIsStale = contractsAgeSeconds !== null && contractsAgeSeconds >= (contractsRefreshSeconds > 0 ? contractsRefreshSeconds * 2 : 86400);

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

  const loadExpiry = useCallback(async ({ silent = false } = {}) => {
    if (expiryRefreshInFlightRef.current) return;
    expiryRefreshInFlightRef.current = true;
    if (silent) setExpiryRefreshing(true);
    else { setExpiryLoading(true); setError(''); }
    setExpiryRefreshError('');
    try {
      const query = new URLSearchParams({ provider });
      if (expiry) query.set('expiry', expiry);
      const response = await fetch(`${API}/api/options/expiry/?${query}`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Expiry analytics unavailable.');
      setExpiryData(data);
      setExpiryUpdatedAt(new Date());
      setExpiryFreshnessNow(Date.now());
    } catch (err) {
      setExpiryRefreshError(err.message || 'Expiry analytics refresh failed.');
      if (!expiryData) setError(err.message || 'Expiry analytics unavailable.');
    } finally {
      expiryRefreshInFlightRef.current = false;
      if (silent) setExpiryRefreshing(false);
      else setExpiryLoading(false);
    }
  }, [provider, expiry, expiryData]);

  async function loadAlerts() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to create and manage personal smart alerts.'); return; }
    try { const response = await fetch(`${API}/api/options/alerts/`, { headers: { Authorization: `Token ${token}` } }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Unable to load alerts.'); setAlerts(data); } catch (err) { setError(err.message); }
  }

  async function loadAlertEvents() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setAlertEvents([]); return; }
    try {
      const response = await fetch(`${API}/api/options/alerts/events/?limit=50`, { headers: { Authorization: `Token ${token}` } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load alert history.');
      setAlertEvents(data);
    } catch (err) { setError(err.message); }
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
    try { const response = await fetch(`${API}/api/options/alerts/check/`, { method: 'POST', headers: { Authorization: `Token ${token}` } }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Alert check failed.'); setAlertResults(data.results || []); await loadAlerts(); await loadAlertEvents(); } catch (err) { setError(err.message); }
  }

  async function deleteAlert(id) {
    const token = localStorage.getItem('tradex_token');
    try { const response = await fetch(`${API}/api/options/alerts/${id}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } }); if (!response.ok && response.status !== 204) throw new Error('Unable to delete alert.'); await loadAlerts(); } catch (err) { setError(err.message); }
  }

  async function loadRiskPolicy() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to load your personal risk controls.'); return; }
    try {
      const response = await fetch(API + '/api/options/risk/settings/', { headers: { Authorization: 'Token ' + token } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load risk settings.');
      setRiskPolicy(Object.fromEntries(Object.entries(data.settings).map(([key,value]) => [
        key, typeof value === 'boolean' ? value : value == null ? '' : String(value),
      ])));
      setRiskContext(data.context);
    } catch (err) { setError(err.message); }
  }


  async function loadRiskPresets() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setRiskPresets([]); return; }
    setRiskPresetsLoading(true);
    try {
      const response = await fetch(API + '/api/options/risk/presets/', { headers: { Authorization: 'Token ' + token } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load saved risk presets.');
      setRiskPresets(data.results || []);
    } catch (err) { setError(err.message); }
    finally { setRiskPresetsLoading(false); }
  }

  function riskPresetPayload() {
    const optional = ['max_daily_loss', 'max_weekly_loss', 'max_trades_per_day', 'max_exposure'];
    const integer = ['default_lot_size', 'max_trades_per_day', 'cooldown_minutes'];
    const settings = {};
    Object.entries(riskPolicy).forEach(([key, value]) => {
      if (value === '' && optional.includes(key)) settings[key] = null;
      else if (key === 'kill_switch_enabled') settings[key] = Boolean(value);
      else if (integer.includes(key)) settings[key] = Number(value);
      else settings[key] = String(value);
    });
    return settings;
  }

  async function saveRiskPreset(event) {
    event.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to save personal risk presets.'); return; }
    const name = riskPresetName.trim();
    if (!name) { setError('Enter a name for this risk preset.'); return; }
    setRiskPresetSaving(true); setError('');
    try {
      const editing = editingRiskPreset !== null;
      const response = await fetch(API + (editing ? '/api/options/risk/presets/' + editingRiskPreset + '/' : '/api/options/risk/presets/'), {
        method: editing ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify({ name, settings: riskPresetPayload() }),
      });
      const data = response.status === 204 ? {} : await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save risk preset.');
      setRiskPresetName(''); setEditingRiskPreset(null);
      await loadRiskPresets();
    } catch (err) { setError(err.message); }
    finally { setRiskPresetSaving(false); }
  }

  function editRiskPreset(preset) {
    setEditingRiskPreset(preset.id);
    setRiskPresetName(preset.name);
    setRiskPolicy(current => ({ ...current, ...Object.fromEntries(Object.entries(preset.settings || {}).map(([key, value]) => [key, typeof value === 'boolean' ? value : value == null ? '' : String(value)])) }));
  }

  async function applyRiskPreset(preset) {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to apply personal risk presets.'); return; }
    setError('');
    try {
      const response = await fetch(API + '/api/options/risk/presets/' + preset.id + '/apply/', {
        method: 'POST', headers: { Authorization: 'Token ' + token },
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to apply risk preset.');
      setRiskPolicy(Object.fromEntries(Object.entries(data.settings).map(([key, value]) => [key, typeof value === 'boolean' ? value : value == null ? '' : String(value)])));
      setRiskContext(data.context);
      setRiskForm(current => ({ ...current, risk_percent: String(data.settings.risk_percent), lot_size: String(data.settings.default_lot_size) }));
    } catch (err) { setError(err.message); }
  }

  async function deleteRiskPreset(preset) {
    const token = localStorage.getItem('tradex_token');
    if (!token || !window.confirm('Delete the saved preset "' + preset.name + '"?')) return;
    try {
      const response = await fetch(API + '/api/options/risk/presets/' + preset.id + '/', { method: 'DELETE', headers: { Authorization: 'Token ' + token } });
      if (!response.ok && response.status !== 204) {
        const data = await response.json();
        throw new Error(data.detail || 'Unable to delete risk preset.');
      }
      if (editingRiskPreset === preset.id) { setEditingRiskPreset(null); setRiskPresetName(''); }
      await loadRiskPresets();
    } catch (err) { setError(err.message); }
  }


  async function loadStrategyRiskBudgets() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setStrategyRiskBudgets([]); return; }
    try {
      const response = await fetch(API + '/api/options/risk/strategy-budgets/', { headers: { Authorization: 'Token ' + token } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to load strategy risk budgets.');
      setStrategyRiskBudgets(data.results || []);
    } catch (err) { setError(err.message); }
  }

  async function saveStrategyRiskBudget(event) {
    event.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to manage strategy risk budgets.'); return; }
    setStrategyBudgetSaving(true); setError('');
    try {
      const editing = editingStrategyBudget !== null;
      const payload = {
        strategy_id: strategyBudgetForm.strategy_id,
        risk_percent: Number(strategyBudgetForm.risk_percent),
        max_daily_loss: strategyBudgetForm.max_daily_loss === '' ? null : Number(strategyBudgetForm.max_daily_loss),
        max_open_trades: strategyBudgetForm.max_open_trades === '' ? null : Number(strategyBudgetForm.max_open_trades),
        enabled: strategyBudgetForm.enabled,
      };
      const response = await fetch(API + (editing ? '/api/options/risk/strategy-budgets/' + editingStrategyBudget + '/' : '/api/options/risk/strategy-budgets/'), {
        method: editing ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify(editing ? { risk_percent: payload.risk_percent, max_daily_loss: payload.max_daily_loss, max_open_trades: payload.max_open_trades, enabled: payload.enabled } : payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save strategy risk budget.');
      setEditingStrategyBudget(null);
      setStrategyBudgetForm({ strategy_id: 'long_call', risk_percent: '1', max_daily_loss: '', max_open_trades: '', enabled: true });
      await loadStrategyRiskBudgets();
    } catch (err) { setError(err.message); }
    finally { setStrategyBudgetSaving(false); }
  }

  function editStrategyRiskBudget(item) {
    setEditingStrategyBudget(item.id);
    setStrategyBudgetForm({
      strategy_id: item.strategy_id, risk_percent: String(item.risk_percent),
      max_daily_loss: item.max_daily_loss == null ? '' : String(item.max_daily_loss),
      max_open_trades: item.max_open_trades == null ? '' : String(item.max_open_trades),
      enabled: item.enabled,
    });
  }

  async function deleteStrategyRiskBudget(item) {
    const token = localStorage.getItem('tradex_token');
    if (!token || !window.confirm('Delete risk budget for "' + item.strategy_id + '"?')) return;
    try {
      const response = await fetch(API + '/api/options/risk/strategy-budgets/' + item.id + '/', { method: 'DELETE', headers: { Authorization: 'Token ' + token } });
      if (!response.ok && response.status !== 204) throw new Error('Unable to delete strategy risk budget.');
      if (editingStrategyBudget === item.id) setEditingStrategyBudget(null);
      await loadStrategyRiskBudgets();
    } catch (err) { setError(err.message); }
  }

  async function saveRiskPolicy(event) {
    event?.preventDefault();
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to save your personal risk controls.'); return; }
    setRiskPolicySaving(true); setError('');
    try {
      const numeric = ['risk_percent','default_lot_size','cooldown_minutes'];
      const optionalNumeric = ['max_daily_loss','max_weekly_loss','max_trades_per_day','max_exposure'];
      const payload = { kill_switch_enabled: riskPolicy.kill_switch_enabled };
      numeric.forEach(key => { payload[key] = Number(riskPolicy[key]); });
      optionalNumeric.forEach(key => { payload[key] = riskPolicy[key] === '' ? null : Number(riskPolicy[key]); });
      const response = await fetch(API + '/api/options/risk/settings/', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Unable to save risk controls.');
      setRiskPolicy(Object.fromEntries(Object.entries(data.settings).map(([key,value]) => [
        key, typeof value === 'boolean' ? value : value == null ? '' : String(value),
      ])));
      setRiskContext(data.context);
      setRiskForm({...riskForm, risk_percent: String(data.settings.risk_percent), lot_size: String(data.settings.default_lot_size)});
    } catch (err) { setError(err.message); }
    finally { setRiskPolicySaving(false); }
  }

  async function calculateRisk() {
    const token = localStorage.getItem('tradex_token');
    if (!token) { setError('Sign in to calculate risk using your saved policy.'); return; }
    setRiskResult(null); setError('');
    try {
      const payload = {
        side: riskForm.side,
        capital: Number(riskForm.capital),
        risk_percent: Number(riskForm.risk_percent),
        entry: Number(riskForm.entry),
        stop_loss: Number(riskForm.stop_loss),
        lot_size: Number(riskForm.lot_size),
        ...(riskStrategyId ? { strategy_id: riskStrategyId } : {}),
      };
      const response = await fetch(API + '/api/options/risk/calculate/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Token ' + token },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Risk calculation failed.');
      setRiskResult(data);
      setRiskContext(data.guard_context || riskContext);
    } catch (err) { setError(err.message); }
  }

  async function calculateCalendarDiagonal() {
    setCalendarSpreadLoading(true);
    setCalendarSpreadResult(null);
    setError('');
    try {
      const center = Number(calendarSpreadForm.spot || chain?.spot || 0);
      if (!Number.isFinite(center) || center <= 0) throw new Error('Enter a valid underlying spot or load a live option chain.');
      const legs = [
        {
          expiry: calendarSpreadForm.near_expiry,
          option_type: calendarSpreadForm.near_option_type,
          side: calendarSpreadForm.near_side,
          strike: Number(calendarSpreadForm.near_strike),
          entry_premium: Number(calendarSpreadForm.near_entry_premium),
          quantity: Number(calendarSpreadForm.near_quantity),
          implied_volatility_percent: Number(calendarSpreadForm.near_iv_percent),
        },
        {
          expiry: calendarSpreadForm.far_expiry,
          option_type: calendarSpreadForm.far_option_type,
          side: calendarSpreadForm.far_side,
          strike: Number(calendarSpreadForm.far_strike),
          entry_premium: Number(calendarSpreadForm.far_entry_premium),
          quantity: Number(calendarSpreadForm.far_quantity),
          implied_volatility_percent: Number(calendarSpreadForm.far_iv_percent),
        },
      ];
      const spotScenarios = Array.from({ length: 41 }, (_, index) => Number((center * (0.8 + index * 0.01)).toFixed(4)));
      const response = await fetch(`${API}/api/options/strategy/calendar-diagonal/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_date: calendarSpreadForm.target_date,
          risk_free_rate_percent: Number(calendarSpreadForm.risk_free_rate_percent),
          charges: Number(calendarSpreadForm.charges),
          spot_scenarios: spotScenarios,
          legs,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Calendar/diagonal strategy analysis failed.');
      setCalendarSpreadResult(data);
    } catch (err) { setError(err.message); }
    finally { setCalendarSpreadLoading(false); }
  }

  async function calculatePayoff() {
    setPayoff(null); setPayoffRisk(null); setError('');
    try {
      const center = Number(scenario || chain?.spot || 0);
      const response = await fetch(`${API}/api/options/strategy/payoff/`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ legs: legs.map(item => ({ ...item, strike: Number(item.strike), premium: Number(item.premium), quantity: Number(item.quantity) })), expiry_spots: [center * .95, center * .975, center, center * 1.025, center * 1.05] }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || 'Payoff calculation failed.');
      setPayoff(data.scenarios);
      setPayoffRisk(data.risk_profile || null);
    } catch (err) { setError(err.message); }
  }

  useEffect(() => {
    try { localStorage.setItem('tradex_portfolio_risk_refresh_seconds', String(portfolioRiskRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [portfolioRiskRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'portfolio' || provider !== 'upstox' || portfolioRiskRefreshSeconds === 0) return undefined;
    refreshBrokerRisk({ silent: true });
    const timer = window.setInterval(() => refreshBrokerRisk({ silent: true }), portfolioRiskRefreshSeconds * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, portfolioRiskRefreshSeconds]);

  useEffect(() => {
    if (!portfolioRiskCheckedAt) return undefined;
    const timer = window.setInterval(() => setPortfolioRiskFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [portfolioRiskCheckedAt]);

  useEffect(() => {
    if (tab === 'scanner') loadSavedScans();
    if (tab === 'risk') { loadRiskPolicy(); loadRiskPresets(); loadStrategyRiskBudgets(); loadStrategyPresets(); }
    if (tab === 'margin' && provider === 'upstox') loadMarginContracts();
    if (tab === 'history' && provider === 'upstox') refreshHistory();
    if (tab === 'strategy') loadStrategyPresets();
    if (tab === 'journal') { loadOptionJournal(); loadStrategyPresets(); loadPaperSignals(); }
    if (tab === 'fills' && provider === 'upstox') { loadLocalBrokerFills(); loadOptionJournal(); }
    if (tab === 'paper') loadPaperSignals();
    if (tab === 'contracts' && provider === 'upstox') loadContracts();
  }, [tab, provider]);

  useEffect(() => {
    setContractsRefreshSeconds(current => normalizeContractMasterRefreshInterval(current));
    setHistoryRefreshSeconds(current => normalizeMarketWidgetRefreshInterval(current, provider));
  }, [provider]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_history_refresh_seconds', String(historyRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [historyRefreshSeconds]);

  useEffect(() => {
    if (tab !== 'history' || provider !== 'upstox' || historyRefreshSeconds === 0) return undefined;
    const timer = window.setInterval(() => refreshHistory({ silent: true }), historyRefreshSeconds * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, historyRefreshSeconds, refreshHistory]);

  useEffect(() => {
    if (!historyCheckedAt) return undefined;
    const timer = window.setInterval(() => setHistoryFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [historyCheckedAt]);

  useEffect(() => {
    try { localStorage.setItem('tradex_options_contracts_refresh_seconds', String(contractsRefreshSeconds)); }
    catch { /* Browser storage may be disabled. */ }
  }, [contractsRefreshSeconds]);

  useEffect(() => {
    if (provider !== 'upstox') {
      setContracts(null);
      setContractsUpdatedAt(null);
      setContractsRefreshError('');
    }
  }, [provider]);

  useEffect(() => {
    if (tab !== 'contracts' || provider !== 'upstox' || contractsRefreshSeconds === 0 || !contracts) return undefined;
    const timer = window.setInterval(() => loadContracts({ silent: true }), contractsRefreshSeconds * 1000);
    return () => window.clearInterval(timer);
  }, [tab, provider, expiry, contractsRefreshSeconds, contracts, loadContracts]);

  useEffect(() => {
    if (!contractsUpdatedAt) return undefined;
    const timer = window.setInterval(() => setContractsFreshnessNow(Date.now()), 10000);
    return () => window.clearInterval(timer);
  }, [contractsUpdatedAt]);

  useEffect(() => {
    if (tab !== 'alerts') return undefined;
    loadAlerts();
    loadAlertEvents();
    const timer = setInterval(checkAlerts, 30000);
    return () => clearInterval(timer);
  }, [tab, provider]);

  const rows = chain?.chain || [];
  const selected = useMemo(() => rows.find(row => row.strike === chain?.atm_strike) || rows[0], [rows, chain]);
  const filteredRows = useMemo(() => {
    if (chainWindow === 'all' || !chain) return rows;
    const atmIndex = rows.findIndex(row => row.strike === chain.atm_strike);
    if (atmIndex < 0) return rows;
    const radius = Number(chainWindow);
    return rows.slice(Math.max(0, atmIndex - radius), atmIndex + radius + 1);
  }, [rows, chain, chainWindow]);
  const liveRows = useMemo(() => filteredRows.map(row => ({
    ...row,
    call: overlayQuoteWithLiveTick(row.call, liveTicks[row.call?.instrument_key]),
    put: overlayQuoteWithLiveTick(row.put, liveTicks[row.put?.instrument_key]),
  })), [filteredRows, liveTicks]);
  const liveOptionTickCount = liveRows.reduce((count, row) =>
    count + (row.call?.live_source === 'UPSTOX_V3' ? 1 : 0) + (row.put?.live_source === 'UPSTOX_V3' ? 1 : 0), 0);
  const active = provider === 'upstox'
    ? (liveFeedStatus === 'LIVE' && liveOptionTickCount ? 'UPSTOX V3 LIVE CONTRACTS' : 'UPSTOX SNAPSHOT · NO FRESH CONTRACT TICKS')
    : 'YAHOO FINANCE · OPTIONS UNAVAILABLE';

  return <div className="options-terminal">
    <div className="options-hero">
      <div><span className="options-eyebrow">TRADEX / DERIVATIVES</span><h2>NIFTY Options Terminal</h2><p>Broker-sourced option chain, Greeks, payoff analysis and explainable AI recommendations.</p></div>
      <div className="options-source"><i className={chain ? 'source-dot' : 'source-dot offline'}/><span>{active}</span><small>{chain ? `As of ${new Date(chain.retrieved_at).toLocaleTimeString('en-IN')}` : provider === 'yahoo' ? 'Unavailable on Yahoo' : 'Waiting for provider'}</small></div>
    </div>

    <div className="options-tabs">
      {['chain','scanner','contracts','history','greeks','strategy','charges','expiry','risk','margin','portfolio','correlation','fills','journal','paper','alerts','ai'].map(item => <button key={item} className={tab === item ? 'active' : ''} onClick={() => setTab(item)}>{item === 'ai' ? 'AI Assistant' : item === 'chain' ? 'Option Chain' : item === 'scanner' ? 'Options Scanner' : item === 'contracts' ? 'Contracts' : item === 'history' ? 'Chain History' : item === 'greeks' ? 'Greeks' : item === 'strategy' ? 'Strategy Builder' : item === 'charges' ? 'Charges' : item === 'expiry' ? 'Expiry & Volatility' : item === 'risk' ? 'Risk Manager' : item === 'margin' ? 'Broker Margin' : item === 'portfolio' ? 'Portfolio Greeks' : item === 'correlation' ? 'Correlation' : item === 'fills' ? 'Broker Fills' : item === 'journal' ? 'Trade Journal' : item === 'paper' ? 'Paper Tracker' : item === 'alerts' ? 'Smart Alerts' : 'Risk Manager'}</button>)}
    </div>

    {error && <div className="options-error">{error}</div>}
    {tab === 'chain' && chainRefreshError && chain && <div className="options-refresh-warning">Refresh failed; showing last successful option-chain snapshot. {chainRefreshError}</div>}
    {tab === 'expiry' && expiryRefreshError && expiryData && <div className="options-refresh-warning">Refresh failed; showing the last successful expiry analytics. {expiryRefreshError}</div>}
    {tab === 'scanner' && scannerRefreshError && scannerData && <div className="options-refresh-warning">Refresh failed; showing the last successful scanner results. {scannerRefreshError}</div>}
    {tab === 'contracts' && contractsRefreshError && contracts && <div className="options-refresh-warning">Contract master refresh failed; showing the last validated Upstox snapshot. {contractsRefreshError}</div>}
    {tab === 'history' && historyRefreshError && historyData && <div className="options-refresh-warning">History refresh failed; showing the last successful archive view. {historyRefreshError}</div>}
    {loading && <div className="options-empty">Loading data from {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'}…</div>}

    {tab === 'scanner' && <>
      <div className="options-toolbar">
        <label>Saved scan <select defaultValue="" onChange={e => applySavedScanner(e.target.value)}><option value="">Choose saved configuration</option>{savedScans.map(scan => <option key={scan.id} value={scan.id}>{scan.name}</option>)}</select></label>
        <label>Scan type <select value={scannerType} onChange={e => setScannerType(e.target.value)}>
          <option value="all">All liquid contracts</option>
          <option value="call_momentum">CE momentum</option>
          <option value="put_momentum">PE momentum</option>
          <option value="high_activity">High activity</option>
          <option value="oi_build_up">Positive OI build-up</option>
          <option value="volatility">IV available</option>
          <option value="near_atm">Near ATM</option>
          <option value="high_iv">High IV</option>
          <option value="low_iv">Low IV</option>
          <option value="oi_unwinding">OI unwinding</option>
          <option value="volume_surge">Volume/OI surge</option>
        </select></label>
        <label>Minimum OI <input type="number" min="0" value={scannerMinOi} onChange={e => setScannerMinOi(e.target.value)} /></label>
        <label>Minimum volume <input type="number" min="0" value={scannerMinVolume} onChange={e => setScannerMinVolume(e.target.value)} /></label>
        <label>Max spread % <input type="number" min="0.01" step="0.1" value={scannerMaxSpread} onChange={e => setScannerMaxSpread(e.target.value)} /></label>
        <label>Max ATM distance % <input type="number" min="0.01" step="0.1" value={scannerMaxAtmDistance} onChange={e => setScannerMaxAtmDistance(e.target.value)} /></label>
        <label>High IV min <input type="number" min="0" step="0.1" value={scannerMinIv} onChange={e => setScannerMinIv(e.target.value)} /></label>
        <label>Low IV max <input type="number" min="0" step="0.1" value={scannerMaxIv} onChange={e => setScannerMaxIv(e.target.value)} /></label>
        <label>Volume/OI min <input type="number" min="0" step="0.05" value={scannerMinVolumeOiRatio} onChange={e => setScannerMinVolumeOiRatio(e.target.value)} /></label>
        <label>Min score <input type="number" min="0" step="0.5" value={scannerMinScore} onChange={e => setScannerMinScore(e.target.value)} /></label>
        <label>Activity weight <input type="number" min="0" step="0.5" value={scannerActivityWeight} onChange={e => setScannerActivityWeight(e.target.value)} /></label>
        <label>OI-change weight <input type="number" min="0" step="0.1" value={scannerOiWeight} onChange={e => setScannerOiWeight(e.target.value)} /></label>
        <label>IV bonus <input type="number" min="0" step="0.5" value={scannerIvBonus} onChange={e => setScannerIvBonus(e.target.value)} /></label>
        <label>Auto refresh <select value={scannerRefreshSeconds} onChange={e => setScannerRefreshSeconds(normalizeMarketWidgetRefreshInterval(e.target.value, provider))}>{MARKET_WIDGET_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 300}>{value === 0 ? 'Off' : value / 60 + ' min'}</option>)}</select></label>
        <button onClick={() => loadScanner()} disabled={scannerLoading || scannerRefreshing || provider !== 'upstox'}>{scannerLoading || scannerRefreshing ? 'Scanning…' : 'Run live scan'}</button>
        {scannerUpdatedAt && <small className={'options-chain-freshness ' + (scannerFreshness.isStale ? 'stale' : '')}>{scannerFreshness.isStale ? 'STALE' : 'UPDATED'} · {scannerFreshness.ageSeconds ?? '—'}s</small>}
        <label>Save as <input maxLength="64" value={savedScanName} onChange={e => setSavedScanName(e.target.value)} placeholder="e.g. Morning CE" /></label>
        <button onClick={saveScannerConfig} disabled={savedScanLoading}>{savedScanLoading ? 'Saving…' : 'Save scan'}</button>
        {savedScans.map(scan => <button key={scan.id} className="secondary" onClick={() => deleteSavedScanner(scan.id)}>Delete {scan.name}</button>)}
      </div>
      {provider !== 'upstox' && <div className="options-empty">Yahoo Finance does not provide this NSE option-chain scanner. Switch to Upstox; no substitute data is shown.</div>}
      {scannerData && <>
        <div className="options-kpis">
          <div><small>LIVE CONTRACTS</small><b>{scannerData.count}</b></div>
          <div><small>EXPIRY</small><b>{scannerData.expiry || '—'}</b></div>
          <div><small>NIFTY SPOT</small><b>{fmt(scannerData.spot)}</b></div>
          <div><small>STALE REJECTED</small><b>{fmt(scannerData.rejected_contracts?.stale_quote)}</b></div>
          <div><small>SPREAD REJECTED</small><b>{fmt(scannerData.rejected_contracts?.spread)}</b></div>
        </div>
        <div className="options-table-wrap"><table className="options-table">
          <thead><tr><th>RANK</th><th>TYPE</th><th>STRIKE</th><th>BID</th><th>ASK</th><th>SPREAD %</th><th>VOLUME</th><th>OI</th><th>OI CHANGE %</th><th>IV</th><th>DELTA</th><th>SCORE</th><th>QUOTE AGE</th></tr></thead>
          <tbody>{scannerData.results.map((item,index) => <tr key={item.instrument_key}>
            <td>{index+1}</td><td>{item.option_type}</td><td>{fmt(item.strike)}</td>
            <td>{money(item.bid)}</td><td>{money(item.ask)}</td><td>{fmt(item.spread_percent)}</td>
            <td>{fmt(item.volume)}</td><td>{fmt(item.open_interest)}</td><td>{fmt(item.oi_change_percent)}</td>
            <td>{fmt(item.iv)}</td><td>{fmt(item.delta)}</td><td>{fmt(item.score)}</td><td>{fmt(item.quote_age_seconds)}s</td>
          </tr>)}</tbody>
        </table></div>
        <p className="options-disclaimer">{scannerData.method} {scannerData.disclaimer}</p>
      </>}
    </>}

    {tab === 'chain' && <>
      <div className="options-toolbar">
        <label>Underlying <b>NIFTY 50</b></label>
        <label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="YYYY-MM-DD (blank = nearest)" /></label>
        <label>Strike range <select value={chainWindow} onChange={e=>setChainWindow(e.target.value)}><option value="all">All strikes</option><option value="5">ATM ± 5</option><option value="10">ATM ± 10</option><option value="20">ATM ± 20</option></select></label>
        <label>Auto refresh <select value={chainRefreshSeconds} onChange={e => setChainRefreshSeconds(normalizeMarketWidgetRefreshInterval(e.target.value, provider))}>{MARKET_WIDGET_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 300}>{value === 0 ? 'Off' : value / 60 + ' min'}</option>)}</select></label>
        <button onClick={() => loadChain()} disabled={loading || chainRefreshing}>Refresh chain</button>
        {chainUpdatedAt && <small className={'options-chain-freshness ' + (chainFreshness.isStale ? 'stale' : '')}>{chainFreshness.isStale ? 'STALE' : 'UPDATED'} · {chainFreshness.ageSeconds ?? '—'}s</small>}
        <button onClick={exportChainCsv} disabled={!chain?.chain?.length}>Export CSV</button>
        <button onClick={()=>setTab('contracts')}>Contract specs</button>
      </div>
      {chain && <>
        <div className="options-kpis">
          <div><small>NIFTY SPOT</small><b>{fmt(chain.spot)}</b></div>
          <div><small>ATM STRIKE</small><b>{fmt(chain.atm_strike)}</b></div>
          <div><small>PUT/CALL RATIO</small><b>{fmt(chain.analytics?.pcr)}</b></div>
          <div><small>MAX PAIN</small><b>{fmt(chain.analytics?.max_pain)}</b></div>
          <div><small>EXPIRY</small><b>{chain.expiry}</b></div>
        </div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th colSpan="12">CALL OPTIONS</th><th className="strike-col">STRIKE</th><th colSpan="12">PUT OPTIONS</th></tr><tr><th>LTP</th><th>CHG</th><th>BID</th><th>ASK</th><th>VOL</th><th>OI</th><th>OI Δ</th><th>IV</th><th>DELTA</th><th>GAMMA</th><th>THETA</th><th>VEGA</th><th className="strike-col">PRICE</th><th>VEGA</th><th>THETA</th><th>GAMMA</th><th>DELTA</th><th>IV</th><th>OI</th><th>OI Δ</th><th>VOL</th><th>BID</th><th>ASK</th><th>CHG</th><th>LTP</th></tr></thead><tbody>{liveRows.map(row => <tr key={row.strike} className={row.strike === chain.atm_strike ? 'atm' : ''}><td>{fmt(row.call.ltp)}</td><td>{fmt(row.call.change)}</td><td>{fmt(row.call.bid)}</td><td>{fmt(row.call.ask)}</td><td>{fmt(row.call.volume)}</td><td>{fmt(row.call.oi)}</td><td>{fmt(row.call.change_oi)}</td><td>{fmt(row.call.iv)}</td><td>{fmt(row.call.delta)}</td><td>{fmt(row.call.gamma)}</td><td>{fmt(row.call.theta)}</td><td>{fmt(row.call.vega)}</td><td className="strike-col">{fmt(row.strike)}</td><td>{fmt(row.put.vega)}</td><td>{fmt(row.put.theta)}</td><td>{fmt(row.put.gamma)}</td><td>{fmt(row.put.delta)}</td><td>{fmt(row.put.iv)}</td><td>{fmt(row.put.oi)}</td><td>{fmt(row.put.change_oi)}</td><td>{fmt(row.put.volume)}</td><td>{fmt(row.put.bid)}</td><td>{fmt(row.put.ask)}</td><td>{fmt(row.put.change)}</td><td>{fmt(row.put.ltp)}</td></tr>)}</tbody></table></div>
        <p className="options-footnote">Highest call OI: {fmt(chain.analytics?.highest_call_oi_strike)} · Highest put OI: {fmt(chain.analytics?.highest_put_oi_strike)}. Live V3 fields override the REST chain only when the exact contract tick is received within 30 seconds; otherwise the broker snapshot remains visible. To receive live option ticks, add the exact contract instrument keys from Contract Specs to TRADEX_STREAM_INSTRUMENT_KEYS in the private root .env and restart the worker. Data is never fabricated.</p>
      </>}
      {!chain && !loading && <div className="options-empty">No option-chain data is available from this provider. Yahoo Finance does not provide this supported NIFTY chain integration.</div>}
    </>}

    {tab === 'contracts' && <>
      <div className="options-toolbar">
        <label>Underlying <b>NIFTY 50</b></label>
        <label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="Blank = all available expiries"/></label>
        <label>Auto refresh <select value={contractsRefreshSeconds} onChange={e => setContractsRefreshSeconds(normalizeContractMasterRefreshInterval(e.target.value))}>{CONTRACT_MASTER_REFRESH_OPTIONS.map(value => <option key={value} value={value}>{contractRefreshLabel(value)}</option>)}</select></label>
        <button onClick={() => loadContracts()} disabled={contractsLoading || contractsRefreshing || provider !== 'upstox'}>{contractsLoading || contractsRefreshing ? 'Refreshing…' : 'Refresh contract master'}</button>
        {contractsUpdatedAt && <small className={'options-chain-freshness ' + (contractsIsStale ? 'stale' : '')}>{contractsIsStale ? 'STALE' : 'UPDATED'} · {contractsAgeSeconds >= 3600 ? Math.floor(contractsAgeSeconds / 3600) + 'h' : Math.floor(contractsAgeSeconds / 60) + 'm'}</small>}
      </div>
      {provider !== 'upstox' && <div className="options-empty">Yahoo Finance does not provide this supported NIFTY derivatives contract master. Switch to Upstox; no substitute contract specifications are shown.</div>}
      <div className="options-empty">Lot size, tick size and freeze quantity are read from the broker contract master on each refresh. Use the current specifications; do not use old lot sizes for new expiries.</div>
      {contracts && <>
        <div className="options-kpis"><div><small>VALID CONTRACTS</small><b>{fmt(contracts.count)}</b></div><div><small>REJECTED ROWS</small><b>{fmt(contracts.rejected_rows)}</b></div><div><small>EXPIRY FILTER</small><b>{contracts.expiry_filter || 'All upcoming'}</b></div><div><small>SOURCE</small><b>{contracts.source.toUpperCase()}</b></div></div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th>TRADING SYMBOL</th><th>EXPIRY</th><th>TYPE</th><th>STRIKE</th><th>LOT SIZE</th><th>MINIMUM LOT</th><th>TICK SIZE</th><th>FREEZE QTY</th><th>INSTRUMENT KEY</th></tr></thead><tbody>{contracts.contracts.map(item=><tr key={item.instrument_key}><td>{item.trading_symbol}</td><td>{item.expiry}</td><td>{item.instrument_type}</td><td>{fmt(item.strike_price)}</td><td>{fmt(item.lot_size)}</td><td>{fmt(item.minimum_lot)}</td><td>{fmt(item.tick_size)}</td><td>{fmt(item.freeze_quantity)}</td><td className="mono">{item.instrument_key}</td></tr>)}</tbody></table></div>
        <p className="options-footnote">{contracts.disclaimer}</p>
      </>}
      {!contracts && !contractsLoading && <div className="options-empty">No broker contract master is available. Yahoo Finance does not provide this supported NIFTY derivatives contract feed.</div>}
    </>}

    {tab === 'history' && <>
      <div className="options-toolbar strategy-inputs">
        <label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="YYYY-MM-DD (optional)"/></label>
        <label>Contract strike <input type="number" value={historyFilter.strike} onChange={e => setHistoryFilter({...historyFilter,strike:e.target.value})} placeholder="Blank = all snapshots"/></label>
        <label>Option <select value={historyFilter.option_type} onChange={e => setHistoryFilter({...historyFilter,strike:historyFilter.strike,option_type:e.target.value})}><option>CE</option><option>PE</option></select></label>
        <label>Auto refresh <select value={historyRefreshSeconds} onChange={e => setHistoryRefreshSeconds(normalizeMarketWidgetRefreshInterval(e.target.value, provider))}>{MARKET_WIDGET_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 300}>{value === 0 ? 'Off' : value / 60 + ' min'}</option>)}</select></label>
        <button onClick={() => refreshHistory()} disabled={historyLoading || historyRefreshing || provider !== 'upstox'}>{historyLoading || historyRefreshing ? 'Refreshing…' : 'Capture & refresh archive'}</button>
        {historyCheckedAt && <small className={'options-chain-freshness ' + (historyIsStale ? 'stale' : '')}>{historyIsStale ? 'STALE' : 'CHECKED'} · {historyAgeSeconds >= 60 ? Math.floor(historyAgeSeconds / 60) + 'm' : historyAgeSeconds + 's'}</small>}
      </div>
      {provider !== 'upstox' && <div className="options-empty">Yahoo Finance does not provide this archived Upstox option-chain history. Switch to Upstox; no substitute or synthetic history is shown.</div>}
      {historyLoading && !historyData && <div className="options-empty">Loading archived Upstox snapshots…</div>}
      <div className="options-empty">Snapshots are retained only from the moment TradeX starts receiving real Upstox option-chain responses. This is not a complete exchange backfill. Yahoo option history is not substituted.</div>
      {historyData?.kind === 'CONTRACT_HISTORY' ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CAPTURED AT</th><th>SPOT</th><th>STRIKE</th><th>TYPE</th><th>PREMIUM</th><th>BID</th><th>ASK</th><th>OI</th><th>IV</th><th>VOLUME</th></tr></thead><tbody>{(historyData.points || []).map((point,index)=><tr key={index}><td>{new Date(point.captured_at).toLocaleString('en-IN')}</td><td>{fmt(point.spot)}</td><td>{fmt(point.strike)}</td><td>{point.option_type}</td><td>{fmt(point.premium)}</td><td>{fmt(point.bid)}</td><td>{fmt(point.ask)}</td><td>{fmt(point.oi)}</td><td>{fmt(point.iv)}</td><td>{fmt(point.volume)}</td></tr>)}</tbody></table></div>
        : historyData ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CAPTURED AT</th><th>EXPIRY</th><th>SPOT</th><th>ATM IV</th><th>STRIKES</th></tr></thead><tbody>{(historyData.snapshots || []).map(item=><tr key={item.id}><td>{new Date(item.captured_at).toLocaleString('en-IN')}</td><td>{item.expiry}</td><td>{fmt(item.spot)}</td><td>{item.atm_iv == null ? '—' : (item.atm_iv*100).toFixed(2)+'%'}</td><td>{item.strike_count}</td></tr>)}</tbody></table></div> : <div className="options-empty">No archived snapshots are available yet.</div>}
    </>}

    {tab === 'greeks' && <>
      <div className="options-kpis">
        <div><small>ATM CALL DELTA</small><b>{fmt(selected?.call?.delta)}</b></div><div><small>ATM CALL GAMMA</small><b>{fmt(selected?.call?.gamma)}</b></div><div><small>ATM CALL THETA</small><b>{fmt(selected?.call?.theta)}</b></div><div><small>ATM CALL VEGA</small><b>{fmt(selected?.call?.vega)}</b></div><div><small>ATM CALL IV</small><b>{fmt(selected?.call?.iv)}</b></div>
      </div>
      <div className="options-empty">Greeks displayed above are broker-returned Upstox values for the ATM call. If unavailable, TradeX leaves the field blank rather than inventing it. The API also exposes Black–Scholes–Merton calculations with explicit assumptions at /api/options/greeks/.</div>
      <div className="options-toolbar"><button onClick={calculateSurface}>Calculate ATM call Greeks sensitivity surface</button></div>
      {greeksSurface && <div className="options-table-wrap"><table className="options-table"><thead><tr><th>IV / SPOT</th>{greeksSurface.spot_scenarios.map(value=><th key={value}>{fmt(value)}</th>)}</tr></thead><tbody>{greeksSurface.surface.map(row=><tr key={row.iv}><td>{(row.iv*100).toFixed(2)}%</td>{row.values.map((cell,index)=><td key={index}>Δ {fmt(cell.delta)}<br/>Γ {fmt(cell.gamma)}<br/>Θ {fmt(cell.theta_per_day)}<br/>V {fmt(cell.vega_per_1pct_iv)}</td>)}</tr>)}</tbody></table></div>}

    </>}

    {tab === 'strategy' && <>
      <div className="options-toolbar"><label>Strategy preset <select value={selectedPreset} onChange={e=>setSelectedPreset(e.target.value)}><option value="">Choose a preset</option>{strategyPresets.map(item=><option key={item.id} value={item.id}>{item.name} · {item.bias}</option>)}</select></label><button onClick={applyStrategyPreset} disabled={!selectedPreset || !chain}>Load preset using current chain prices</button></div>
      <div className="options-toolbar">
        <label>Compare current strategy with <select value={comparisonPreset} onChange={e=>setComparisonPreset(e.target.value)}>{strategyPresets.map(item=><option key={item.id} value={item.id} disabled={item.legs.some(leg=>leg.type==='EQ')}>{item.name}{item.legs.some(leg=>leg.type==='EQ') ? ' · enter stock price manually' : ''}</option>)}</select></label>
        <button onClick={compareStrategies} disabled={!chain || !strategyPresets.length}>Compare expiry payoff and risk</button>
      </div>
      {legs.map((leg,index) => <div className="options-toolbar strategy-inputs" key={index}>
        <label>Leg {index+1} <select value={leg.type} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,type:e.target.value,strike:e.target.value==='EQ'?'':item.strike,premium:e.target.value==='EQ'?'':item.premium}:item))}><option>CE</option><option>PE</option><option value="EQ">Stock / ETF</option></select></label>
        <label>Side <select value={leg.side} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,side:e.target.value}:item))}><option>BUY</option><option>SELL</option></select></label>
        {leg.type !== 'EQ' && <label>Strike <input type="number" value={leg.strike} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,strike:e.target.value}:item))}/></label>}
        <label>{leg.type === 'EQ' ? 'Stock / ETF entry price' : 'Option premium'} <input type="number" min="0.01" step="any" value={leg.premium} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,premium:e.target.value}:item))}/></label>
        <label>Qty <input type="number" min="1" value={leg.quantity} onChange={e => setLegs(legs.map((item,i)=>i===index?{...item,quantity:e.target.value}:item))}/></label>
        {legs.length>1 && <button onClick={()=>setLegs(legs.filter((_,i)=>i!==index))}>Remove leg</button>}
      </div>)}
      <div className="options-toolbar"><label>Expiry spot center <input type="number" value={scenario} onChange={e => setScenario(e.target.value)} placeholder={chain ? String(chain.spot) : 'Enter value'}/></label><button onClick={()=>setLegs([...legs,{type:'PE',side:'BUY',strike:'25800',premium:'100',quantity:'1'}])} disabled={legs.length>=8}>Add option leg</button><button onClick={calculatePayoff}>Calculate payoff</button></div>
      <div className="options-empty">Equity legs use the stock / ETF entry price and share quantity you enter; option legs use premium and contract units. Enter actual broker quotes and match covered-call share quantities to the option contract multiplier yourself. This expiry calculator does not assume a lot size or margin requirement.</div>
      {payoffRisk && <div className="options-kpis">
        <div><small>MAXIMUM PROFIT</small><b className="positive">{payoffRisk.max_profit_unlimited ? 'UNLIMITED' : money(payoffRisk.maximum_profit)}</b></div>
        <div><small>MAXIMUM LOSS</small><b className="negative">{payoffRisk.max_loss_unlimited ? 'UNLIMITED' : money(payoffRisk.maximum_loss)}</b></div>
        <div><small>BREAKEVEN POINTS</small><b>{payoffRisk.breakeven_points?.length ? payoffRisk.breakeven_points.map(value=>fmt(value)).join(' / ') : 'None in non-negative spot range'}</b></div>
        <div><small>RISK / REWARD</small><b>{payoffRisk.risk_reward_ratio == null ? '—' : payoffRisk.risk_reward_ratio}</b></div>
      </div>}
      {payoffRisk && <p className="options-footnote">{payoffRisk.method} {payoffRisk.limitations}</p>}
      {payoff && <div className="options-kpis">{payoff.map(point => <div key={point.spot}><small>EXPIRY SPOT {fmt(point.spot)}</small><b className={point.pnl >= 0 ? 'positive' : 'negative'}>{money(point.pnl)}</b></div>)}</div>}
      {strategyComparison && <section className="panel institution-panel">
        <div className="panel-heading"><div><h3>Expiry strategy comparison</h3><p>Same expiry scenarios · gross values before charges</p></div></div>
        <div className="options-kpis">{strategyComparison.strategies.map(item=><div key={item.name}><small>{item.name.toUpperCase()}</small><b>Max profit: {item.risk_profile.max_profit_unlimited ? 'UNLIMITED' : money(item.risk_profile.maximum_profit)}</b><b className="negative">Max loss: {item.risk_profile.max_loss_unlimited ? 'UNLIMITED' : money(item.risk_profile.maximum_loss)}</b><small>Breakeven: {item.risk_profile.breakeven_points?.length ? item.risk_profile.breakeven_points.map(fmt).join(' / ') : '—'}</small></div>)}</div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th>EXPIRY SPOT</th>{strategyComparison.strategies.map(item=><th key={item.name}>{item.name.toUpperCase()} P&amp;L</th>)}</tr></thead><tbody>{strategyComparison.expiry_spots.map((spot,index)=><tr key={spot}><td>{fmt(spot)}</td>{strategyComparison.strategies.map(item=><td key={item.name} className={item.gross_scenarios[index].pnl>=0?'positive':'negative'}>{money(item.gross_scenarios[index].pnl)}</td>)}</tr>)}</tbody></table></div>
        <p className="options-footnote">{strategyComparison.limitations}</p>
      </section>}
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Calendar &amp; diagonal spread analysis</h3><p>Choose a target date around the near expiry. Expired legs use intrinsic value; unexpired legs are repriced with Black-Scholes-Merton using each leg's supplied IV.</p></div></div>
        <div className="options-toolbar strategy-inputs">
          <label>Target valuation date <input type="date" required value={calendarSpreadForm.target_date} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,target_date:e.target.value})}/></label>
          <label>Underlying spot <input type="number" min="0.01" step="any" value={calendarSpreadForm.spot} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,spot:e.target.value})} placeholder={chain?.spot ? String(chain.spot) : 'Live spot'}/></label>
          <label>Risk-free rate % <input type="number" step="any" value={calendarSpreadForm.risk_free_rate_percent} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,risk_free_rate_percent:e.target.value})}/></label>
          <label>Total charges <input type="number" min="0" step="any" value={calendarSpreadForm.charges} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,charges:e.target.value})}/></label>
        </div>
        <h4>Near-expiry leg</h4>
        <div className="options-toolbar strategy-inputs">
          <label>Expiry <input type="date" required value={calendarSpreadForm.near_expiry} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_expiry:e.target.value})}/></label>
          <label>Type <select value={calendarSpreadForm.near_option_type} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_option_type:e.target.value})}><option value="CE">CE</option><option value="PE">PE</option></select></label>
          <label>Side <select value={calendarSpreadForm.near_side} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_side:e.target.value})}><option value="BUY">BUY</option><option value="SELL">SELL</option></select></label>
          <label>Strike <input type="number" min="0.01" step="any" required value={calendarSpreadForm.near_strike} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_strike:e.target.value})}/></label>
          <label>Entry premium <input type="number" min="0" step="any" required value={calendarSpreadForm.near_entry_premium} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_entry_premium:e.target.value})}/></label>
          <label>Quantity (units) <input type="number" min="1" step="1" required value={calendarSpreadForm.near_quantity} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_quantity:e.target.value})}/></label>
          <label>IV % <input type="number" min="0.01" max="500" step="any" required value={calendarSpreadForm.near_iv_percent} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,near_iv_percent:e.target.value})} placeholder="e.g. 18"/></label>
        </div>
        <h4>Far-expiry leg</h4>
        <div className="options-toolbar strategy-inputs">
          <label>Expiry <input type="date" required value={calendarSpreadForm.far_expiry} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_expiry:e.target.value})}/></label>
          <label>Type <select value={calendarSpreadForm.far_option_type} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_option_type:e.target.value})}><option value="CE">CE</option><option value="PE">PE</option></select></label>
          <label>Side <select value={calendarSpreadForm.far_side} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_side:e.target.value})}><option value="BUY">BUY</option><option value="SELL">SELL</option></select></label>
          <label>Strike <input type="number" min="0.01" step="any" required value={calendarSpreadForm.far_strike} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_strike:e.target.value})}/></label>
          <label>Entry premium <input type="number" min="0" step="any" required value={calendarSpreadForm.far_entry_premium} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_entry_premium:e.target.value})}/></label>
          <label>Quantity (units) <input type="number" min="1" step="1" required value={calendarSpreadForm.far_quantity} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_quantity:e.target.value})}/></label>
          <label>IV % <input type="number" min="0.01" max="500" step="any" required value={calendarSpreadForm.far_iv_percent} onChange={e=>setCalendarSpreadForm({...calendarSpreadForm,far_iv_percent:e.target.value})} placeholder="e.g. 20"/></label>
        </div>
        <div className="options-toolbar"><button type="button" disabled={calendarSpreadLoading} onClick={calculateCalendarDiagonal}>{calendarSpreadLoading ? 'Repricing multi-expiry legs…' : 'Calculate calendar / diagonal scenarios'}</button></div>
        <p className="options-footnote">Use actual broker premiums and IVs from the relevant expiries. The model holds each leg's IV constant to the target date and does not assume a future quote feed or guaranteed exit price.</p>
        {calendarSpreadResult && <>
          <div className="options-kpis">
            <div><small>BEST TESTED SPOT</small><b>{fmt(calendarSpreadResult.summary.best_tested_scenario.spot)}</b><b className="positive">{money(calendarSpreadResult.summary.maximum_gross_pnl_in_tested_range)}</b></div>
            <div><small>WORST TESTED SPOT</small><b>{fmt(calendarSpreadResult.summary.worst_tested_scenario.spot)}</b><b className="negative">{money(calendarSpreadResult.summary.maximum_gross_loss_in_tested_range)}</b></div>
            <div><small>SPOT SCENARIOS</small><b>{calendarSpreadResult.scenario_count}</b></div>
            <div><small>SUPPLIED CHARGES</small><b>{money(calendarSpreadResult.summary.charges_supplied)}</b></div>
          </div>
          <Chart content={{chartType:"line",xKey:"spot",series:[{dataKey:"gross_pnl",label:"Gross P&L"},{dataKey:"net_pnl_after_supplied_charges",label:"Net after supplied charges"}],data:calendarSpreadResult.scenarios}}/>
          <h4>Leg marks at target date · middle spot scenario</h4>
          <div className="options-table-wrap"><table className="options-table"><thead><tr><th>LEG</th><th>EXPIRY</th><th>TYPE / SIDE</th><th>STRIKE</th><th>REMAINING DAYS</th><th>VALUATION</th><th>TARGET VALUE</th><th>GROSS P&amp;L</th></tr></thead><tbody>{calendarSpreadResult.scenarios[Math.floor(calendarSpreadResult.scenarios.length/2)].legs.map(item=><tr key={item.leg}><td>{item.leg}</td><td>{item.expiry}</td><td>{item.option_type} · {item.side}</td><td>{fmt(item.strike)}</td><td>{item.remaining_days}</td><td>{item.valuation_method.replaceAll('_',' ')}</td><td>{money(item.target_value)}</td><td className={item.gross_pnl>=0?'positive':'negative'}>{money(item.gross_pnl)}</td></tr>)}</tbody></table></div>
          <p className="options-footnote">{calendarSpreadResult.limitations.join(' ')}</p>
        </>}
      </section>
    </>}

    {tab === 'charges' && <>
      <div className="options-empty">Enter your broker's current options charge schedule. TradeX deliberately does not hard-code statutory or broker rates because they can vary by date, broker, product and order type.</div>
      <div className="options-toolbar strategy-inputs">
        {Object.entries(chargeSchedule).map(([key,value])=><label key={key}>{key.replaceAll('_',' ')}<input type="number" min="0" step="any" value={value} onChange={e=>setChargeSchedule({...chargeSchedule,[key]:e.target.value})}/></label>)}
        <button onClick={calculateCharges}>Calculate charges and net scenarios</button>
      </div>
      {chargeResult && <>
        <div className="options-kpis"><div><small>PREMIUM TURNOVER</small><b>{money(chargeResult.total_premium_turnover)}</b></div><div><small>BROKERAGE</small><b>{money(chargeResult.brokerage)}</b></div><div><small>EXCHANGE CHARGES</small><b>{money(chargeResult.exchange_transaction_charges)}</b></div><div><small>STT ESTIMATE</small><b>{money(chargeResult.stt_estimate)}</b></div><div><small>GST ESTIMATE</small><b>{money(chargeResult.gst_estimate)}</b></div><div><small>TOTAL ESTIMATED CHARGES</small><b>{money(chargeResult.total_estimated_charges)}</b></div></div>
        {chargeResult.net_scenarios?.length > 0 && <div className="options-kpis">{chargeResult.net_scenarios.map(point=><div key={point.spot}><small>NET P&L AT {fmt(point.spot)}</small><b className={point.net_pnl_estimate>=0?'positive':'negative'}>{money(point.net_pnl_estimate)}</b></div>)}</div>}
        <p className="options-footnote">{chargeResult.disclaimer}</p>
      </>}
    </>}

    {tab === 'expiry' && <>
      <div className="options-toolbar">
        <label>Expiry <input value={expiry} onChange={e => setExpiry(e.target.value)} placeholder="YYYY-MM-DD (blank = nearest)" /></label>
        <label>Auto refresh <select value={expiryRefreshSeconds} onChange={e => setExpiryRefreshSeconds(normalizeMarketWidgetRefreshInterval(e.target.value, provider))}>{MARKET_WIDGET_REFRESH_OPTIONS.map(value => <option key={value} value={value} disabled={provider === 'yahoo' && value > 0 && value < 300}>{value === 0 ? 'Off' : value / 60 + ' min'}</option>)}</select></label>
        <button onClick={() => loadExpiry()} disabled={expiryLoading || expiryRefreshing}>{expiryLoading || expiryRefreshing ? 'Refreshing…' : 'Load expiry analytics'}</button>
        {expiryUpdatedAt && <small className={'options-chain-freshness ' + (expiryFreshness.isStale ? 'stale' : '')}>{expiryFreshness.isStale ? 'STALE' : 'UPDATED'} · {expiryFreshness.ageSeconds ?? '—'}s</small>}
      </div>
      {expiryData ? <>
        <div className="options-kpis">
          <div><small>DAYS TO EXPIRY</small><b>{expiryData.days_to_expiry}</b></div>
          <div><small>ATM IV</small><b>{expiryData.atm_iv_annualized == null ? '—' : (expiryData.atm_iv_annualized*100).toFixed(2)+'%'}</b></div>
          <div><small>EXPECTED MOVE</small><b>{expiryData.expected_move_points == null ? '—' : fmt(expiryData.expected_move_points)+' pts'}</b></div>
          <div><small>HISTORICAL VOL</small><b>{expiryData.historical_volatility_annualized == null ? '—' : (expiryData.historical_volatility_annualized*100).toFixed(2)+'%'}</b></div>
          <div><small>OBSERVED IV RANGE RANK</small><b>{expiryData.iv_rank == null ? '—' : fmt(expiryData.iv_rank)+'%'}</b></div>
          <div><small>OBSERVED IV PERCENTILE</small><b>{expiryData.iv_percentile == null ? '—' : fmt(expiryData.iv_percentile)+'%'}</b></div>
        </div>
        <p className="options-footnote">{expiryData.iv_history_observations} archived observations across {expiryData.iv_history_dates} dates · {expiryData.iv_rank_status}. These are statistics from TradeX's captured expiry archive, not a 52-week IV Rank. {expiryData.method}</p>
      </> : <div className="options-empty">{expiryLoading ? 'Loading expiry analytics from the selected provider…' : 'Load expiry analytics to inspect current ATM volatility and the captured-history sufficiency status. The archive requires at least 20 observations across 3 dates before showing a range score.'}</div>}
    </>}

    {tab === 'portfolio' && <>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Live Upstox positions and holdings</h3><p>Read-only broker account snapshot. Only staff or allowlisted TradeX usernames can access the shared token; valid account API access and any static-IP restriction configured by Upstox are required.</p></div><div className="options-toolbar"><button type="button" onClick={loadBrokerPortfolio} disabled={brokerPortfolioLoading || provider !== 'upstox'}>{brokerPortfolioLoading ? 'Syncing…' : 'Sync broker portfolio'}</button><button type="button" onClick={loadBrokerAggregateRisk} disabled={brokerAggregateRiskLoading || provider !== 'upstox'}>{brokerAggregateRiskLoading ? 'Calculating…' : 'Calculate cross-asset risk'}</button><button type="button" onClick={loadBrokerHoldingsRisk} disabled={brokerHoldingsRiskLoading || provider !== 'upstox'}>{brokerHoldingsRiskLoading ? 'Analyzing…' : 'Analyze equity / ETF risk'}</button><button type="button" onClick={loadBrokerPortfolioGreeks} disabled={brokerPortfolioGreeksLoading || provider !== 'upstox'}>{brokerPortfolioGreeksLoading ? 'Calculating…' : 'Calculate live NIFTY Greeks'}</button></div></div>
        <div className="options-toolbar">
          <label>Live risk refresh <select value={portfolioRiskRefreshSeconds} onChange={event => setPortfolioRiskRefreshSeconds(Number(event.target.value))}>
            <option value={0}>Off</option><option value={60}>1 min</option><option value={300}>5 min</option><option value={900}>15 min</option>
          </select></label>
          <button type="button" onClick={() => refreshBrokerRisk()} disabled={provider !== 'upstox' || portfolioRiskRefreshing}>
            {portfolioRiskRefreshing ? 'Refreshing risk…' : 'Refresh combined risk now'}
          </button>
          {portfolioRiskCheckedAt && <small className="options-chain-freshness">{'LAST SUCCESSFUL RISK SYNC · ' + Math.max(0, Math.floor((portfolioRiskFreshnessNow - portfolioRiskCheckedAt.getTime()) / 1000)) + 's ago'}</small>}
        </div>
        {portfolioRiskRefreshError && <div className="options-error">Live risk refresh warning: {portfolioRiskRefreshError} Existing successful risk data is retained.</div>}
        {provider !== 'upstox' && <div className="options-empty">Live broker risk synchronization requires Upstox account data. Yahoo Finance does not expose personal broker positions; no substitute data is shown.</div>}
        {brokerPortfolio && <>
          <div className="options-kpis"><div><small>OPEN POSITIONS</small><b>{brokerPortfolio.positions.length}</b></div><div><small>LONG-TERM HOLDINGS</small><b>{brokerPortfolio.holdings.length}</b></div><div><small>SNAPSHOT TIME</small><b>{new Date(brokerPortfolio.captured_at).toLocaleTimeString('en-IN')}</b></div></div>
          <div className="options-table-wrap"><table className="options-table"><thead><tr><th>POSITION</th><th>INSTRUMENT</th><th>QTY</th><th>AVG PRICE</th><th>LTP</th><th>UNREALIZED P&L</th><th>REALIZED P&L</th></tr></thead><tbody>{brokerPortfolio.positions.map((item,index)=><tr key={item.instrument_token || index}><td>{item.trading_symbol || '—'}</td><td>{item.instrument_token || '—'}</td><td>{item.quantity ?? '—'}</td><td>{money(item.average_price)}</td><td>{money(item.last_price)}</td><td>{money(item.unrealised)}</td><td>{money(item.realised)}</td></tr>)}</tbody></table></div>
          <div className="options-table-wrap"><table className="options-table"><thead><tr><th>HOLDING</th><th>INSTRUMENT</th><th>QTY</th><th>AVG PRICE</th><th>LTP</th><th>P&L</th><th>DAY CHANGE</th></tr></thead><tbody>{brokerPortfolio.holdings.map((item,index)=><tr key={item.instrument_token || index}><td>{item.trading_symbol || item.company_name || '—'}</td><td>{item.instrument_token || '—'}</td><td>{item.quantity ?? '—'}</td><td>{money(item.average_price)}</td><td>{money(item.last_price)}</td><td>{money(item.pnl)}</td><td>{item.day_change_percentage == null ? '—' : fmt(item.day_change_percentage)+'%'}</td></tr>)}</tbody></table></div>
          <p className="options-footnote">{brokerPortfolio.disclaimer}</p>
        </>}
      </section>
      {brokerHoldingsRisk && <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Broker equity &amp; ETF concentration</h3><p>{brokerHoldingsRisk.status} · {brokerHoldingsRisk.summary?.instrument_count || 0} eligible cash-equity / ETF instruments · snapshot {brokerHoldingsRisk.captured_at ? new Date(brokerHoldingsRisk.captured_at).toLocaleTimeString('en-IN') : '—'}.</p></div><span className="options-status">UPSTOX READ-ONLY</span></div>
        <div className="options-kpis">
          <div><small>GROSS MARKET VALUE</small><b>{money(brokerHoldingsRisk.summary?.gross_market_value)}</b></div>
          <div><small>NET MARKET VALUE</small><b>{money(brokerHoldingsRisk.summary?.net_market_value)}</b></div>
          <div><small>CONCENTRATION HHI</small><b>{fmt(brokerHoldingsRisk.summary?.concentration_hhi)}</b></div>
          <div><small>EFFECTIVE POSITIONS</small><b>{fmt(brokerHoldingsRisk.summary?.effective_number_of_positions)}</b></div>
        </div>
        {brokerHoldingsRisk.positions?.length > 0 ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>SYMBOL</th><th>SEGMENT</th><th>NET QTY</th><th>BROKER LTP</th><th>MARKET VALUE</th><th>GROSS WEIGHT</th><th>SOURCE</th></tr></thead><tbody>{brokerHoldingsRisk.positions.map(item=><tr key={item.instrument_key}><td>{item.trading_symbol}</td><td>{item.segment}</td><td>{item.quantity_units}</td><td>{money(item.last_price)}</td><td>{money(item.market_value)}</td><td>{fmt(item.gross_exposure_weight_percent)}%</td><td>{item.sources.join(' + ')}</td></tr>)}</tbody></table></div> : <div className="options-empty">No eligible NSE/BSE cash-equity or ETF rows with valid broker marks were returned.</div>}
        {brokerHoldingsRisk.skipped_positions?.length > 0 && <p className="options-footnote">Excluded rows: {brokerHoldingsRisk.skipped_positions.map(item=>item.instrument+': '+item.reason).join(' · ')}</p>}
        <p className="options-footnote">{brokerHoldingsRisk.method} {brokerHoldingsRisk.limitations?.join(' ')}</p>
      </section>}
      {brokerAggregateRisk && <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Combined broker portfolio exposure</h3><p>{brokerAggregateRisk.status} · cash equity / ETF marks plus supported NSE/BSE equity/index F&amp;O delta exposure · {brokerAggregateRisk.captured_at ? new Date(brokerAggregateRisk.captured_at).toLocaleTimeString('en-IN') : '—'}.</p></div><span className="options-status">UPSTOX READ-ONLY</span></div>
        <div className="options-kpis">
          <div><small>CASH EQUITY GROSS</small><b>{money(brokerAggregateRisk.combined.summary.cash_equity_gross_market_value)}</b></div>
          <div><small>DERIVATIVES GROSS DELTA</small><b>{money(brokerAggregateRisk.combined.summary.derivatives_gross_delta_notional)}</b></div>
          <div><small>COMBINED GROSS DELTA-ADJUSTED</small><b>{money(brokerAggregateRisk.combined.summary.combined_gross_delta_adjusted_exposure)}</b></div>
          <div><small>COMBINED NET DELTA-ADJUSTED</small><b>{money(brokerAggregateRisk.combined.summary.combined_net_delta_adjusted_exposure)}</b></div>
        </div>
        <h4>Sector concentration</h4>
        {brokerAggregateRisk.equity.sector_breakdown?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>SECTOR</th><th>INSTRUMENTS</th><th>GROSS VALUE</th><th>NET VALUE</th><th>GROSS WEIGHT</th></tr></thead><tbody>{brokerAggregateRisk.equity.sector_breakdown.map(item=><tr key={item.sector}><td>{item.sector}</td><td>{item.instrument_count}</td><td>{money(item.gross_market_value)}</td><td>{money(item.net_market_value)}</td><td>{item.gross_exposure_weight_percent == null ? '—' : fmt(item.gross_exposure_weight_percent)+'%'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No eligible sector-classified cash equity or ETF holdings were returned.</div>}
        <p className="options-footnote">{brokerAggregateRisk.equity.sector_classification_source}</p>
        <h4>Combined sector exposure · Cash + derivative delta</h4>
        <p className="options-footnote">Cash market value and derivative delta-notional are combined as directional exposure for concentration analysis only; these are different measures, not an accounting balance. Unknown underlyings remain unclassified.</p>
        {brokerAggregateRisk.combined.sector_breakdown?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>SECTOR / INDEX</th><th>INSTRUMENTS</th><th>GROSS EXPOSURE</th><th>NET EXPOSURE</th><th>GROSS WEIGHT</th></tr></thead><tbody>{brokerAggregateRisk.combined.sector_breakdown.map(item=><tr key={item.sector}><td>{item.sector}</td><td>{item.instrument_count}</td><td>{money(item.gross_exposure)}</td><td>{money(item.net_exposure)}</td><td>{item.gross_weight_percent == null ? '—' : fmt(item.gross_weight_percent)+'%'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No combined sector exposures available.</div>}
        <p className="options-footnote">{brokerAggregateRisk.combined.sector_classification_source} Classified gross exposure: {brokerAggregateRisk.combined.summary.classified_gross_exposure_percent == null ? '—' : fmt(brokerAggregateRisk.combined.summary.classified_gross_exposure_percent)+'%'}.</p>
        <h4>Asset-class exposure</h4>
        {brokerAggregateRisk.combined.asset_class_breakdown?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>ASSET CLASS</th><th>INSTRUMENTS</th><th>GROSS EXPOSURE</th><th>NET EXPOSURE</th><th>GROSS WEIGHT</th></tr></thead><tbody>{brokerAggregateRisk.combined.asset_class_breakdown.map(item=><tr key={item.asset_class}><td>{item.asset_class.replaceAll('_',' ')}</td><td>{item.instrument_count}</td><td>{money(item.gross_exposure)}</td><td>{money(item.net_exposure)}</td><td>{item.gross_weight_percent == null ? '—' : fmt(item.gross_weight_percent)+'%'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No asset-class exposures available.</div>}
        <h4>Supported equity/index options and futures, plus currency and commodity futures</h4>
        {brokerAggregateRisk.derivatives.positions?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CONTRACT</th><th>UNDERLYING</th><th>UNDERLYING CLASS</th><th>SEGMENT</th><th>TYPE</th><th>EXPIRY</th><th>NORMALIZED QTY</th><th>FUTURE / UNDERLYING MARK</th><th>DELTA</th><th>DELTA NOTIONAL</th><th>QUOTE UNIT</th><th>GREEKS SOURCE</th></tr></thead><tbody>{brokerAggregateRisk.derivatives.positions.map(item=><tr key={item.instrument_key}><td>{item.trading_symbol}</td><td>{item.underlying_symbol}</td><td>{item.underlying_type || '—'}</td><td>{item.segment || '—'}</td><td>{item.instrument_type}</td><td>{item.expiry || '—'}</td><td>{fmt(item.quantity_units)}{item.quantity_multiplier && item.quantity_multiplier !== 1 ? ' · ×'+fmt(item.quantity_multiplier) : ''}</td><td>{money(item.underlying_price)}</td><td>{item.exposure.delta_units == null || !item.quantity_units ? '—' : fmt(item.exposure.delta_units / item.quantity_units)}</td><td>{money(item.exposure.delta_notional)}</td><td>{item.price_quote_unit || 'Provider quote units'}</td><td>{item.greeks_source}</td></tr>)}</tbody></table></div> : <div className="options-empty">No supported, fresh equity/index, currency or commodity-futures positions were available.</div>}
        {brokerAggregateRisk.derivatives.skipped_positions?.length > 0 && <p className="options-footnote">Excluded derivative rows: {brokerAggregateRisk.derivatives.skipped_positions.map(item=>item.instrument+': '+item.reason).join(' · ')}</p>}
        <p className="options-footnote">{brokerAggregateRisk.derivatives.method} {brokerAggregateRisk.derivatives.limitations?.join(' ')}</p>
        {brokerAggregateRisk.stress && <><h4>Cross-asset stress scenarios</h4>
          <p className="options-footnote">Parallel percentage shocks applied independently to each eligible cash-equity/ETF, equity/index, currency and commodity-futures underlying. Per-asset-class derivative P&L is separated below; commodity/currency shocks are not a historically calibrated joint scenario. This is sensitivity analysis, not a forecast or maximum-loss estimate.</p>
          <div className="options-kpis">
            <div><small>WORST TESTED SCENARIO</small><b>{brokerAggregateRisk.stress.summary?.worst_tested_scenario ? brokerAggregateRisk.stress.summary.worst_tested_scenario.underlying_shock_percent + '% · ' + money(brokerAggregateRisk.stress.summary.worst_tested_scenario.combined_estimated_pnl) : '—'}</b></div>
            <div><small>BEST TESTED SCENARIO</small><b>{brokerAggregateRisk.stress.summary?.best_tested_scenario ? brokerAggregateRisk.stress.summary.best_tested_scenario.underlying_shock_percent + '% · ' + money(brokerAggregateRisk.stress.summary.best_tested_scenario.combined_estimated_pnl) : '—'}</b></div>
            <div><small>ELIGIBLE CASH POSITIONS</small><b>{brokerAggregateRisk.stress.summary?.cash_equity_positions ?? 0}</b></div>
            <div><small>ELIGIBLE DERIVATIVES</small><b>{brokerAggregateRisk.stress.summary?.derivative_positions ?? 0}</b></div>
          </div>
          {brokerAggregateRisk.stress.scenarios?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>UNDERLYING SHOCK</th><th>CASH EQUITY P&amp;L</th><th>DERIVATIVE DELTA</th><th>DERIVATIVE GAMMA</th><th>DERIVATIVE ASSET-CLASS P&amp;L</th><th>COMBINED EST. P&amp;L</th><th>GROSS EXPOSURE RETURN</th></tr></thead><tbody>{brokerAggregateRisk.stress.scenarios.map(item=><tr key={item.underlying_shock_percent}><td>{item.underlying_shock_percent > 0 ? '+' : ''}{fmt(item.underlying_shock_percent)}%</td><td>{money(item.cash_equity_pnl)}</td><td>{money(item.derivatives_delta_pnl)}</td><td>{money(item.derivatives_gamma_pnl)}</td><td>{item.derivative_asset_class_pnl?.length ? item.derivative_asset_class_pnl.map(row=><div key={row.asset_class}><small>{row.asset_class.replace('_DERIVATIVES','')}</small> {money(row.total_pnl)}</div>) : '—'}</td><td className={item.combined_estimated_pnl >= 0 ? 'positive' : 'negative'}>{money(item.combined_estimated_pnl)}</td><td>{item.gross_exposure_return_percent == null ? '—' : fmt(item.gross_exposure_return_percent)+'%'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No eligible positions for stress scenarios.</div>}
          <p className="options-footnote">{brokerAggregateRisk.stress.method} {brokerAggregateRisk.stress.limitations?.join(' ')}</p>
        </>}
        {brokerAggregateRisk.volatility_time_stress && <><h4>Volatility and time-decay stress</h4>
          <p className="options-footnote">Option-only local sensitivity using Upstox provider vega and theta. IV shocks are absolute volatility percentage points; time decay is linear per trading session. Futures and cash holdings are excluded.</p>
          <div className="options-kpis">
            <div><small>WORST TESTED SCENARIO</small><b>{brokerAggregateRisk.volatility_time_stress.summary?.worst_tested_scenario ? (brokerAggregateRisk.volatility_time_stress.summary.worst_tested_scenario.volatility_shock_points > 0 ? '+' : '') + fmt(brokerAggregateRisk.volatility_time_stress.summary.worst_tested_scenario.volatility_shock_points) + ' vol pts · ' + brokerAggregateRisk.volatility_time_stress.summary.worst_tested_scenario.time_decay_sessions + ' sessions · ' + money(brokerAggregateRisk.volatility_time_stress.summary.worst_tested_scenario.combined_estimated_pnl) : '—'}</b></div>
            <div><small>BEST TESTED SCENARIO</small><b>{brokerAggregateRisk.volatility_time_stress.summary?.best_tested_scenario ? (brokerAggregateRisk.volatility_time_stress.summary.best_tested_scenario.volatility_shock_points > 0 ? '+' : '') + fmt(brokerAggregateRisk.volatility_time_stress.summary.best_tested_scenario.volatility_shock_points) + ' vol pts · ' + brokerAggregateRisk.volatility_time_stress.summary.best_tested_scenario.time_decay_sessions + ' sessions · ' + money(brokerAggregateRisk.volatility_time_stress.summary.best_tested_scenario.combined_estimated_pnl) : '—'}</b></div>
            <div><small>ELIGIBLE OPTION POSITIONS</small><b>{brokerAggregateRisk.volatility_time_stress.summary?.option_positions ?? 0}</b></div>
            <div><small>SCENARIOS</small><b>{brokerAggregateRisk.volatility_time_stress.summary?.scenario_count ?? 0}</b></div>
          </div>
          {brokerAggregateRisk.volatility_time_stress.scenarios?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>IV SHOCK</th><th>TIME DECAY</th><th>ELIGIBLE OPTIONS</th><th>VEGA P&amp;L</th><th>THETA P&amp;L</th><th>COMBINED EST. P&amp;L</th><th>GROSS DELTA RETURN</th></tr></thead><tbody>{brokerAggregateRisk.volatility_time_stress.scenarios.map(item=><tr key={item.volatility_shock_points + '-' + item.time_decay_sessions}><td>{item.volatility_shock_points > 0 ? '+' : ''}{fmt(item.volatility_shock_points)} pts</td><td>{item.time_decay_sessions} sessions</td><td>{item.eligible_option_positions}{item.excluded_negative_iv_positions ? ' · '+item.excluded_negative_iv_positions+' excluded' : ''}</td><td>{money(item.vega_estimated_pnl)}</td><td>{money(item.theta_estimated_pnl)}</td><td className={item.combined_estimated_pnl >= 0 ? 'positive' : 'negative'}>{money(item.combined_estimated_pnl)}</td><td>{item.gross_delta_return_percent == null ? '—' : fmt(item.gross_delta_return_percent)+'%'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No eligible option Greeks for volatility/time stress.</div>}
          <p className="options-footnote">{brokerAggregateRisk.volatility_time_stress.method} {brokerAggregateRisk.volatility_time_stress.assumptions?.vega} {brokerAggregateRisk.volatility_time_stress.assumptions?.theta} {brokerAggregateRisk.volatility_time_stress.limitations?.join(' ')}</p>
        </>}
        {brokerAggregateRisk.historical_holdings_var && <><h4>Historical broker holdings VaR · Cash + equity/index, currency and commodity futures</h4>
          <p className="options-footnote">Daily snapshots are stored locally when this broker risk view is opened. Prior-session signed quantities are marked using matching next-session broker prices for supported cash holdings, equity/index F&O and currency/commodity futures with stable provider quote units; cash balance and account NAV are excluded.</p>
          <div className="options-kpis">
            <div><small>95% HISTORICAL VaR</small><b>{brokerAggregateRisk.historical_holdings_var.historical_var?.confidence_levels?.['95']?.status === 'AVAILABLE' ? fmt(brokerAggregateRisk.historical_holdings_var.historical_var.confidence_levels['95'].var_loss_percent) + '%' : 'Need 60 intervals'}</b></div>
            <div><small>95% EXPECTED SHORTFALL</small><b>{brokerAggregateRisk.historical_holdings_var.historical_var?.confidence_levels?.['95']?.status === 'AVAILABLE' ? fmt(brokerAggregateRisk.historical_holdings_var.historical_var.confidence_levels['95'].expected_shortfall_loss_percent) + '%' : 'Insufficient history'}</b></div>
            <div><small>VALID DAILY INTERVALS</small><b>{brokerAggregateRisk.historical_holdings_var.observations ?? 0}</b></div>
            <div><small>LOCAL SNAPSHOTS</small><b>{brokerAggregateRisk.historical_holdings_var.snapshot_count ?? 0}</b></div>
          </div>
          <p className="options-footnote">Snapshot write: {brokerAggregateRisk.snapshot_record?.status || 'NOT REPORTED'} · 99% estimates require 100 usable intervals. Currency/commodity futures are included only when the provider quote unit matches across snapshots. {brokerAggregateRisk.historical_holdings_var.limitations?.join(' ')}</p>
          {brokerAggregateRisk.historical_holdings_var.recent_history_exclusions?.length > 0 && <p className="options-footnote">Historical VaR exclusions: {brokerAggregateRisk.historical_holdings_var.recent_history_exclusions.map(item=>item.instrument+': '+item.reason).join(' · ')}</p>}
        </>}
        <p className="options-footnote">{brokerAggregateRisk.combined.limitations?.join(' ')}</p>
      </section>}
      {brokerPortfolioGreeks && <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Live broker portfolio Greeks</h3><p>{brokerPortfolioGreeks.status} · {brokerPortfolioGreeks.coverage?.greeks_calculated || 0} of {brokerPortfolioGreeks.coverage?.broker_open_positions || 0} open broker positions evaluated.</p></div><span className="options-status">{brokerPortfolioGreeks.source?.toUpperCase()}</span></div>
        <div className="options-kpis">
          <div><small>NET DELTA</small><b>{fmt(brokerPortfolioGreeks.portfolio_greeks?.delta)}</b></div>
          <div><small>NET GAMMA</small><b>{fmt(brokerPortfolioGreeks.portfolio_greeks?.gamma)}</b></div>
          <div><small>NET THETA / DAY</small><b>{fmt(brokerPortfolioGreeks.portfolio_greeks?.theta_per_day)}</b></div>
          <div><small>NET VEGA / 1% IV</small><b>{fmt(brokerPortfolioGreeks.portfolio_greeks?.vega_per_1pct_iv)}</b></div>
        </div>
        {brokerPortfolioGreeks.positions?.length > 0 && <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CONTRACT</th><th>EXPIRY</th><th>TYPE / SIDE</th><th>QTY UNITS</th><th>SPOT</th><th>STRIKE</th><th>IV</th><th>QUOTE TIME</th><th>DELTA</th><th>GAMMA</th><th>THETA</th><th>VEGA</th></tr></thead><tbody>
          {brokerPortfolioGreeks.positions.map((item,index)=><tr key={item.instrument_key || index}><td>{item.trading_symbol}</td><td>{item.expiry}</td><td>{item.type} / {item.side}</td><td>{fmt(item.quantity_units)}</td><td>{money(item.spot)}</td><td>{fmt(item.strike)}</td><td>{fmt(item.iv_decimal*100)}%</td><td>{item.quote_timestamp ? new Date(item.quote_timestamp).toLocaleTimeString('en-IN') : '—'}</td><td>{fmt(item.greeks.delta)}</td><td>{fmt(item.greeks.gamma)}</td><td>{fmt(item.greeks.theta_per_day)}</td><td>{fmt(item.greeks.vega_per_1pct_iv)}</td></tr>)}
        </tbody></table></div>}
        {brokerPortfolioGreeks.skipped_positions?.length > 0 && <div className="options-empty"><b>Excluded positions</b>{brokerPortfolioGreeks.skipped_positions.map((item,index)=><p key={index}>{item.instrument}: {item.reason}</p>)}</div>}
        <div className="options-toolbar"><button type="button" onClick={stressTestBrokerPortfolio} disabled={brokerPortfolioStressLoading || !brokerPortfolioGreeks.positions?.length}>{brokerPortfolioStressLoading ? 'Running stress scenarios…' : 'Stress-test these live positions'}</button></div>
        {brokerPortfolioStress && <>
          <div className="options-kpis">
            <div><small>WORST TESTED P&L</small><b className={brokerPortfolioStress.worst_tested_scenario.portfolio_pnl>=0?'positive':'negative'}>{money(brokerPortfolioStress.worst_tested_scenario.portfolio_pnl)}</b></div>
            <div><small>BEST TESTED P&L</small><b className={brokerPortfolioStress.best_tested_scenario.portfolio_pnl>=0?'positive':'negative'}>{money(brokerPortfolioStress.best_tested_scenario.portfolio_pnl)}</b></div>
            <div><small>SCENARIOS</small><b>{brokerPortfolioStress.scenario_count}</b></div>
          </div>
          <div className="options-table-wrap options-stress-table"><table className="options-table"><thead><tr><th>SPOT MOVE</th><th>IV MOVE</th><th>TIME DECAY</th><th>PORTFOLIO P&L</th></tr></thead><tbody>
            {brokerPortfolioStress.scenarios.map((item,index)=><tr key={index}><td>{item.spot_shock_percent>0?'+':''}{fmt(item.spot_shock_percent)}%</td><td>{item.iv_shock_points>0?'+':''}{fmt(item.iv_shock_points)} pts</td><td>{fmt(item.time_decay_days)} days</td><td className={item.portfolio_pnl>=0?'positive':'negative'}>{money(item.portfolio_pnl)}</td></tr>)}
          </tbody></table></div>
          <p className="options-footnote">Stress scenarios use only the fresh, eligible NIFTY CE/PE positions shown above. {brokerPortfolioStress.method} {brokerPortfolioStress.assumptions} {brokerPortfolioStress.disclaimer}</p>
        </>}
        <p className="options-footnote">{brokerPortfolioGreeks.assumptions} {brokerPortfolioGreeks.disclaimer}</p>
      </section>}
      <div className="options-empty">Enter actual open positions and the contract multiplier from your instrument master. This is manual model-based risk aggregation, not a broker position sync or margin calculation.</div>
      {portfolioPositions.map((position,index)=><div className="options-toolbar strategy-inputs" key={index}>
        <label>Spot <input type="number" value={position.spot} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,spot:e.target.value}:item))}/></label>
        <label>Strike <input type="number" value={position.strike} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,strike:e.target.value}:item))}/></label>
        <label>Days <input type="number" value={position.days} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,days:e.target.value}:item))}/></label>
        <label>IV (decimal) <input type="number" step="any" value={position.iv} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,iv:e.target.value}:item))}/></label>
        <label>Current mark premium <input type="number" step="any" value={position.mark_premium} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,mark_premium:e.target.value}:item))}/></label>
        <label>Type <select value={position.type} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,type:e.target.value}:item))}><option>CE</option><option>PE</option></select></label>
        <label>Side <select value={position.side} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,side:e.target.value}:item))}><option>BUY</option><option>SELL</option></select></label>
        <label>Qty <input type="number" min="1" value={position.quantity} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,quantity:e.target.value}:item))}/></label>
        <label>Contract multiplier <input type="number" min="1" value={position.contract_multiplier} onChange={e=>setPortfolioPositions(portfolioPositions.map((item,i)=>i===index?{...item,contract_multiplier:e.target.value}:item))}/></label>
        {portfolioPositions.length>1 && <button onClick={()=>setPortfolioPositions(portfolioPositions.filter((_,i)=>i!==index))}>Remove</button>}
      </div>)}
      <div className="options-toolbar"><button onClick={()=>setPortfolioPositions([...portfolioPositions,{spot:'',strike:'',days:'',iv:'',mark_premium:'',type:'CE',side:'BUY',quantity:'1',contract_multiplier:'1'}])} disabled={portfolioPositions.length>=50}>Add position</button><button onClick={calculatePortfolioGreeks}>Aggregate portfolio Greeks</button><button onClick={calculatePortfolioStress}>Run portfolio stress tests</button></div>
      {portfolioResult && <><div className="options-kpis"><div><small>NET DELTA</small><b>{fmt(portfolioResult.portfolio_greeks.delta)}</b></div><div><small>NET GAMMA</small><b>{fmt(portfolioResult.portfolio_greeks.gamma)}</b></div><div><small>NET THETA / DAY</small><b>{fmt(portfolioResult.portfolio_greeks.theta_per_day)}</b></div><div><small>NET VEGA / 1% IV</small><b>{fmt(portfolioResult.portfolio_greeks.vega_per_1pct_iv)}</b></div></div><p className="options-footnote">{portfolioResult.disclaimer}</p></>}

      {portfolioStress && <>
        <div className="options-kpis">
          <div><small>WORST TESTED P&L</small><b className={portfolioStress.worst_tested_scenario.portfolio_pnl>=0?'positive':'negative'}>{money(portfolioStress.worst_tested_scenario.portfolio_pnl)}</b></div>
          <div><small>BEST TESTED P&L</small><b className={portfolioStress.best_tested_scenario.portfolio_pnl>=0?'positive':'negative'}>{money(portfolioStress.best_tested_scenario.portfolio_pnl)}</b></div>
          <div><small>SCENARIOS</small><b>{portfolioStress.scenario_count}</b></div>
        </div>
        <div className="options-table-wrap options-stress-table"><table className="options-table"><thead><tr><th>SPOT MOVE</th><th>IV MOVE</th><th>TIME DECAY</th><th>PORTFOLIO P&L</th></tr></thead><tbody>
          {portfolioStress.scenarios.map((item,index)=><tr key={index}><td>{item.spot_shock_percent>0?'+':''}{fmt(item.spot_shock_percent)}%</td><td>{item.iv_shock_points>0?'+':''}{fmt(item.iv_shock_points)} pts</td><td>{fmt(item.time_decay_days)} days</td><td className={item.portfolio_pnl>=0?'positive':'negative'}>{money(item.portfolio_pnl)}</td></tr>)}
        </tbody></table></div>
        <p className="options-footnote">{portfolioStress.method} {portfolioStress.assumptions} {portfolioStress.disclaimer}</p>
      </>}

    </>}

    {tab === 'correlation' && <>
      <div className="options-panel-heading"><div><h3>Portfolio concentration & correlation</h3><p>Historical daily-return correlation from the selected provider, not inferred holdings.</p></div></div>
      <div className="options-toolbar">
        <label className="correlation-symbols-field">Symbols (comma-separated, max 12)
          <input value={correlationSymbols} onChange={e=>setCorrelationSymbols(e.target.value)} placeholder="NIFTY 50, RELIANCE, TCS, HDFCBANK"/>
        </label>
        <label className="correlation-symbols-field">Signed portfolio weights (%) in the same order
          <input value={correlationWeights} onChange={e=>setCorrelationWeights(e.target.value)} placeholder="40, 30, 20, 10"/>
        </label>
        <button onClick={calculatePortfolioCorrelation} disabled={correlationLoading}>{correlationLoading ? 'Calculating…' : 'Calculate correlation matrix'}</button>
      </div>
      <div className="options-empty">Uses up to 120 daily candles from {provider === 'upstox' ? 'Upstox' : 'Yahoo Finance'}. A pair needs at least 20 aligned daily returns. Weighted risk needs 20 dates shared by every symbol. Signed weights are normalized by gross exposure; symbols that the provider cannot resolve are not filled. Correlation is historical context, not a forecast or a guarantee of diversification.</div>
      {portfolioCorrelation && <>
        <div className="options-kpis">
          <div><small>PROVIDER</small><b>{portfolioCorrelation.provider?.toUpperCase()}</b></div>
          <div><small>SYMBOLS</small><b>{portfolioCorrelation.symbols.length}</b></div>
          <div><small>PAIRS</small><b>{portfolioCorrelation.pairs.length}</b></div>
          <div><small>INSUFFICIENT PAIRS</small><b>{portfolioCorrelation.insufficient_pairs}</b></div>
        </div>
        <div className="options-table-wrap">
          <table className="options-table">
            <thead><tr><th>SYMBOL</th>{portfolioCorrelation.symbols.map(symbol=><th key={symbol}>{symbol}</th>)}</tr></thead>
            <tbody>{portfolioCorrelation.matrix.map((row,index)=><tr key={portfolioCorrelation.symbols[index]}>
              <th>{portfolioCorrelation.symbols[index]}</th>
              {row.map((value,column)=><td key={column}>
                <b className={value == null ? '' : value >= 0.65 ? 'positive' : value <= -0.65 ? 'negative' : ''}>{value == null ? 'N/A' : value.toFixed(2)}</b>
                <small>{portfolioCorrelation.observation_counts[index][column]} obs.</small>
              </td>)}
            </tr>)}</tbody>
          </table>
        </div>
        <div className="options-table-wrap">
          <table className="options-table">
            <thead><tr><th>SYMBOL</th><th>STATUS</th><th>CANDLES</th><th>DAILY RETURNS</th><th>DATE RANGE</th></tr></thead>
            <tbody>{portfolioCorrelation.coverage.map(item=><tr key={item.symbol}><td>{item.symbol}</td><td>{item.status}</td><td>{item.candles_returned}</td><td>{item.daily_returns}</td><td>{item.first_return_date || '—'} → {item.last_return_date || '—'}</td></tr>)}</tbody>
          </table>
        </div>
        {portfolioCorrelation.weighted_portfolio && <section className="panel institution-panel">
          <div className="panel-heading"><div><h3>Weighted portfolio risk</h3><p>Historical realized return series using the supplied signed weights, normalized by gross exposure</p></div><b>{portfolioCorrelation.weighted_portfolio.status}</b></div>
          {portfolioCorrelation.weighted_portfolio.status === 'AVAILABLE' ? <>
            <div className="options-kpis">
              <div><small>ANNUALIZED VOLATILITY</small><b>{fmt(portfolioCorrelation.weighted_portfolio.annualized_volatility_percent)}%</b></div>
              <div><small>ANNUALIZED MEAN RETURN</small><b>{fmt(portfolioCorrelation.weighted_portfolio.annualized_mean_return_percent)}%</b></div>
              <div><small>CONCENTRATION HHI</small><b>{Number(portfolioCorrelation.weighted_portfolio.concentration_hhi).toFixed(4)}</b></div>
              <div><small>EFFECTIVE POSITIONS</small><b>{fmt(portfolioCorrelation.weighted_portfolio.effective_number_of_positions)}</b></div>
              <div><small>WORST DAILY RETURN</small><b className="negative">{fmt(portfolioCorrelation.weighted_portfolio.worst_daily_return_percent)}%</b></div>
              <div><small>BEST DAILY RETURN</small><b className="positive">{fmt(portfolioCorrelation.weighted_portfolio.best_daily_return_percent)}%</b></div>
              <div><small>COMPLETE OBSERVATIONS</small><b>{portfolioCorrelation.weighted_portfolio.observations}</b></div>
            </div>
            <div className="options-table-wrap"><table className="options-table"><thead><tr><th>SYMBOL</th><th>INPUT WEIGHT</th><th>GROSS-NORMALIZED WEIGHT</th><th>STANDALONE ANNUAL VOL</th><th>PORTFOLIO VARIANCE CONTRIBUTION</th></tr></thead><tbody>
              {portfolioCorrelation.weighted_portfolio.risk_contributions.map(item=><tr key={item.symbol}>
                <td>{item.symbol}</td><td>{fmt(item.input_weight_percent)}%</td><td>{fmt(item.gross_normalized_weight_percent)}%</td><td>{fmt(item.standalone_annualized_volatility_percent)}%</td><td>{item.variance_contribution_percent == null ? '—' : fmt(item.variance_contribution_percent)+'%'}</td>
              </tr>)}
            </tbody></table></div>
            <p className="options-footnote">{portfolioCorrelation.weighted_portfolio.method} {portfolioCorrelation.weighted_portfolio.scope_note}</p>
          </> : <div className="options-empty">{portfolioCorrelation.weighted_portfolio.detail || 'Not enough shared daily history to compute weighted portfolio risk.'} Shared dates: {portfolioCorrelation.weighted_portfolio.observations}.</div>}
        </section>}
        <p className="options-footnote">{portfolioCorrelation.method} {portfolioCorrelation.scope_note}</p>
      </>}
    </>}

    {tab === 'risk' && <>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Personal risk policy</h3><p>Limits are enforced by the server. Loss caps use closed trades in your manual options journal.</p></div><button type="button" onClick={loadRiskPolicy}>Refresh policy</button></div>
        <form className="options-toolbar strategy-inputs" onSubmit={saveRiskPolicy}>
          {Object.entries(riskPolicy).map(([key,value]) => <label key={key} className={key==='kill_switch_enabled'?'risk-kill-toggle':''}>
            {key.replaceAll('_',' ')}
            {key === 'kill_switch_enabled'
              ? <input type="checkbox" checked={Boolean(value)} onChange={e=>setRiskPolicy({...riskPolicy,[key]:e.target.checked})}/>
              : <input type="number" min="0" step="any" value={value} onChange={e=>setRiskPolicy({...riskPolicy,[key]:e.target.value})} placeholder={['max_daily_loss','max_weekly_loss','max_trades_per_day','max_exposure'].includes(key)?'Disabled':''}/>}
          </label>)}
          <button type="submit" disabled={riskPolicySaving}>{riskPolicySaving?'Saving…':'Save risk policy'}</button>
        </form>
        {riskContext && <>
          <div className="options-kpis">
            <div><small>REALIZED TODAY</small><b className={riskContext.daily_realized_pnl>=0?'positive':'negative'}>{money(riskContext.daily_realized_pnl)}</b></div>
            <div><small>REALIZED THIS WEEK</small><b className={riskContext.weekly_realized_pnl>=0?'positive':'negative'}>{money(riskContext.weekly_realized_pnl)}</b></div>
            <div><small>JOURNAL ENTRIES TODAY</small><b>{riskContext.journal_entries_today}{riskContext.max_trades_per_day==null?'':' / '+riskContext.max_trades_per_day}</b></div>
            <div><small>COOLDOWN REMAINING</small><b>{riskContext.cooldown_remaining_seconds ? fmt(riskContext.cooldown_remaining_seconds)+' sec' : 'OFF'}</b></div>
            <div><small>NEW RISK STATUS</small><b>{riskContext.trading_blocked?'BLOCKED':'ALLOWED'}</b></div>
          </div>
          {riskContext.block_reasons?.map((reason,index)=><div className="options-error" key={index}>{reason}</div>)}
          <p className="options-footnote">{riskContext.scope_note}</p>
        </>}
      </section>

      <section className="options-risk-presets">
        <div className="options-panel-heading"><div><h3>Saved risk presets</h3><p>Save different risk policies for scalping, intraday and positional setups. Applying a preset changes your active risk policy only.</p></div><button type="button" onClick={loadRiskPresets} disabled={riskPresetsLoading}>{riskPresetsLoading ? 'Refreshing…' : 'Refresh presets'}</button></div>
        <form className="options-toolbar risk-preset-form" onSubmit={saveRiskPreset}>
          <label>Preset name <input maxLength="48" value={riskPresetName} onChange={e=>setRiskPresetName(e.target.value)} placeholder="e.g. Conservative intraday" required /></label>
          <button type="submit" disabled={riskPresetSaving}>{riskPresetSaving ? 'Saving…' : editingRiskPreset ? 'Update preset' : 'Save current policy'}</button>
          {editingRiskPreset && <button type="button" onClick={()=>{setEditingRiskPreset(null);setRiskPresetName('');}}>Cancel edit</button>}
        </form>
        {riskPresets.length ? <div className="risk-preset-list">
          {riskPresets.map(preset=><article className="risk-preset-card" key={preset.id}>
            <div className="risk-preset-summary"><b>{preset.name}</b><small>{fmt(preset.settings.risk_percent)}% risk · {fmt(preset.settings.default_lot_size)} lot size · {preset.settings.kill_switch_enabled ? 'Kill switch ON' : 'Kill switch OFF'}</small></div>
            <div className="risk-preset-actions">
              <button type="button" onClick={()=>applyRiskPreset(preset)}>Apply</button>
              <button type="button" onClick={()=>editRiskPreset(preset)}>Edit</button>
              <button type="button" className="danger" onClick={()=>deleteRiskPreset(preset)}>Delete</button>
            </div>
          </article>)}
        </div> : <div className="options-empty">{riskPresetsLoading ? 'Loading saved presets…' : 'No saved risk presets yet. Configure your policy above and save it with a name.'}</div>}
      </section>

      
      <section className="options-risk-presets">
        <div className="options-panel-heading"><div><h3>Strategy-specific risk budgets</h3><p>Optional limits cap position sizing for a selected strategy. Daily loss and open-trade checks use manual journal entries whose Setup matches the strategy ID.</p></div><button type="button" onClick={loadStrategyRiskBudgets}>Refresh budgets</button></div>
        <form className="options-toolbar strategy-inputs risk-budget-form" onSubmit={saveStrategyRiskBudget}>
          <label>Strategy <select value={strategyBudgetForm.strategy_id} disabled={editingStrategyBudget !== null} onChange={e=>setStrategyBudgetForm({...strategyBudgetForm,strategy_id:e.target.value})}>{strategyPresets.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          <label>Max risk % <input type="number" min="0.01" max="100" step="0.01" required value={strategyBudgetForm.risk_percent} onChange={e=>setStrategyBudgetForm({...strategyBudgetForm,risk_percent:e.target.value})}/></label>
          <label>Daily loss cap ₹ <input type="number" min="0" step="0.01" value={strategyBudgetForm.max_daily_loss} onChange={e=>setStrategyBudgetForm({...strategyBudgetForm,max_daily_loss:e.target.value})} placeholder="Optional"/></label>
          <label>Max open trades <input type="number" min="1" max="1000" step="1" value={strategyBudgetForm.max_open_trades} onChange={e=>setStrategyBudgetForm({...strategyBudgetForm,max_open_trades:e.target.value})} placeholder="Optional"/></label>
          <label className="risk-kill-toggle">Enabled <input type="checkbox" checked={strategyBudgetForm.enabled} onChange={e=>setStrategyBudgetForm({...strategyBudgetForm,enabled:e.target.checked})}/></label>
          <button type="submit" disabled={strategyBudgetSaving}>{strategyBudgetSaving ? 'Saving…' : editingStrategyBudget ? 'Update budget' : 'Add strategy budget'}</button>
          {editingStrategyBudget && <button type="button" onClick={()=>{setEditingStrategyBudget(null);setStrategyBudgetForm({strategy_id:'long_call',risk_percent:'1',max_daily_loss:'',max_open_trades:'',enabled:true});}}>Cancel</button>}
        </form>
        {strategyRiskBudgets.length ? <div className="risk-preset-list">{strategyRiskBudgets.map(item=><article className="risk-preset-card" key={item.id}>
          <div className="risk-preset-summary"><b>{strategyPresets.find(preset=>preset.id===item.strategy_id)?.name || item.strategy_id}</b><small>{item.risk_percent}% max risk · Daily cap {item.max_daily_loss == null ? 'off' : money(item.max_daily_loss)} · Open trades {item.max_open_trades ?? 'unlimited'} · {item.enabled ? 'ENABLED' : 'DISABLED'}</small></div>
          <div className="risk-preset-actions"><button type="button" onClick={()=>editStrategyRiskBudget(item)}>Edit</button><button type="button" className="danger" onClick={()=>deleteStrategyRiskBudget(item)}>Delete</button></div>
        </article>)}</div> : <div className="options-empty">No strategy-specific budgets configured. Global risk policy remains active.</div>}
      </section>

            <div className="options-panel-heading"><h3>Position sizing calculator</h3></div>
      <div className="options-toolbar strategy-inputs">
        <label>Strategy budget <select value={riskStrategyId} onChange={e=>setRiskStrategyId(e.target.value)}><option value="">Global policy only</option>{strategyPresets.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        {Object.entries(riskForm).map(([key,value]) => <label key={key}>{key.replaceAll('_',' ')}{key === 'side' ? <select value={value} onChange={e=>setRiskForm({...riskForm,side:e.target.value})}><option value="BUY">BUY / LONG</option><option value="SELL">SELL / SHORT</option></select> : <input type="number" value={value} onChange={e => setRiskForm({...riskForm,[key]:e.target.value})}/>}</label>)}
        <button onClick={calculateRisk}>Calculate position risk</button>
      </div>
      {riskResult && <><div className="options-kpis"><div><small>RISK BUDGET</small><b>{money(riskResult.risk_budget)}</b></div><div><small>QUANTITY</small><b>{fmt(riskResult.quantity_units)}</b></div><div><small>LOTS</small><b>{fmt(riskResult.lots)}</b></div><div><small>LOSS AT STOP</small><b>{money(riskResult.max_loss_at_stop)}</b></div><div><small>1R / 2R / 3R PROFIT</small><b>{riskResult.max_profit_targets.map(value=>money(value)).join(' / ')}</b></div><div><small>STATUS</small><b>{riskResult.status}</b></div></div>{riskResult.warnings.map((warning,index)=><div className="options-error" key={index}>{warning}</div>)}</>}
      <p className="options-footnote">The kill switch and limits block new risk sizing only. They do not close, hedge or modify existing broker positions and are not an exchange risk control.</p>
    </>}

    {tab === 'margin' && <>
      <div className="options-panel-heading"><div><h3>Official Upstox multi-asset margin estimate</h3><p>Uses the broker's read-only margin calculator for supported equity/index options and futures plus currency and commodity futures. Access is restricted to staff or usernames in TRADEX_BROKER_API_ALLOWED_USERS. It does not place or modify orders.</p></div><button type="button" onClick={loadMarginContracts} disabled={marginContractsLoading || provider !== 'upstox'}>{marginContractsLoading ? 'Loading F&O master…' : 'Load / refresh F&O master'}</button></div>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Account funds &amp; margin · Upstox V3</h3><p>Broker-reported available funds, pledged collateral, used margin and unavailable balances. This is account state, not a forecast.</p></div><button type="button" onClick={loadBrokerFundsSnapshot} disabled={brokerFundsLoading || provider !== 'upstox'}>{brokerFundsLoading ? 'Refreshing funds…' : 'Refresh account funds'}</button></div>
        {provider !== 'upstox' && <div className="options-empty">Switch to Upstox to view linked account funds. Yahoo Finance has no broker account-funds API.</div>}
        {brokerFundsCheckedAt && <p className="options-footnote">Last successful funds sync: {brokerFundsAgeSeconds}s ago · Refresh policy follows the portfolio-margin interval ({brokerMarginRefreshLabel(brokerPortfolioMarginRefreshSeconds)}).{brokerFundsIsStale ? ' · STALE' : ''}</p>}
        {brokerFundsIsStale && <div className="options-error">The last successful account-funds snapshot is stale. The previous broker response is retained.</div>}
        {brokerFundsRefreshError && <div className="options-error">Latest account-funds refresh failed: {brokerFundsRefreshError}. {brokerFundsSnapshot ? 'Showing the last successful funds snapshot.' : ''}</div>}
        {brokerFundsSnapshot?.funds && <>
          <div className="options-kpis">
            <div><small>AVAILABLE TO TRADE</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.total)}</b></div>
            <div><small>CASH AVAILABLE</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.total)}</b></div>
            <div><small>PLEDGE AVAILABLE</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.pledge_available_to_trade.total)}</b></div>
            <div><small>CASH MARGIN USED</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.total)}</b></div>
            <div><small>PLEDGE MARGIN USED</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.pledge_available_to_trade.margin_used.total)}</b></div>
            <div><small>UNSETTLED PROFIT</small><b>{brokerFundsSnapshot.funds.unavailable_to_trade.cash_unavailable_to_trade.unsettled_profit.todays_profit == null || brokerFundsSnapshot.funds.unavailable_to_trade.cash_unavailable_to_trade.unsettled_profit.previous_days == null ? '—' : money(brokerFundsSnapshot.funds.unavailable_to_trade.cash_unavailable_to_trade.unsettled_profit.todays_profit + brokerFundsSnapshot.funds.unavailable_to_trade.cash_unavailable_to_trade.unsettled_profit.previous_days)}</b></div>
          </div>
          <div className="options-table-wrap"><table className="options-table"><thead><tr><th>ACCOUNT COMPONENT</th><th>AMOUNT</th></tr></thead><tbody>
            <tr><td>Cash opening balance</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.cash.opening_balance)}</td></tr>
            <tr><td>Pay-ins today</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.cash.added_today)}</td></tr>
            <tr><td>Withdrawals today</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.cash.withdrawn_today)}</td></tr>
            <tr><td>Stock-sale credits</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.cash.amount_from_stock_sale)}</td></tr>
            <tr><td>Unpaid charges</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.cash.unpaid_charges)}</td></tr>
            <tr><td>Cash SPAN + exposure</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.span_exposure)}</td></tr>
            <tr><td>Cash VaR / ELM</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.cash_margin_var_elm)}</td></tr>
            <tr><td>Option premium blocked</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.premium_present)}</td></tr>
            <tr><td>Delivery margin</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.delivery_margin.total)}</td></tr>
            <tr><td>MTF margin used</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.mtf)}</td></tr>
            <tr><td>Realised loss blocked</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.loss.realised)}</td></tr>
            <tr><td>Unrealised loss blocked</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.cash_available_to_trade.margin_used.loss.unrealised)}</td></tr>
            <tr><td>Margin from pledged equity</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.pledge_available_to_trade.margin_from_pledge.equity)}</td></tr>
            <tr><td>Margin from pledged mutual funds</td><td>{money(brokerFundsSnapshot.funds.available_to_trade.pledge_available_to_trade.margin_from_pledge.mutual_funds)}</td></tr>
            <tr><td>Unavailable pledged equity</td><td>{money(brokerFundsSnapshot.funds.unavailable_to_trade.pledge_unavailable_to_trade.equity)}</td></tr>
            <tr><td>Unavailable pledged mutual funds</td><td>{money(brokerFundsSnapshot.funds.unavailable_to_trade.pledge_unavailable_to_trade.mutual_funds)}</td></tr>
          </tbody></table></div>
          <p className="options-footnote">{brokerFundsSnapshot.disclaimer} Upstox documents a daily funds-service maintenance window from 12:00 AM to 5:30 AM IST.</p>
        </>}
      </section>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Current broker portfolio margin</h3><p>Requests an official read-only Upstox margin estimate for supported open F&amp;O positions, including eligible equity/index options and equity/index/currency/commodity futures. Unsupported positions are listed, never substituted.</p></div><label>Auto refresh <select value={brokerPortfolioMarginRefreshSeconds} onChange={e=>setBrokerPortfolioMarginRefreshSeconds(normalizeBrokerMarginRefreshInterval(e.target.value))}><option value={0}>Off</option><option value={300}>5 minutes</option><option value={900}>15 minutes</option></select></label><button type="button" onClick={estimateLiveBrokerPortfolioMargin} disabled={brokerPortfolioMarginLoading || provider !== 'upstox'}>{brokerPortfolioMarginLoading ? 'Requesting broker estimate…' : 'Sync live portfolio margin'}</button></div>
        {brokerPortfolioMarginCheckedAt && <p className="options-footnote">Last successful broker margin sync: {brokerPortfolioMarginAgeSeconds}s ago · Auto refresh {brokerMarginRefreshLabel(brokerPortfolioMarginRefreshSeconds)}{brokerPortfolioMarginIsStale ? ' · STALE' : ''}</p>}
        {brokerPortfolioMarginIsStale && <div className="options-error">The last successful broker margin estimate is stale. The previous result is retained until a fresh Upstox response succeeds.</div>}
        {brokerPortfolioMarginRefreshError && <div className="options-error">Latest margin refresh failed: {brokerPortfolioMarginRefreshError}. {brokerPortfolioMargin ? 'Showing the last successful estimate.' : ''}</div>}
        {provider !== 'upstox' && <div className="options-empty">Switch to Upstox to request current broker portfolio margin. No Yahoo or demo estimate is shown.</div>}
        {brokerPortfolioMargin && <>
          {brokerPortfolioMargin.status === 'NO_ELIGIBLE_POSITIONS' ? <div className="options-empty">{brokerPortfolioMargin.detail}</div> : <div className="options-kpis">
            <div><small>REQUIRED MARGIN</small><b>{money(brokerPortfolioMargin.margin?.required_margin)}</b></div>
            <div><small>FINAL MARGIN</small><b>{money(brokerPortfolioMargin.margin?.final_margin)}</b></div>
            <div><small>ELIGIBLE OPEN LEGS</small><b>{brokerPortfolioMargin.instrument_count}</b></div>
            <div><small>STATUS</small><b>{brokerPortfolioMargin.status}</b></div>
          </div>}
          {brokerPortfolioMargin.instruments?.length > 0 && <div className="options-table-wrap"><table className="options-table"><thead><tr><th>INSTRUMENT</th><th>QUANTITY</th><th>SIDE</th><th>PRODUCT</th></tr></thead><tbody>{brokerPortfolioMargin.instruments.map(item=><tr key={item.instrument_key+'-'+item.product}><td>{item.instrument_key}</td><td>{fmt(item.quantity)}</td><td>{item.transaction_type}</td><td>{item.product}</td></tr>)}</tbody></table></div>}
          {brokerPortfolioMargin.skipped_positions?.length > 0 && <p className="options-footnote">Excluded positions: {brokerPortfolioMargin.skipped_positions.map(item=>item.instrument+': '+item.reason).join(' · ')}</p>}
          <p className="options-footnote">{brokerPortfolioMargin.disclaimer || brokerPortfolioMargin.detail}</p>
        </>}
      </section>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Broker margin cross-check</h3><p>Compares the official open-position calculator result with the broker-reported account margin already in use. This is a diagnostic comparison, not a reconciliation guarantee.</p></div></div>
        {brokerMarginComparisonAvailable ? <div className="options-kpis">
          <div><small>ACCOUNT MARGIN USED</small><b>{money(brokerReportedMarginUsed)}</b></div>
          <div><small>OPEN-POSITION CALCULATOR</small><b>{money(brokerCalculatedMargin)}</b></div>
          <div><small>ESTIMATE MINUS REPORTED</small><b className={brokerMarginComparisonDifference >= 0 ? 'positive' : 'negative'}>{money(brokerMarginComparisonDifference)}</b></div>
          <div><small>AVAILABLE TO TRADE</small><b>{money(brokerFundsSnapshot.funds.available_to_trade.total)}</b></div>
        </div> : <div className="options-empty">Cross-check is unavailable until both complete Upstox funds data and a complete open-position margin estimate are available. Partial or excluded-position estimates are not compared.</div>}
        <p className="options-footnote">The calculator covers validated open F&amp;O positions only. Account margin used can also include pending orders, delivery settlement, MTF, other account activity and pledged-margin allocation; differences are expected and must not be interpreted as missing funds or a liquidation signal.</p>
      </section>
      {provider !== 'upstox' && <div className="options-empty">Switch to Upstox to request official broker margin estimates. No Yahoo or estimated substitute is shown.</div>}
      <form className="options-toolbar strategy-inputs" onSubmit={estimateBrokerMargin}>
        <label>Search contract <input type="search" value={marginContractSearch} onChange={e=>setMarginContractSearch(e.target.value)} placeholder="Symbol, underlying or segment" /></label>
        <p className="options-footnote">{marginContracts.length ? `${fmt(marginContracts.length)} active contracts loaded. Search to narrow the selector; each leg is validated against the current Upstox master.` : 'Load the Upstox F&O master before selecting margin legs.'}</p>
        <label>Product <select value={marginProduct} onChange={e=>setMarginProduct(e.target.value)}><option value="I">Intraday (I)</option><option value="D">Carry-forward (D)</option></select></label>
        {marginLegs.map((leg,index)=><div className="options-toolbar strategy-inputs" key={index}>
          <label>Contract <select required value={leg.instrument_key} onChange={e=>updateMarginLeg(index,'instrument_key',e.target.value)}><option value="">Choose supported F&amp;O contract</option>{marginContracts.filter(item=>{const query=marginContractSearch.trim().toLowerCase();return item.instrument_key === leg.instrument_key || !query || [item.trading_symbol,item.underlying_symbol,item.segment,item.instrument_type].some(value=>String(value || '').toLowerCase().includes(query));}).slice(0,500).map(item=><option key={item.instrument_key} value={item.instrument_key}>{item.trading_symbol || item.name} · {item.segment} · {item.instrument_type} · {item.expiry} · lot {item.lot_size}</option>)}</select></label>
          <label>Quantity (units) <input type="number" min="1" step="1" required value={leg.quantity} onChange={e=>updateMarginLeg(index,'quantity',e.target.value)} placeholder="Lot multiple"/></label>
          <label>Transaction <select value={leg.transaction_type} onChange={e=>updateMarginLeg(index,'transaction_type',e.target.value)}><option value="BUY">BUY</option><option value="SELL">SELL</option></select></label>
          <label>Price (optional) <input type="number" min="0.01" step="any" value={leg.price} onChange={e=>updateMarginLeg(index,'price',e.target.value)} placeholder="Broker default"/></label>
          {marginLegs.length > 1 && <button type="button" onClick={()=>setMarginLegs(current=>current.filter((_,i)=>i!==index))}>Remove leg</button>}
        </div>)}
        <button type="button" disabled={marginLegs.length>=20} onClick={()=>setMarginLegs(current=>[...current,{instrument_key:'',quantity:'',transaction_type:'BUY',price:''}])}>Add leg</button>
        <button type="submit" disabled={marginEstimateLoading || provider !== 'upstox' || marginContractsLoading || marginContracts.length === 0}>{marginEstimateLoading ? 'Requesting broker estimate…' : 'Calculate official margin'}</button>
      </form>
      {marginEstimate && <section className="options-risk-policy">
        <div className="options-kpis">
          <div><small>REQUIRED MARGIN</small><b>{money(marginEstimate.margin.required_margin)}</b></div>
          <div><small>FINAL MARGIN</small><b>{money(marginEstimate.margin.final_margin)}</b></div>
          <div><small>LEGS</small><b>{marginEstimate.instrument_count}</b></div>
          <div><small>PRODUCT</small><b>{marginEstimate.product}</b></div><div><small>EXPIRIES</small><b>{marginEstimate.expiries?.join(', ') || '—'}</b></div>
        </div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CONTRACT</th><th>SPAN</th><th>EXPOSURE</th><th>NET BUY PREMIUM</th><th>TOTAL</th></tr></thead><tbody>{(marginEstimate.margin.margins || []).map((item,index)=><tr key={index}><td><b>{marginEstimate.contract_details?.[index]?.trading_symbol || 'Leg '+(index+1)}</b><small>{marginEstimate.contract_details?.[index]?.segment} · {marginEstimate.contract_details?.[index]?.instrument_type} · {marginEstimate.contract_details?.[index]?.expiry}</small></td><td>{money(item.span_margin)}</td><td>{money(item.exposure_margin)}</td><td>{money(item.net_buy_premium)}</td><td>{money(item.total_margin)}</td></tr>)}</tbody></table></div>
        <p className="options-footnote">{marginEstimate.disclaimer}</p>
      </section>}
    </>}

    {tab === 'fills' && <>
      <div className="options-panel-heading"><div><h3>Broker executed fills</h3><p>Read-only trade history from Upstox across equity, F&amp;O, commodity, currency derivatives and mutual funds. Partial executions can appear as separate fills.</p></div></div>
      {provider !== 'upstox' && <div className="options-empty">Switch to Upstox to view your linked broker fills. Yahoo Finance has no personal execution history.</div>}
      <form className="options-toolbar strategy-inputs" onSubmit={event=>{event.preventDefault();loadBrokerTradeHistory(1);}}>
        <label>From <input type="date" required value={brokerTradeStartDate} onChange={event=>{setBrokerTradeStartDate(event.target.value);setBrokerTradeHistory(null);setBrokerTradeCharges(null);}}/></label>
        <label>To <input type="date" required value={brokerTradeEndDate} onChange={event=>{setBrokerTradeEndDate(event.target.value);setBrokerTradeHistory(null);}}/></label>
        <label>Segment <select value={brokerTradeSegment} onChange={event=>{setBrokerTradeSegment(event.target.value);setBrokerTradeHistory(null);}}><option value="">All segments</option><option value="EQ">Equity</option><option value="FO">Futures &amp; Options</option><option value="COM">Commodity</option><option value="CD">Currency Derivatives</option><option value="MF">Mutual Funds</option></select></label>
        <label>Rows per page <select value={brokerTradePageSize} onChange={event=>{setBrokerTradePageSize(Number(event.target.value));setBrokerTradeHistory(null);}}><option value={50}>50</option><option value={100}>100</option><option value={250}>250</option><option value={500}>500</option></select></label>
        <button type="submit" disabled={brokerTradeHistoryLoading || provider !== 'upstox'}>{brokerTradeHistoryLoading ? 'Loading broker fills…' : 'Load executed fills'}</button>
      </form>
      {brokerTradeHistoryError && <div className="options-error">{brokerTradeHistoryError}</div>}
      {brokerTradeHistory && <>
        <div className="options-kpis">
          <div><small>VALID FILLS</small><b>{brokerTradeHistory.trade_count}</b></div>
          <div><small>TOTAL RECORDS</small><b>{brokerTradeHistory.pagination?.total_records ?? '—'}</b></div>
          <div><small>PAGE</small><b>{brokerTradeHistory.pagination?.page_number ?? brokerTradePage} / {brokerTradeHistory.pagination?.total_pages ?? '—'}</b></div>
          <div><small>SKIPPED ROWS</small><b>{brokerTradeHistory.skipped_rows?.length || 0}</b></div>
        </div>
        {brokerTradeHistory.trades?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>TRADE DATE</th><th>INSTRUMENT</th><th>SEGMENT</th><th>CONTRACT</th><th>SIDE</th><th>QUANTITY</th><th>FILL PRICE</th><th>TRADE AMOUNT</th><th>TRADE ID</th></tr></thead><tbody>{brokerTradeHistory.trades.map((item,index)=><tr key={item.trade_id || item.instrument_token+'-'+item.trade_date+'-'+index}><td>{item.trade_date}</td><td>{item.symbol || item.scrip_name || item.instrument_token || '—'}</td><td>{item.segment || '—'}</td><td>{item.option_type ? item.option_type+' '+(item.strike_price ?? '')+' · '+(item.expiry || '') : item.expiry || '—'}</td><td className={item.transaction_type === 'BUY' ? 'positive' : 'negative'}>{item.transaction_type}</td><td>{fmt(item.quantity)}</td><td>{money(item.price)}</td><td>{money(item.amount)}</td><td>{item.trade_id || '—'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No executed fills were returned for this page and date range.</div>}
        <div className="options-toolbar"><button type="button" disabled={brokerFillsImporting || provider !== 'upstox' || !brokerTradeHistory.trades?.length} onClick={importBrokerTradeHistoryPage}>{brokerFillsImporting ? 'Importing page…' : 'Import this page to private journal'}</button></div>
        {brokerTradeHistory.skipped_rows?.length > 0 && <p className="options-footnote">Rows excluded after validation: {brokerTradeHistory.skipped_rows.map(item=>'row '+item.row+': '+item.reason).join(' · ')}</p>}
        <div className="options-toolbar"><button type="button" disabled={brokerTradeHistoryLoading || brokerTradePage <= 1} onClick={()=>loadBrokerTradeHistory(brokerTradePage-1)}>Previous page</button><button type="button" disabled={brokerTradeHistoryLoading || !brokerTradeHistory.pagination?.total_pages || brokerTradePage >= brokerTradeHistory.pagination.total_pages} onClick={()=>loadBrokerTradeHistory(brokerTradePage+1)}>Next page</button></div>
        <p className="options-footnote">{brokerTradeHistory.disclaimer} Upstox exposes up to the last three financial years of history. Importing stores a private local copy for linking; it does not infer broker charges.</p>
      </>}
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Official Upstox trade charges</h3><p>Broker-reported aggregate charges for one segment and financial-year date range; this is not a per-trade allocation.</p></div></div>
        <div className="options-toolbar strategy-inputs">
          <label>Charge segment <select value={brokerChargeSegment} onChange={event=>{setBrokerChargeSegment(event.target.value);setBrokerTradeCharges(null);}}><option value="EQ">Equity</option><option value="FO">Futures &amp; Options</option><option value="COM">Commodity</option><option value="CD">Currency derivatives</option></select></label>
          <button type="button" disabled={brokerTradeChargesLoading || provider !== 'upstox'} onClick={loadBrokerTradeCharges}>{brokerTradeChargesLoading ? 'Fetching charges…' : 'Fetch official charges for selected dates'}</button>
        </div>
        {brokerTradeChargesError && <div className="options-error">{brokerTradeChargesError}</div>}
        {brokerTradeCharges && <><div className="options-kpis">
          <div><small>TOTAL BROKER CHARGES</small><b>{money(brokerTradeCharges.charges_breakdown.total)}</b></div>
          <div><small>BROKERAGE</small><b>{money(brokerTradeCharges.charges_breakdown.brokerage)}</b></div>
          <div><small>GST</small><b>{money(brokerTradeCharges.charges_breakdown.taxes.gst)}</b></div>
          <div><small>STT</small><b>{money(brokerTradeCharges.charges_breakdown.taxes.stt)}</b></div>
          <div><small>STAMP DUTY</small><b>{money(brokerTradeCharges.charges_breakdown.taxes.stamp_duty)}</b></div>
          <div><small>TRANSACTION / SEBI</small><b>{money(brokerTradeCharges.charges_breakdown.charges.transaction)} / {money(brokerTradeCharges.charges_breakdown.charges.sebi_turnover)}</b></div>
        </div><p className="options-footnote">{brokerTradeCharges.start_date} to {brokerTradeCharges.end_date} · {brokerTradeCharges.segment} · FY {brokerTradeCharges.financial_year}. {brokerTradeCharges.disclaimer}</p></>}
      </section>
      <section className="options-risk-policy">
        <div className="options-panel-heading"><div><h3>Private imported fills · Journal reconciliation</h3><p>Import is idempotent by Upstox trade ID. Select option fills for the same NIFTY contract and link them as entry or exit to a journal trade.</p></div><button type="button" disabled={localBrokerFillsLoading} onClick={loadLocalBrokerFills}>{localBrokerFillsLoading ? 'Refreshing…' : 'Refresh imported fills'}</button></div>
        {brokerFillsError && <div className="options-error">{brokerFillsError}</div>}
        {brokerFillsMessage && <div className="options-empty">{brokerFillsMessage}</div>}
        <div className="options-toolbar strategy-inputs">
          <label>Journal trade <select value={brokerFillJournalTradeId} onChange={event=>setBrokerFillJournalTradeId(event.target.value)}><option value="">Choose journal trade</option>{(journalData?.trades || []).map(trade=><option key={trade.id} value={trade.id}>{trade.underlying} {trade.strike} {trade.option_type} {trade.expiry} · {trade.side} · qty {trade.quantity}</option>)}</select></label>
          <label>Fill role <select value={brokerFillLinkRole} onChange={event=>setBrokerFillLinkRole(event.target.value)}><option value="ENTRY">Entry fills</option><option value="EXIT">Exit fills</option></select></label>
          <button type="button" disabled={brokerFillsLinking || !brokerFillJournalTradeId || !selectedBrokerFillIds.length} onClick={linkSelectedBrokerFills}>{brokerFillsLinking ? 'Linking…' : 'Link selected fills ('+selectedBrokerFillIds.length+')'}</button>
        </div>
        {localBrokerFills?.fills?.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>SELECT</th><th>DATE</th><th>INSTRUMENT</th><th>CONTRACT</th><th>SIDE</th><th>QTY</th><th>PRICE</th><th>JOURNAL LINK</th></tr></thead><tbody>{localBrokerFills.fills.map(item=><tr key={item.id}><td><input type="checkbox" disabled={!!item.journal_trade_id || !['CE','PE'].includes(item.option_type) || !item.strike_price || !item.expiry} checked={selectedBrokerFillIds.includes(item.id)} onChange={event=>setSelectedBrokerFillIds(current=>event.target.checked ? [...current,item.id] : current.filter(id=>id!==item.id))}/></td><td>{item.trade_date}</td><td>{item.symbol || item.scrip_name || item.instrument_token || '—'}</td><td>{item.option_type ? item.option_type+' '+(item.strike_price ?? '')+' · '+(item.expiry || '') : 'Non-option fill'}</td><td className={item.transaction_type === 'BUY' ? 'positive' : 'negative'}>{item.transaction_type}</td><td>{fmt(item.quantity)}</td><td>{money(item.price)}</td><td>{item.journal_trade_id ? '#'+item.journal_trade_id+' · '+item.journal_role : 'Not linked'}</td></tr>)}</tbody></table></div> : <div className="options-empty">No locally imported fills yet. Load a broker history page above and import it.</div>}
        <p className="options-footnote">Only fills owned by this account can be linked. The journal verifies underlying, option type, strike, expiry, side and total quantity. Fill-derived P&amp;L is reported separately; journal entry/exit prices are not overwritten. Historical fills do not contain the full broker charge ledger, so net P&amp;L uses only user-entered journal charges.</p>
      </section>
    </>}
    {tab === 'journal' && <>
      <form className="options-toolbar strategy-inputs" onSubmit={createOptionTrade}>
        <label>Underlying <input maxLength={24} required value={journalForm.underlying} onChange={e=>setJournalForm({...journalForm,underlying:e.target.value.toUpperCase()})} placeholder="NIFTY, BANKNIFTY, RELIANCE"/></label>
        <label>Expiry <input type="date" required value={journalForm.expiry} onChange={e=>setJournalForm({...journalForm,expiry:e.target.value})}/></label>
        <label>Strike <input type="number" min="0.01" step="any" required value={journalForm.strike} onChange={e=>setJournalForm({...journalForm,strike:e.target.value})}/></label>
        <label>Type <select value={journalForm.option_type} onChange={e=>setJournalForm({...journalForm,option_type:e.target.value})}><option>CE</option><option>PE</option></select></label>
        <label>Side <select value={journalForm.side} onChange={e=>setJournalForm({...journalForm,side:e.target.value})}><option>BUY</option><option>SELL</option></select></label>
        <label>Quantity (units) <input type="number" min="1" required value={journalForm.quantity} onChange={e=>setJournalForm({...journalForm,quantity:e.target.value})}/></label>
        <label>Entry premium <input type="number" min="0.01" step="any" required value={journalForm.entry_premium} onChange={e=>setJournalForm({...journalForm,entry_premium:e.target.value})}/></label>
        <label>Charges total <input type="number" min="0" step="any" value={journalForm.charges} onChange={e=>setJournalForm({...journalForm,charges:e.target.value})}/></label>
        <label>Strategy budget ID <select value={journalForm.strategy_id} onChange={e=>setJournalForm({...journalForm,strategy_id:e.target.value})}><option value="">No strategy budget</option>{strategyPresets.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label>Setup notes <input value={journalForm.setup} onChange={e=>setJournalForm({...journalForm,setup:e.target.value})} placeholder="e.g. 15m BOS / opening-range sweep"/></label>
        <label>Entry notes <input value={journalForm.entry_notes} onChange={e=>setJournalForm({...journalForm,entry_notes:e.target.value})}/></label>
        <label>Tags (comma separated) <input value={journalForm.tags} onChange={e=>setJournalForm({...journalForm,tags:e.target.value})} placeholder="breakout, vwap, disciplined"/></label>
        <label>Link paper signal <select value={journalForm.paper_signal_id} onChange={e=>setJournalForm({...journalForm,paper_signal_id:e.target.value})}><option value="">No linked signal</option>{paperSignals.map(signal=><option key={signal.id} value={signal.id}>{signal.underlying || 'NIFTY'} {signal.signal} · {signal.strike ?? '—'} · {signal.outcome} · {new Date(signal.created_at).toLocaleString('en-IN')}</option>)}</select></label>
        <button type="submit">Save open trade</button>
      </form>
      {journalData && <>
        <div className="options-kpis"><div><small>NET REALIZED P&L</small><b className={journalData.performance.net_realized_pnl>=0?'positive':'negative'}>{money(journalData.performance.net_realized_pnl)}</b></div><div><small>WIN RATE</small><b>{journalData.performance.win_rate_percent == null?'—':fmt(journalData.performance.win_rate_percent)+'%'}</b></div><div><small>EXPECTANCY</small><b>{money(journalData.performance.expectancy_per_closed_trade)}</b></div><div><small>PROFIT FACTOR</small><b>{journalData.performance.profit_factor ?? '—'}</b></div><div><small>MAX DRAWDOWN</small><b>{money(journalData.performance.maximum_drawdown)}</b></div><div><small>OPEN / CLOSED</small><b>{journalData.performance.open_trades} / {journalData.performance.closed_trades}</b></div></div>
        <div className="options-empty">Manual records only. Close each trade using its actual exit premium and final charges. Open trades are excluded from realized performance.</div>
        {journalData.paper_signal_attribution && <div className="options-empty">Paper-signal links: {journalData.paper_signal_attribution.linked_trade_count} trades · Underlying outcomes: {Object.entries(journalData.paper_signal_attribution.underlying_signal_outcomes || {}).map(([key, value]) => key + ' ' + value).join(' · ') || '—'} · Premium marks: {Object.entries(journalData.paper_signal_attribution.signal_premium_statuses || {}).map(([key, value]) => key + ' ' + value).join(' · ') || '—'} · Broker-fill gross P&amp;L by signal outcome: {Object.entries(journalData.paper_signal_attribution.broker_fill_gross_realized_pnl_by_signal_outcome || {}).map(([key, value]) => key + ' ' + money(value)).join(' · ') || '—'}<small>{journalData.paper_signal_attribution.method}</small></div>}
        {journalData.trades.length ? journalData.trades.map(trade=><div className="options-toolbar strategy-inputs" key={trade.id}>
          <b>{trade.underlying} {trade.strike} {trade.option_type} · {trade.side}</b><span>{trade.status}</span><span>{trade.strategy_id ? (strategyPresets.find(item=>item.id===trade.strategy_id)?.name || trade.strategy_id) : 'No strategy budget'}</span><span>Entry {money(trade.entry_premium)} × {trade.quantity}</span>{trade.broker_fill_reconciliation?.status !== 'UNLINKED' && <p className="options-footnote">Broker fills: {trade.broker_fill_reconciliation.status} · entry {trade.broker_fill_reconciliation.entry_quantity}/{trade.quantity} · exit {trade.broker_fill_reconciliation.exit_quantity}/{trade.quantity} · gross realised {money(trade.broker_fill_reconciliation.gross_realized_pnl)} · after manual charges {money(trade.broker_fill_reconciliation.net_after_manual_charges)}</p>}
          {trade.status==='OPEN' ? <><label>Exit premium <input type="number" min="0.01" step="any" value={exitPremiums[trade.id] || ''} onChange={e=>setExitPremiums({...exitPremiums,[trade.id]:e.target.value})}/></label><button onClick={()=>closeOptionTrade(trade.id,trade.charges)}>Close trade</button></> : <span className={trade.net_pnl>=0?'positive':'negative'}>Net {money(trade.net_pnl)}</span>}
          <div className="options-toolbar strategy-inputs">
            <span>Tags: {(trade.tags || []).join(', ') || '—'} · Review: {trade.review_status || 'PENDING'}</span>
            <label>Review tags <input value={(journalReviewDrafts[trade.id] || {}).tags ?? (trade.tags || []).join(', ')} onChange={e=>setJournalReviewDrafts({...journalReviewDrafts,[trade.id]:{...(journalReviewDrafts[trade.id] || {}),tags:e.target.value}})} placeholder="setup, execution, lesson"/></label>
            <label>Review status <select value={(journalReviewDrafts[trade.id] || {}).review_status ?? trade.review_status ?? 'PENDING'} onChange={e=>setJournalReviewDrafts({...journalReviewDrafts,[trade.id]:{...(journalReviewDrafts[trade.id] || {}),review_status:e.target.value}})}><option value="PENDING">Pending</option><option value="REVIEWED">Reviewed</option></select></label>
            <label>Review notes <input value={(journalReviewDrafts[trade.id] || {}).review_notes ?? trade.review_notes ?? ''} onChange={e=>setJournalReviewDrafts({...journalReviewDrafts,[trade.id]:{...(journalReviewDrafts[trade.id] || {}),review_notes:e.target.value}})} placeholder="What worked / what to improve"/></label>
            {trade.paper_signal_id && <span>Linked signal #{trade.paper_signal_id}: {trade.paper_signal_outcome || 'PENDING'} · premium {trade.paper_signal_premium_status || 'UNAVAILABLE'}</span>}
            <div className="options-toolbar strategy-inputs">
              <label>Trade screenshots (PNG/JPEG/WebP, max 5 MB)
                <input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setJournalEvidenceFiles({...journalEvidenceFiles,[trade.id]:e.target.files?.[0] || null})}/>
              </label>
              <button type="button" disabled={!journalEvidenceFiles[trade.id] || journalEvidenceBusy[trade.id]} onClick={()=>uploadOptionTradeEvidence(trade.id)}>{journalEvidenceBusy[trade.id] ? 'Uploading…' : 'Upload screenshot'}</button>
              {(trade.evidence || []).map(item=><span key={item.id}>{item.original_name}{item.caption ? ' · '+item.caption : ''} <button type="button" onClick={()=>openOptionTradeEvidence(item.id)}>View</button> <button type="button" onClick={()=>deleteOptionTradeEvidence(item.id)}>Remove</button></span>)}
              <small>Evidence is private to this account. Up to five screenshots per trade; private storage and production backups must be configured by the operator.</small>
            </div>
            <button onClick={()=>saveOptionTradeReview(trade.id)}>Save review</button>
          </div>
          <button onClick={()=>deleteOptionTrade(trade.id)}>Delete</button>
        </div>) : <div className="options-empty">No options trades saved yet.</div>}
      </>}
      {!journalData && <div className="options-empty">Sign in to create and review your equity/index options journal.</div>}
    </>}

    {tab === 'alerts' && <>
      <form className="options-toolbar strategy-inputs" onSubmit={createAlert}>
        <label>Alert type <select value={alertForm.alert_type} onChange={e=>setAlertForm({...alertForm,alert_type:e.target.value})}><option value="PRICE">Underlying price</option><option value="OPTION_PREMIUM">Option premium</option><option value="PCR">PCR</option><option value="OI">Open interest</option><option value="IV">Implied volatility</option><option value="SMC_EVENT">Smart Money event</option></select></label>
        <label>Condition <select value={alertForm.operator} onChange={e=>setAlertForm({...alertForm,operator:e.target.value})}><option value="ABOVE">Above</option><option value="BELOW">Below</option></select></label>
        {alertForm.alert_type !== 'SMC_EVENT' && <label>Threshold <input required type="number" step="any" value={alertForm.threshold} onChange={e=>setAlertForm({...alertForm,threshold:e.target.value})}/></label>}
        {alertForm.alert_type === 'SMC_EVENT' && <>
          <label>SMC event <select value={alertForm.smc_event} onChange={e=>setAlertForm({...alertForm,smc_event:e.target.value})}><option value="BOS">Break of structure</option><option value="CHOCH">Change of character</option><option value="FVG">Fair value gap</option><option value="LIQUIDITY_SWEEP">Liquidity sweep</option><option value="FRESH_ORDER_BLOCK">Fresh order block</option></select></label>
          <label>Direction <select value={alertForm.smc_bias} onChange={e=>setAlertForm({...alertForm,smc_bias:e.target.value})}><option value="ANY">Any</option><option value="BULLISH">Bullish</option><option value="BEARISH">Bearish</option></select></label>
          <label>Timeframe <select value={alertForm.interval} onChange={e=>setAlertForm({...alertForm,interval:e.target.value})}><option value="5min">5 minutes</option><option value="15min">15 minutes</option><option value="30min">30 minutes</option><option value="1h">1 hour</option><option value="4h">4 hours</option><option value="1day">1 day</option></select></label>
        </>}
        {alertForm.alert_type !== 'PCR' && <label>Underlying <input value={alertForm.symbol} onChange={e=>setAlertForm({...alertForm,symbol:e.target.value.toUpperCase()})}/></label>}
        {['OPTION_PREMIUM','OI','IV'].includes(alertForm.alert_type) && <><label>Option <select value={alertForm.option_type} onChange={e=>setAlertForm({...alertForm,option_type:e.target.value})}><option>CE</option><option>PE</option></select></label><label>Strike <input required type="number" value={alertForm.strike} onChange={e=>setAlertForm({...alertForm,strike:e.target.value})}/></label></>}
        <label className="alert-email-toggle"><input type="checkbox" checked={alertForm.email_on_trigger} onChange={e=>setAlertForm({...alertForm,email_on_trigger:e.target.checked})}/> Email me when this alert triggers</label>
        <button type="submit">Create alert</button><button type="button" onClick={checkAlerts}>Check now</button>
      </form>
      <div className="options-empty">Alerts are account-scoped and one-shot. The workspace checks every 30 seconds; the scheduled worker can check while the browser is closed. Email is optional and requires an address on your account plus SMTP configuration (local development logs messages in the backend console). Option-chain alerts require Upstox. SMC alerts use the selected provider's candles and only trigger on timestamped events newer than the alert creation time.</div>
      {alertResults.filter(item=>item.triggered).map(item=><div className="options-error" key={item.id}>ALERT TRIGGERED · {item.symbol} · {item.alert_type==='SMC_EVENT' ? item.smc_event+' · '+item.event?.side : item.alert_type+' = '+fmt(item.value)}</div>)}
      {alerts.length ? alerts.map(alert=><div className="options-toolbar" key={alert.id}><b>{alert.symbol} · {alert.alert_type}</b><span>{alert.alert_type==='SMC_EVENT' ? alert.smc_event+' · '+alert.smc_bias+' · '+alert.interval : alert.operator+' '+alert.threshold}</span><span>{alert.is_active ? 'ACTIVE' : alert.triggered_at ? 'TRIGGERED' : 'PAUSED'}</span><span>{alert.email_on_trigger ? 'EMAIL ON' : 'EMAIL OFF'}</span><button onClick={()=>deleteAlert(alert.id)}>Delete</button></div>) : <div className="options-empty">No saved alerts. Sign in to create your first alert.</div>}
      <div className="options-panel-heading"><h3>Triggered alert history</h3><button onClick={loadAlertEvents}>Refresh history</button></div>
      {alertEvents.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>TIME</th><th>SYMBOL</th><th>TYPE</th><th>VALUE</th><th>THRESHOLD</th><th>SOURCE</th><th>SMC EVENT</th><th>EMAIL DELIVERY</th></tr></thead><tbody>{alertEvents.map(event=><tr key={event.id}><td>{new Date(event.triggered_at).toLocaleString('en-IN')}</td><td>{event.symbol}</td><td>{event.alert_type}</td><td>{fmt(event.value)}</td><td>{fmt(event.threshold)}</td><td>{event.provider}</td><td>{event.payload?.smc_event ? event.payload.smc_event+' · '+(event.payload.event?.side || '') : '—'}</td><td>{event.email_status || '—'}{event.email_attempts ? ` · ${event.email_attempts}/3` : ''}</td></tr>)}</tbody></table></div> : <div className="options-empty">No triggered alerts have been recorded yet.</div>}
    </>}

    {tab === 'paper' && <>
      <div className="options-panel-heading"><div><h3>Paper Signal Tracker</h3><p>Track CE/PE recommendations against subsequent NIFTY spot movement. No orders are placed.</p></div><div><button onClick={loadPaperSignals}>Refresh</button><button onClick={evaluatePaperSignals} disabled={paperEvaluating}>{paperEvaluating ? 'Evaluating…' : 'Evaluate pending signals'}</button></div></div>
      <div className="options-panel-heading"><h4>Underlying direction</h4></div>
      <div className="options-kpis">
        <div><small>PENDING</small><b>{paperStats.PENDING ?? 0}</b></div>
        <div><small>DIRECTION CORRECT</small><b>{paperStats.CORRECT ?? 0}</b></div>
        <div><small>DIRECTION INCORRECT</small><b>{paperStats.INCORRECT ?? 0}</b></div>
        <div><small>FLAT</small><b>{paperStats.FLAT ?? 0}</b></div>
      </div>
      <div className="options-panel-heading"><h4>Option premium mark change</h4></div>
      <div className="options-kpis">
        <div><small>PREMIUM PENDING</small><b>{paperPremiumStats.PENDING ?? 0}</b></div>
        <div><small>PREMIUM POSITIVE</small><b>{paperPremiumStats.POSITIVE ?? 0}</b></div>
        <div><small>PREMIUM NEGATIVE</small><b>{paperPremiumStats.NEGATIVE ?? 0}</b></div>
        <div><small>PREMIUM FLAT / UNAVAILABLE</small><b>{(paperPremiumStats.FLAT ?? 0) + (paperPremiumStats.UNAVAILABLE ?? 0)}</b></div>
      </div>
      <div className="options-empty">Underlying direction is scored after the configured number of new NIFTY candles. Premium change compares the saved entry ask with later distinct, fresh Upstox exchange bid snapshots for the exact same contract. It is an indicative mark-to-market percentage only—not a fill, net P&amp;L, or realized trade return. Configure evaluate_paper_signals in cron for scheduled observations while the browser is closed.</div>
      {paperEvaluationResults.length > 0 && <div className="options-empty">{paperEvaluationResults.filter(item=>item.updated).length} signal(s) updated · {paperEvaluationResults.filter(item=>item.status==='UNAVAILABLE').length} unavailable.</div>}
      {paperSignals.length ? <div className="options-table-wrap"><table className="options-table"><thead><tr><th>CREATED</th><th>SIGNAL</th><th>CONTRACT</th><th>ENTRY PREMIUM</th><th>REFERENCE SPOT</th><th>LATEST SPOT</th><th>SPOT CHANGE</th><th>HORIZON</th><th>UNDERLYING OUTCOME</th><th>LATEST OPTION BID</th><th>PREMIUM CHANGE</th><th>PREMIUM OBS.</th><th>PREMIUM STATUS</th></tr></thead><tbody>{paperSignals.map(item=><tr key={item.id}><td>{new Date(item.created_at).toLocaleString('en-IN')}</td><td className={item.signal==='CE'?'positive':'negative'}>{item.signal}</td><td>{item.strike == null ? '—' : fmt(item.strike)+' '+item.signal}<small>{item.expiry}</small></td><td>{item.entry_premium == null ? '—' : money(item.entry_premium)}</td><td>{fmt(item.reference_spot)}</td><td>{fmt(item.latest_spot)}</td><td className={(item.underlying_change_percent || 0)>=0?'positive':'negative'}>{item.underlying_change_percent == null ? '—' : fmt(item.underlying_change_percent)+'%'}</td><td>{item.observed_bars}/{item.horizon_bars}</td><td>{item.outcome}</td><td>{item.latest_option_bid == null ? '—' : money(item.latest_option_bid)}</td><td className={(item.premium_return_percent || 0)>=0?'positive':'negative'}>{item.premium_return_percent == null ? '—' : fmt(item.premium_return_percent)+'%'}</td><td>{item.premium_observations}/{item.premium_horizon_observations}</td><td>{item.premium_status}{item.premium_last_error ? <small title={item.premium_last_error}> · details</small> : null}</td></tr>)}</tbody></table></div> : <div className="options-empty">No paper signals saved yet. Generate a CE/PE recommendation in AI Assistant and save it to start tracking.</div>}
    </>}

    {tab === 'ai' && <>
      <div className="ai-options-actions"><button onClick={trainModel} disabled={training}>{training ? 'Training model…' : 'Train / refresh XGBoost model'}</button><button onClick={loadAI}>Generate recommendation</button></div>
      <div className="options-empty">Training uses historical NIFTY candles from the selected provider, with chronological 70/10/20 train/validation/holdout partitions. Holdout metrics are reported separately; model scores are not calibrated probabilities. SHAP explanations are included when the optional SHAP dependency is installed.</div>
      {trainingResult && <div className="options-kpis"><div><small>HOLDOUT ACCURACY</small><b>{(trainingResult.accuracy*100).toFixed(1)}%</b></div><div><small>BALANCED ACCURACY</small><b>{(trainingResult.balanced_accuracy*100).toFixed(1)}%</b></div><div><small>LOG LOSS</small><b>{fmt(trainingResult.log_loss)}</b></div><div><small>HOLDOUT ROWS</small><b>{trainingResult.untouched_holdout_rows}</b></div></div>}
      <div className="options-toolbar">
        <button onClick={trainPremiumModel} disabled={premiumTraining || provider !== 'upstox'}>{premiumTraining ? 'Training options model…' : 'Train options-premium XGBoost model'}</button>
        <button onClick={loadPremiumForecast} disabled={premiumForecastLoading || provider !== 'upstox'}>{premiumForecastLoading ? 'Forecasting…' : 'Forecast next option premiums'}</button>
      </div>
      <div className="options-empty">This separate regression model learns next-observation premium returns from archived real Upstox contracts. It uses a chronological 70/15/15 split, purges labels crossing partition boundaries and reports an untouched holdout. At least 500 paired observations, 10 contracts, 20 timestamps and 5 dates are required. It abstains until enough real history exists. Forecasts are not probabilities or trade instructions.</div>
      {premiumTrainingResult && <div className="ai-recommendation">
        <div className="ai-recommendation-head"><span>OPTIONS PREMIUM MODEL</span><b>{premiumTrainingResult.status}</b></div>
        <p>{premiumTrainingResult.detail || 'Model training completed from archived contract observations.'}</p>
        {premiumTrainingResult.data && <div className="options-kpis">
          <div><small>PAIRED SAMPLES</small><b>{fmt(premiumTrainingResult.data.sample_count)}</b></div>
          <div><small>CONTRACTS</small><b>{fmt(premiumTrainingResult.data.unique_contracts)}</b></div>
          <div><small>TIMESTAMPS</small><b>{fmt(premiumTrainingResult.data.unique_timestamps)}</b></div>
          <div><small>TRADING DATES</small><b>{fmt(premiumTrainingResult.data.unique_dates)}</b></div>
        </div>}
        {premiumTrainingResult.metrics && <div className="options-kpis">
          <div><small>HOLDOUT MAE (RETURN)</small><b>{fmt(premiumTrainingResult.metrics.mae_return*100)}%</b></div>
          <div><small>HOLDOUT RMSE</small><b>{fmt(premiumTrainingResult.metrics.rmse_return*100)}%</b></div>
          <div><small>DIRECTIONAL HIT RATE</small><b>{fmt(premiumTrainingResult.metrics.directional_accuracy_percent)}%</b></div>
          <div><small>BASELINE MAE</small><b>{fmt(premiumTrainingResult.metrics.baseline_mean_return_mae*100)}%</b></div>
          <div><small>HOLDOUT ROWS</small><b>{fmt(premiumTrainingResult.metrics.untouched_holdout_rows)}</b></div>
        </div>}
      </div>}
      {premiumForecast && <div className="ai-recommendation">
        <div className="ai-recommendation-head">
          <span>NEXT OBSERVATION PREMIUM FORECAST</span>
          <b>{premiumForecast.status}</b>
        </div>
        <p>{premiumForecast.detail || premiumForecast.disclaimer}</p>
        {premiumForecast.holdout_metrics && <p>
          Holdout MAE: {fmt(premiumForecast.holdout_metrics.mae_return * 100)}%
          {' · '}Directional hit rate: {fmt(premiumForecast.holdout_metrics.directional_accuracy_percent)}%
        </p>}
        {premiumForecast.forecasts && premiumForecast.forecasts.length > 0 ? (
          <>
            <div className="options-table-wrap">
              <table className="options-table">
                <thead>
                  <tr>
                    <th>CONTRACT</th>
                    <th>CURRENT PREMIUM</th>
                    <th>FORECAST PREMIUM</th>
                    <th>FORECAST RETURN</th>
                    <th>HORIZON</th>
                    <th>TOP SHAP ATTRIBUTIONS</th>
                  </tr>
                </thead>
                <tbody>
                  {premiumForecast.forecasts.map(item => (
                    <tr key={item.instrument_key}>
                      <td>{fmt(item.strike)} {item.option_type}</td>
                      <td>{money(item.current_premium)}</td>
                      <td>{money(item.predicted_next_observation_premium)}</td>
                      <td className={Number(item.predicted_next_observation_return_percent) >= 0 ? 'positive' : 'negative'}>
                        {fmt(item.predicted_next_observation_return_percent)}%
                      </td>
                      <td>{item.horizon}</td>
                      <td>{premiumAttributionLabel(item)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="options-footnote">
              SHAP values are local model-output attributions, not causal explanations or probabilities.
              Only the top ten ranked forecasts are explained to bound response time.
            </p>
          </>
        ) : (
          <div className="options-empty">
            No forecasts are available. Train the model once the archive meets its minimum history requirements.
          </div>
        )}
      </div>}
      {recommendation && <> 
      <div className="ai-recommendation"><div className="ai-recommendation-head"><span>MODEL OUTPUT</span><b className={recommendation.signal === 'CE' ? 'positive' : recommendation.signal === 'PE' ? 'negative' : ''}>{recommendation.signal}</b><small>{recommendation.status}</small></div><p>{recommendation.reason}</p>{recommendation.option && <div className="options-kpis"><div><small>CONTRACT</small><b>{recommendation.option.strike} {recommendation.option.type}</b></div><div><small>ENTRY</small><b>{money(recommendation.entry)}</b></div><div><small>STOP LOSS</small><b>{money(recommendation.stop_loss)}</b></div>{recommendation.targets.map((target,index)=><div key={target}><small>TARGET {index+1}</small><b>{money(target)}</b></div>)}</div>}
        {recommendation.option && <div className="options-kpis">
          <div><small>BID / ASK</small><b>{recommendation.option.bid == null || recommendation.option.ask == null ? 'Unavailable' : money(recommendation.option.bid) + ' / ' + money(recommendation.option.ask)}</b></div>
          <div><small>SPREAD</small><b>{recommendation.option.spread_percent == null ? 'Unavailable' : fmt(recommendation.option.spread_percent) + '%'}</b></div>
          <div><small>BID / ASK DEPTH</small><b>{recommendation.option.bid_qty == null || recommendation.option.ask_qty == null ? 'Unavailable' : fmt(recommendation.option.bid_qty) + ' / ' + fmt(recommendation.option.ask_qty)}</b></div>
          <div><small>VOLUME / OI</small><b>{recommendation.option.volume == null || recommendation.option.oi == null ? 'Unavailable' : fmt(recommendation.option.volume) + ' / ' + fmt(recommendation.option.oi)}</b></div>
        </div>}
        {recommendation.option && <div className="options-kpis">
          <div><small>EXCHANGE SNAPSHOT</small><b>{recommendation.option.quote_timestamp_status || 'UNVERIFIED'}</b><small>{recommendation.option.quote_timestamp ? new Date(recommendation.option.quote_timestamp).toLocaleTimeString('en-IN') : 'Unavailable'}</small></div>
          <div><small>SNAPSHOT AGE</small><b>{recommendation.option.quote_age_seconds == null ? '—' : fmt(recommendation.option.quote_age_seconds) + 's'}</b><small>Max {recommendation.option.quote_max_age_seconds ?? 60}s</small></div>
          <div><small>IV / DELTA</small><b>{recommendation.option.iv == null ? '—' : fmt(recommendation.option.iv) + ' / ' + fmt(recommendation.option.delta)}</b></div>
          <div><small>GAMMA / THETA / VEGA</small><b>{[recommendation.option.gamma,recommendation.option.theta,recommendation.option.vega].every(value=>value!=null) ? [recommendation.option.gamma,recommendation.option.theta,recommendation.option.vega].map(fmt).join(' / ') : 'Incomplete'}</b></div>
        </div>}
        {recommendation.option && <div className="options-empty">Quote source: {recommendation.option.quote_source || 'Upstox V3 Full Market Quotes'} · Snapshot age is measured from the exchange quote response timestamp, not from the older option-chain fetch. Missing/stale snapshots or incomplete Greeks cause NO TRADE. Last trade timestamp: {recommendation.option.last_trade_time ? new Date(Number(recommendation.option.last_trade_time)).toLocaleTimeString('en-IN') : 'Not provided'}.</div>}
<ul>{(recommendation.explanations || []).map((line,index)=><li key={index}>{line}</li>)}</ul><small>Execution: recommendation only. No order is sent to Upstox.</small></div>
      <div className="options-toolbar"><label>Outcome horizon <select value={paperHorizon} onChange={e=>setPaperHorizon(e.target.value)}><option value="2">2 candles</option><option value="4">4 candles</option><option value="8">8 candles</option><option value="12">12 candles</option><option value="20">20 candles</option></select></label><button onClick={savePaperSignal} disabled={paperSaving || provider !== 'upstox' || !['CE','PE'].includes(recommendation?.signal)}>{paperSaving ? 'Saving signal…' : 'Save recommendation to Paper Tracker'}</button></div>
      </>}
    </>}
  </div>;
}