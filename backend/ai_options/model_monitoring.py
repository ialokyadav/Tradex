"""Run read-only drift checks against currently active local model versions."""
from .ml import monitor_drift
from .model_registry import active_models, record_drift_report
from .premium_ml import monitor_premium_drift
from market.services import get_provider


def run_model_drift_checks(provider_filter=None):
    reports = []
    for entry in active_models():
        provider_name = entry.get('provider')
        if provider_filter and provider_name != provider_filter:
            continue
        model_type = entry.get('model_type')
        try:
            if model_type == 'nifty_direction':
                interval = entry.get('interval') or '15min'
                candles = get_provider(provider_name).candles('NIFTY 50', interval=interval, outputsize=500)
                report = monitor_drift(candles, provider_name, interval)
            elif model_type == 'nifty_option_premium':
                report = monitor_premium_drift(provider_name)
            else:
                continue
        except Exception as exc:
            report = {
                'status': 'MONITORING_UNAVAILABLE',
                'model_type': model_type,
                'model_version': entry.get('version'),
                'provider': provider_name,
                'reason': f'{type(exc).__name__}: {exc}',
            }
        reports.append(record_drift_report(model_type, entry['version'], report))
    return reports
