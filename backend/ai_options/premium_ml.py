"""Options-premium forecasting trained only from retained broker option-chain snapshots."""
import json
import math
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from .model_registry import get_active_model, new_model_version, register_model

MODEL_DIR = Path(__file__).resolve().parent / 'artifacts'
MODEL_PATH = MODEL_DIR / 'nifty_option_premium.json'
META_PATH = MODEL_DIR / 'nifty_option_premium_meta.json'
FEATURES = [
    'moneyness',
    'log_premium',
    'iv_annualized',
    'log_open_interest',
    'log_volume',
    'spread_pct',
    'delta',
    'gamma_scaled',
    'theta_scaled',
    'vega_scaled',
    'days_to_expiry',
    'is_call',
    'has_iv',
    'has_open_interest',
    'has_volume',
    'has_spread',
]
MIN_SAMPLES = 500
MIN_CONTRACTS = 10
MIN_TIMESTAMPS = 20
MIN_DATES = 5
MAX_LABEL_GAP_MINUTES = 30


def _number(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _iv_decimal(value):
    value = _number(value)
    if value is None or value <= 0:
        return None
    return value / 100 if value > 1 else value


def _features_for_contract(snapshot_time, expiry, spot, strike, option_type, leg):
    premium = _number(leg.get('ltp'))
    spot = _number(spot)
    strike = _number(strike)
    if premium is None or premium <= 0 or spot is None or spot <= 0 or strike is None or strike <= 0:
        return None

    iv = _iv_decimal(leg.get('iv'))
    oi = _number(leg.get('oi'))
    volume = _number(leg.get('volume'))
    bid = _number(leg.get('bid'))
    ask = _number(leg.get('ask'))
    has_spread = bid is not None and ask is not None and bid > 0 and ask >= bid
    spread_pct = (ask - bid) / premium if has_spread else 0.0
    greeks = {
        'delta': _number(leg.get('delta'), 0.0),
        'gamma': _number(leg.get('gamma'), 0.0),
        'theta': _number(leg.get('theta'), 0.0),
        'vega': _number(leg.get('vega'), 0.0),
    }
    try:
        expiry_date = date.fromisoformat(str(expiry))
        days = max((expiry_date - snapshot_time.date()).days, 0)
    except (TypeError, ValueError):
        return None

    vector = [
        spot / strike - 1.0,
        math.log1p(premium),
        iv or 0.0,
        math.log1p(max(oi or 0.0, 0.0)),
        math.log1p(max(volume or 0.0, 0.0)),
        max(0.0, min(spread_pct, 5.0)),
        greeks['delta'],
        greeks['gamma'] * spot,
        greeks['theta'] / spot * 100,
        greeks['vega'] / spot * 100,
        float(days),
        1.0 if option_type == 'CE' else 0.0,
        1.0 if iv is not None else 0.0,
        1.0 if oi is not None else 0.0,
        1.0 if volume is not None else 0.0,
        1.0 if has_spread else 0.0,
    ]
    if not all(math.isfinite(value) for value in vector):
        return None
    return {
        'features': vector,
        'premium': premium,
        'spot': spot,
        'strike': strike,
        'iv': iv,
        'oi': oi,
        'volume': volume,
        'option_type': option_type,
    }


def build_training_samples(snapshots, max_gap_minutes=MAX_LABEL_GAP_MINUTES):
    """Pair each real contract observation with its next retained premium observation."""
    grouped = defaultdict(list)
    snapshot_count = 0
    for snapshot in snapshots:
        snapshot_count += 1
        captured_at = snapshot.captured_at
        chain = snapshot.chain or []
        for row in chain:
            strike = _number(row.get('strike'))
            if strike is None:
                continue
            for option_type, side in (('CE', 'call'), ('PE', 'put')):
                leg = row.get(side) or {}
                instrument_key = leg.get('instrument_key')
                if not instrument_key:
                    continue
                observation = _features_for_contract(
                    captured_at,
                    snapshot.expiry,
                    snapshot.spot,
                    strike,
                    option_type,
                    leg,
                )
                if observation is None:
                    continue
                grouped[str(instrument_key)].append({
                    **observation,
                    'captured_at': captured_at,
                    'expiry': snapshot.expiry,
                    'instrument_key': str(instrument_key),
                })

    samples = []
    for instrument_key, observations in grouped.items():
        observations.sort(key=lambda item: item['captured_at'])
        for current, following in zip(observations, observations[1:]):
            gap_minutes = (following['captured_at'] - current['captured_at']).total_seconds() / 60
            if gap_minutes <= 0 or gap_minutes > max_gap_minutes:
                continue
            if current['premium'] <= 0 or following['premium'] <= 0:
                continue
            target = following['premium'] / current['premium'] - 1.0
            if not math.isfinite(target):
                continue
            samples.append({
                'features': current['features'],
                'target': target,
                'captured_at': current['captured_at'],
                'label_at': following['captured_at'],
                'instrument_key': instrument_key,
                'option_type': current['option_type'],
            })

    samples.sort(key=lambda item: item['captured_at'])
    summary = {
        'snapshots_considered': snapshot_count,
        'sample_count': len(samples),
        'unique_contracts': len({item['instrument_key'] for item in samples}),
        'unique_timestamps': len({item['captured_at'] for item in samples}),
        'unique_dates': len({item['captured_at'].date() for item in samples}),
        'earliest_observation': samples[0]['captured_at'].isoformat() if samples else None,
        'latest_observation': samples[-1]['captured_at'].isoformat() if samples else None,
    }
    return samples, summary


def _partition_samples(samples):
    timestamps = sorted({item['captured_at'] for item in samples})
    if len(timestamps) < MIN_TIMESTAMPS:
        return None
    train_cut = timestamps[int(len(timestamps) * 0.70)]
    validation_cut = timestamps[int(len(timestamps) * 0.85)]
    train = [
        item for item in samples
        if item['captured_at'] < train_cut and item['label_at'] < train_cut
    ]
    validation = [
        item for item in samples
        if train_cut <= item['captured_at'] < validation_cut and item['label_at'] < validation_cut
    ]
    holdout = [item for item in samples if item['captured_at'] >= validation_cut]
    if len(train) < 200 or len(validation) < 50 or len(holdout) < 50:
        return None
    return train, validation, holdout, train_cut, validation_cut


def train_premium_forecaster(provider_name='upstox', expiry=None):
    """Train an XGBoost return regressor with time-ordered, purged partitions."""
    from .models import OptionChainSnapshot

    query = OptionChainSnapshot.objects.filter(provider=provider_name, underlying='NIFTY')
    if expiry:
        query = query.filter(expiry=expiry)
    snapshots = list(query.order_by('-captured_at')[:3000])
    snapshots.reverse()
    samples, summary = build_training_samples(snapshots)
    summary.update({
        'provider': provider_name,
        'expiry_filter': expiry,
        'minimums': {
            'samples': MIN_SAMPLES,
            'contracts': MIN_CONTRACTS,
            'timestamps': MIN_TIMESTAMPS,
            'dates': MIN_DATES,
        },
    })
    if provider_name != 'upstox':
        return {'status': 'UNSUPPORTED_PROVIDER', 'detail': 'Options-premium model training is supported only for the real Upstox option-chain archive.', 'data': summary}
    if (
        summary['sample_count'] < MIN_SAMPLES
        or summary['unique_contracts'] < MIN_CONTRACTS
        or summary['unique_timestamps'] < MIN_TIMESTAMPS
        or summary['unique_dates'] < MIN_DATES
    ):
        return {
            'status': 'INSUFFICIENT_HISTORY',
            'detail': 'Continue collecting real Upstox option-chain snapshots at regular intervals. No model was trained.',
            'data': summary,
        }

    partitions = _partition_samples(samples)
    if partitions is None:
        return {
            'status': 'INSUFFICIENT_HISTORY',
            'detail': 'The chronological train/validation/holdout partitions do not each contain enough real observations.',
            'data': summary,
        }

    try:
        import numpy as np
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
        from xgboost import XGBRegressor
    except ImportError as exc:
        raise RuntimeError('Install optional ML packages from backend/requirements-ml.txt.') from exc

    train, validation, holdout, train_cut, validation_cut = partitions
    x_train = np.asarray([item['features'] for item in train], dtype=float)
    y_train = np.asarray([item['target'] for item in train], dtype=float)
    x_validation = np.asarray([item['features'] for item in validation], dtype=float)
    y_validation = np.asarray([item['target'] for item in validation], dtype=float)
    x_holdout = np.asarray([item['features'] for item in holdout], dtype=float)
    y_holdout = np.asarray([item['target'] for item in holdout], dtype=float)

    candidate = XGBRegressor(
        n_estimators=500,
        max_depth=3,
        learning_rate=0.03,
        subsample=0.85,
        colsample_bytree=0.85,
        reg_lambda=3,
        objective='reg:squarederror',
        eval_metric='mae',
        random_state=42,
        n_jobs=2,
        early_stopping_rounds=30,
    )
    candidate.fit(
        x_train,
        y_train,
        eval_set=[(x_validation, y_validation)],
        verbose=False,
    )
    predictions = candidate.predict(x_holdout)
    baseline = np.full_like(y_holdout, float(np.mean(y_train)))
    mae = float(mean_absolute_error(y_holdout, predictions))
    rmse = float(mean_squared_error(y_holdout, predictions) ** 0.5)
    directional_accuracy = float(np.mean(np.sign(predictions) == np.sign(y_holdout)) * 100)
    metrics = {
        'mae_return': mae,
        'rmse_return': rmse,
        'directional_accuracy_percent': directional_accuracy,
        'baseline_mean_return_mae': float(mean_absolute_error(y_holdout, baseline)),
        'r2': float(r2_score(y_holdout, predictions)) if len(y_holdout) > 1 else None,
        'train_rows': len(train),
        'validation_rows': len(validation),
        'untouched_holdout_rows': len(holdout),
        'partition': 'chronological 70/15/15 by observation timestamp; labels crossing partition boundaries purged',
        'label': 'next retained broker snapshot premium return for the same instrument key',
        'max_label_gap_minutes': MAX_LABEL_GAP_MINUTES,
    }

    final = XGBRegressor(
        n_estimators=max(30, int(candidate.best_iteration or 100) + 1),
        max_depth=3,
        learning_rate=0.03,
        subsample=0.85,
        colsample_bytree=0.85,
        reg_lambda=3,
        objective='reg:squarederror',
        random_state=42,
        n_jobs=2,
    )
    pre_holdout = [item for item in samples if item['captured_at'] < validation_cut and item['label_at'] < validation_cut]
    final.fit(
        np.asarray([item['features'] for item in pre_holdout], dtype=float),
        np.asarray([item['target'] for item in pre_holdout], dtype=float),
        verbose=False,
    )
    version = new_model_version()
    version_dir = MODEL_DIR / 'nifty_option_premium'
    version_dir.mkdir(parents=True, exist_ok=True)
    version_path = version_dir / f'{version}.json'
    final.save_model(str(version_path))
    trained_at = datetime.now(timezone.utc).isoformat()
    metadata = {
        'model_type': 'nifty_option_premium',
        'version': version,
        'model': 'XGBoostRegressor',
        'features': FEATURES,
        'provider': provider_name,
        'expiry_filter': expiry,
        'trained_at': trained_at,
        'training_data_start': snapshots[0].captured_at.isoformat() if snapshots else None,
        'training_data_end': snapshots[-1].captured_at.isoformat() if snapshots else None,
        'data': summary,
        'metrics': metrics,
        'train_cut': train_cut.isoformat(),
        'validation_cut': validation_cut.isoformat(),
        'target': 'next retained snapshot premium return for the same contract',
        'probabilities_calibrated': False,
        'forecast_is_not_a_trade_signal': True,
    }
    (version_dir / f'{version}.meta.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    registry_entry = register_model(
        'nifty_option_premium', version, provider_name, version_path, metadata,
    )
    return {
        'status': 'TRAINED',
        'data': summary,
        'metrics': metrics,
        'model': metadata['model'],
        'model_version': version,
        'registry_status': registry_entry['status'],
        'activated': registry_entry['status'] == 'ACTIVE',
    }


def format_premium_shap_values(raw_values, expected_value):
    """Normalize a single-row SHAP regression vector into ranked local attributions."""
    import numpy as np

    values = np.asarray(raw_values, dtype=float)
    if values.ndim == 3:
        values = values[0, :, 0]
    elif values.ndim == 2:
        values = values[0]
    else:
        values = values.reshape(-1)
    if len(values) != len(FEATURES) or not np.all(np.isfinite(values)):
        raise ValueError('SHAP returned an unexpected feature-attribution shape.')
    try:
        base_value = float(np.asarray(expected_value).reshape(-1)[0])
        if not math.isfinite(base_value):
            base_value = None
    except (TypeError, ValueError, IndexError):
        base_value = None
    attributions = [
        {'feature': name, 'contribution': float(value)}
        for name, value in zip(FEATURES, values)
    ]
    attributions.sort(key=lambda item: abs(item['contribution']), reverse=True)
    return {
        'available': True,
        'method': 'SHAP_TREE_EXPLAINER',
        'base_value': base_value,
        'feature_attributions': attributions[:6],
        'interpretation': 'Local additive contributions to this model output in percentage-return target units; associations are not causal effects.',
    }


def explain_premium_features(model, feature_vector):
    """Return optional local SHAP attributions for one regression estimate."""
    try:
        import numpy as np
        import shap
        matrix = np.asarray([feature_vector], dtype=float)
        explainer = shap.TreeExplainer(model)
        raw_values = explainer.shap_values(matrix)
        return format_premium_shap_values(
            raw_values,
            getattr(explainer, 'expected_value', None),
        )
    except Exception as exc:
        return {
            'available': False,
            'method': 'SHAP_UNAVAILABLE',
            'reason': f'Premium-model SHAP explanation unavailable: {type(exc).__name__}: {exc}',
        }


def forecast_chain_premiums(chain, provider_name='upstox'):
    if provider_name != 'upstox':
        return {'status': 'UNSUPPORTED_PROVIDER', 'detail': 'Yahoo Finance does not provide the supported NIFTY option-chain history.'}
    try:
        active = get_active_model('nifty_option_premium', provider_name)
        if active:
            model_path = active['artifact_path']
            metadata = active['metadata']
            model_version = active['version']
        elif MODEL_PATH.exists() and META_PATH.exists():
            model_path = str(MODEL_PATH)
            metadata = json.loads(META_PATH.read_text(encoding='utf-8'))
            model_version = 'legacy'
        else:
            return {'status': 'MODEL_UNAVAILABLE', 'detail': 'No active options-premium model is registered. Train from a sufficiently large real Upstox history and activate a version.'}
        import numpy as np
        from xgboost import XGBRegressor
        if metadata.get('provider') != provider_name:
            return {'status': 'MODEL_PROVIDER_MISMATCH', 'detail': 'Train or activate a model for the currently selected provider.'}
        model = XGBRegressor()
        model.load_model(str(model_path))
        now = datetime.now().astimezone()
        forecasts = []
        for row in chain.get('chain', []):
            for option_type, side in (('CE', 'call'), ('PE', 'put')):
                leg = row.get(side) or {}
                contract = _features_for_contract(
                    now,
                    chain.get('expiry'),
                    chain.get('spot'),
                    row.get('strike'),
                    option_type,
                    leg,
                )
                if contract is None or not leg.get('instrument_key'):
                    continue
                predicted_return = float(model.predict(np.asarray([contract['features']], dtype=float))[0])
                if not math.isfinite(predicted_return):
                    continue
                forecasts.append({
                    'instrument_key': leg['instrument_key'],
                    'strike': row['strike'],
                    'option_type': option_type,
                    'current_premium': contract['premium'],
                    'predicted_next_observation_return_percent': round(predicted_return * 100, 3),
                    'predicted_next_observation_premium': round(max(0.0, contract['premium'] * (1 + predicted_return)), 2),
                    'horizon': f'next retained broker snapshot (maximum {MAX_LABEL_GAP_MINUTES} minute label gap)',
                    '_feature_vector': contract['features'],
                })
        forecasts.sort(key=lambda item: abs(item['predicted_next_observation_return_percent']), reverse=True)
        for index, item in enumerate(forecasts):
            feature_vector = item.pop('_feature_vector')
            if index < 10:
                item['explainability'] = explain_premium_features(model, feature_vector)
            else:
                item['explainability'] = {
                    'available': False,
                    'method': 'NOT_COMPUTED',
                    'reason': 'SHAP was limited to the top ten ranked forecasts to bound response latency.',
                }
        return {
            'status': 'FORECAST_ONLY',
            'provider': provider_name,
            'model': metadata.get('model'),
            'model_version': model_version,
            'trained_at': metadata.get('trained_at'),
            'holdout_metrics': metadata.get('metrics'),
            'data_coverage': metadata.get('data'),
            'forecasts': forecasts[:30],
            'disclaimer': 'Experimental regression forecasts based on observed next-snapshot returns. Not calibrated probabilities, not guaranteed predictions, not a standalone CE/PE recommendation and not an order instruction.',
        }
    except Exception as exc:
        return {'status': 'MODEL_UNAVAILABLE', 'detail': f'Options-premium inference unavailable: {exc}'}


def _parse_training_timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def monitor_premium_drift(provider_name='upstox', minimum_samples=50):
    """Evaluate the active premium model on retained snapshots captured after training."""
    if provider_name != 'upstox':
        return {'status': 'UNSUPPORTED_PROVIDER', 'model_type': 'nifty_option_premium', 'provider': provider_name}
    from .models import OptionChainSnapshot

    active = get_active_model('nifty_option_premium', provider_name)
    if not active:
        return {'status': 'NO_ACTIVE_MODEL', 'model_type': 'nifty_option_premium', 'provider': provider_name}
    metadata = active['metadata']
    training_end = _parse_training_timestamp(metadata.get('training_data_end'))
    if training_end is None:
        return {'status': 'BASELINE_UNAVAILABLE', 'model_version': active['version'], 'reason': 'Training snapshot end timestamp is missing.'}
    query = OptionChainSnapshot.objects.filter(provider=provider_name, underlying='NIFTY')
    if metadata.get('expiry_filter'):
        query = query.filter(expiry=metadata['expiry_filter'])
    snapshots = list(query.order_by('-captured_at')[:3000])
    snapshots.reverse()
    samples, _ = build_training_samples(snapshots)
    new_samples = [
        item for item in samples
        if item['captured_at'].astimezone(timezone.utc) > training_end
        and item['label_at'].astimezone(timezone.utc) > training_end
    ]
    if len(new_samples) < minimum_samples:
        return {
            'status': 'INSUFFICIENT_NEW_DATA',
            'model_type': 'nifty_option_premium',
            'model_version': active['version'],
            'provider': provider_name,
            'new_labeled_samples': len(new_samples),
            'minimum_samples': minimum_samples,
            'training_data_end': metadata.get('training_data_end'),
        }
    try:
        import numpy as np
        from sklearn.metrics import mean_absolute_error, mean_squared_error
        from xgboost import XGBRegressor
        model = XGBRegressor()
        model.load_model(active['artifact_path'])
        matrix = np.asarray([item['features'] for item in new_samples], dtype=float)
        actual = np.asarray([item['target'] for item in new_samples], dtype=float)
        predictions = model.predict(matrix)
        mae = float(mean_absolute_error(actual, predictions))
        rmse = float(mean_squared_error(actual, predictions) ** 0.5)
        directional_accuracy = float(np.mean(np.sign(predictions) == np.sign(actual)) * 100)
        baseline_mae = (metadata.get('metrics') or {}).get('baseline_mean_return_mae')
        training_mae = (metadata.get('metrics') or {}).get('mae_return')
        threshold = 1.5
        drift_detected = bool(
            baseline_mae is not None and mae > float(baseline_mae)
        ) or bool(training_mae is not None and float(training_mae) > 0 and mae > float(training_mae) * threshold)
        return {
            'status': 'DRIFT_DETECTED' if drift_detected else 'STABLE',
            'model_type': 'nifty_option_premium',
            'model_version': active['version'],
            'provider': provider_name,
            'sample_count': len(new_samples),
            'observed_from': new_samples[0]['captured_at'].isoformat(),
            'observed_to': new_samples[-1]['label_at'].isoformat(),
            'metrics': {'mae_return': mae, 'rmse_return': rmse, 'directional_accuracy_percent': directional_accuracy},
            'baseline_metrics': {'holdout_mae_return': training_mae, 'mean_return_baseline_mae': baseline_mae},
            'thresholds': {'mae_above_mean_baseline': True, 'holdout_mae_multiplier': threshold},
            'action': 'REVIEW_MODEL; NO_AUTOMATIC_RETRAIN_OR_DEACTIVATION',
        }
    except Exception as exc:
        return {'status': 'MONITORING_UNAVAILABLE', 'model_version': active['version'], 'reason': f'{type(exc).__name__}: {exc}'}
