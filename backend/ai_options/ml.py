"""Optional XGBoost model. Training data must be real provider OHLCV candles."""
import json
from datetime import datetime, timezone
from pathlib import Path

from .model_registry import get_active_model, new_model_version, register_model

MODEL_DIR = Path(__file__).resolve().parent / 'artifacts'
MODEL_PATH = MODEL_DIR / 'nifty_direction.json'
META_PATH = MODEL_DIR / 'nifty_direction_meta.json'
FEATURES = ['return_1', 'return_3', 'return_5', 'range_pct', 'body_pct', 'volume_change', 'ema_gap', 'rsi_14', 'atr_pct']

def _features(candles):
    closes = [float(c['close']) for c in candles]
    highs = [float(c['high']) for c in candles]
    lows = [float(c['low']) for c in candles]
    opens = [float(c['open']) for c in candles]
    volumes = [float(c.get('volume') or 0) for c in candles]
    if len(closes) < 80 or any(v <= 0 for v in closes):
        raise ValueError('At least 80 valid OHLC candles are required.')
    rows, labels = [], []
    for i in range(30, len(closes)-2):
        close = closes[i]
        window = closes[max(0, i-19):i+1]
        ema = sum(window)/len(window)
        changes = [closes[j]-closes[j-1] for j in range(i-13, i+1)]
        gains = sum(max(v, 0) for v in changes)/len(changes)
        losses = sum(max(-v, 0) for v in changes)/len(changes)
        rsi = 100 if losses == 0 else 100-100/(1+gains/losses)
        tr = [max(highs[j]-lows[j], abs(highs[j]-closes[j-1]), abs(lows[j]-closes[j-1])) for j in range(i-13, i+1)]
        atr = sum(tr)/len(tr)
        avg_volume = sum(volumes[max(0, i-19):i+1])/len(volumes[max(0, i-19):i+1])
        rows.append([close/closes[i-1]-1, close/closes[i-3]-1, close/closes[i-5]-1, (highs[i]-lows[i])/close, (close-opens[i])/close, (volumes[i]/avg_volume-1) if avg_volume else 0, close/ema-1, rsi, atr/close])
        future_return = closes[i+2]/close-1
        labels.append(2 if future_return > 0.0015 else 0 if future_return < -0.0015 else 1)
    return rows, labels

def train(candles, provider_name='upstox', interval='15min'):
    try:
        import numpy as np
        from sklearn.metrics import accuracy_score, balanced_accuracy_score, log_loss
        from xgboost import XGBClassifier
    except ImportError as exc:
        raise RuntimeError('Install optional ML packages from backend/requirements-ml.txt.') from exc
    x, y = _features(candles)
    n = len(x)
    train_end = int(n*.70)-2
    valid_end = int(n*.80)-2
    valid_start = train_end+2
    holdout_start = valid_end+2
    if train_end < 60 or valid_end-valid_start < 15 or n-holdout_start < 20:
        raise ValueError('Not enough labeled candles for chronological train/validation/holdout partitions after purging the two-bar label horizon.')
    # Purge two samples at each boundary so a forward two-bar label cannot cross into the next partition.
    xa, ya = np.asarray(x[:train_end]), np.asarray(y[:train_end])
    xv, yv = np.asarray(x[valid_start:valid_end]), np.asarray(y[valid_start:valid_end])
    xt, yt = np.asarray(x[holdout_start:]), np.asarray(y[holdout_start:])
    model = XGBClassifier(n_estimators=300, max_depth=3, learning_rate=.03, subsample=.85, colsample_bytree=.85, reg_lambda=2, objective='multi:softprob', num_class=3, eval_metric='mlogloss', random_state=42, n_jobs=2, early_stopping_rounds=25)
    model.fit(xa, ya, eval_set=[(xv, yv)], verbose=False)
    probabilities = model.predict_proba(xt)
    predictions = probabilities.argmax(axis=1)
    metrics = {'accuracy': float(accuracy_score(yt, predictions)), 'balanced_accuracy': float(balanced_accuracy_score(yt, predictions)), 'log_loss': float(log_loss(yt, probabilities, labels=[0,1,2])), 'train_rows': len(ya), 'validation_rows': len(yv), 'untouched_holdout_rows': len(yt), 'partition': 'chronological 70/10/20; no shuffle; two-sample purge between partitions', 'label_horizon_bars': 2, 'label_threshold': .0015, 'classes': {'0':'bearish','1':'neutral','2':'bullish'}, 'probabilities_calibrated': False}
    # Refit after evaluation using train + validation; holdout remains untouched.
    final = XGBClassifier(n_estimators=max(30, int(model.best_iteration or 100)+1), max_depth=3, learning_rate=.03, subsample=.85, colsample_bytree=.85, reg_lambda=2, objective='multi:softprob', num_class=3, eval_metric='mlogloss', random_state=42, n_jobs=2)
    final.fit(np.asarray(x[:valid_end]), np.asarray(y[:valid_end]), verbose=False)
    version = new_model_version()
    version_dir = MODEL_DIR / 'nifty_direction'
    version_dir.mkdir(parents=True, exist_ok=True)
    version_path = version_dir / f'{version}.json'
    final.save_model(str(version_path))
    metadata = {
        'model_type': 'nifty_direction',
        'version': version,
        'model': 'XGBoostClassifier',
        'features': FEATURES,
        'metrics': metrics,
        'provider': provider_name,
        'interval': interval,
        'trained_at': datetime.now(timezone.utc).isoformat(),
        'training_data_start': candles[0].get('time') if candles else None,
        'training_data_end': candles[-1].get('time') if candles else None,
        'training_rows': len(candles),
        'label_horizon_bars': 2,
        'scores_are_calibrated_probabilities': False,
    }
    (version_dir / f'{version}.meta.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    registry_entry = register_model(
        'nifty_direction', version, provider_name, version_path, metadata, interval=interval,
    )
    return {
        **metrics,
        'model_version': version,
        'registry_status': registry_entry['status'],
        'activated': registry_entry['status'] == 'ACTIVE',
    }

def _model_reference(provider_name, interval):
    active = get_active_model('nifty_direction', provider_name, interval)
    if active:
        return Path(active['artifact_path']), active['metadata'], active['version']
    if MODEL_PATH.exists() and META_PATH.exists():
        return MODEL_PATH, json.loads(META_PATH.read_text(encoding='utf-8')), 'legacy'
    return None


def predict(candles, provider_name='upstox', interval='15min'):
    try:
        reference = _model_reference(provider_name, interval)
        if reference is None:
            return {'available': False, 'reason': 'No active NIFTY direction model is registered. Train a model from real provider candles, then activate its version in the model registry.'}
        model_path, metadata, version = reference
        if metadata.get('provider') != provider_name or metadata.get('interval') != interval:
            return {'available': False, 'reason': 'The active model was trained with a different provider or timeframe. Select its matching source or activate a compatible model version.'}
        import numpy as np
        from xgboost import XGBClassifier
        rows, _ = _features(candles + [candles[-1], candles[-1], candles[-1]])
        model = XGBClassifier()
        model.load_model(str(model_path))
        scores = model.predict_proba(np.asarray(rows[-1:]))[0]
        return {
            'available': True,
            'bearish_score': float(scores[0]),
            'neutral_score': float(scores[1]),
            'bullish_score': float(scores[2]),
            'model': metadata.get('model', 'XGBoostClassifier'),
            'model_version': version,
            'metrics': metadata.get('metrics', {}),
            'scores_are_calibrated_probabilities': False,
        }
    except Exception as exc:
        return {'available': False, 'reason': f'Model inference unavailable: {exc}'}

def shap_explanation(candles, provider_name='upstox', interval='15min'):
    try:
        reference = _model_reference(provider_name, interval)
        if reference is None:
            return {'available': False, 'reason': 'No active model is registered for this provider and timeframe.'}
        model_path, _, _ = reference
        import numpy as np
        import shap
        from xgboost import XGBClassifier
        model = XGBClassifier()
        model.load_model(str(model_path))
        rows, _ = _features(candles + [candles[-1], candles[-1], candles[-1]])
        matrix = np.asarray(rows[-1:])
        values = shap.TreeExplainer(model).shap_values(matrix)
        target_class = int(model.predict_proba(matrix)[0].argmax())
        if isinstance(values, list):
            contributions = values[target_class][0]
        elif getattr(values, 'ndim', 0) == 3:
            contributions = values[0, :, target_class]
        else:
            contributions = values[0]
        return [{'feature': name, 'contribution': float(value)} for name, value in sorted(zip(FEATURES, contributions), key=lambda item: abs(item[1]), reverse=True)[:6]]
    except Exception as exc:
        return {'available': False, 'reason': f'SHAP explanation unavailable: {exc}'}


def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def monitor_drift(candles, provider_name='upstox', interval='15min', minimum_samples=30):
    """Evaluate post-training direction labels; never retrains or auto-deactivates a model."""
    active = get_active_model('nifty_direction', provider_name, interval)
    if not active:
        return {'status': 'NO_ACTIVE_MODEL', 'model_type': 'nifty_direction', 'provider': provider_name, 'interval': interval}
    metadata = active['metadata']
    training_end = _parse_time(metadata.get('training_data_end'))
    if training_end is None:
        return {'status': 'BASELINE_UNAVAILABLE', 'model_version': active['version'], 'reason': 'Training data end timestamp is missing.'}
    try:
        rows, labels = _features(candles)
    except ValueError as exc:
        return {'status': 'INSUFFICIENT_DATA', 'model_version': active['version'], 'reason': str(exc)}
    sample_times = [candles[index].get('time') for index in range(30, len(candles) - 2)]
    selected = [index for index, value in enumerate(sample_times) if _parse_time(value) and _parse_time(value) > training_end]
    if len(selected) < minimum_samples:
        return {
            'status': 'INSUFFICIENT_NEW_DATA',
            'model_type': 'nifty_direction',
            'model_version': active['version'],
            'provider': provider_name,
            'interval': interval,
            'new_labeled_samples': len(selected),
            'minimum_samples': minimum_samples,
            'training_data_end': metadata.get('training_data_end'),
        }
    try:
        import numpy as np
        from sklearn.metrics import balanced_accuracy_score, log_loss
        from xgboost import XGBClassifier
        model = XGBClassifier()
        model.load_model(active['artifact_path'])
        matrix = np.asarray([rows[index] for index in selected], dtype=float)
        actual = np.asarray([labels[index] for index in selected], dtype=int)
        probabilities = model.predict_proba(matrix)
        predictions = probabilities.argmax(axis=1)
        current_balanced_accuracy = float(balanced_accuracy_score(actual, predictions))
        current_log_loss = float(log_loss(actual, probabilities, labels=[0, 1, 2]))
        baseline = metadata.get('metrics') or {}
        baseline_balanced_accuracy = baseline.get('balanced_accuracy')
        baseline_log_loss = baseline.get('log_loss')
        thresholds = {'balanced_accuracy_drop': 0.10, 'log_loss_multiplier': 1.5}
        reasons = []
        if baseline_balanced_accuracy is not None and current_balanced_accuracy < float(baseline_balanced_accuracy) - thresholds['balanced_accuracy_drop']:
            reasons.append('BALANCED_ACCURACY_DETERIORATION')
        if baseline_log_loss is not None and float(baseline_log_loss) > 0 and current_log_loss > float(baseline_log_loss) * thresholds['log_loss_multiplier']:
            reasons.append('LOG_LOSS_DETERIORATION')
        return {
            'status': 'DRIFT_DETECTED' if reasons else 'STABLE',
            'model_type': 'nifty_direction',
            'model_version': active['version'],
            'provider': provider_name,
            'interval': interval,
            'sample_count': len(selected),
            'observed_from': sample_times[selected[0]],
            'observed_to': sample_times[selected[-1]],
            'metrics': {'balanced_accuracy': current_balanced_accuracy, 'log_loss': current_log_loss},
            'baseline_metrics': {'balanced_accuracy': baseline_balanced_accuracy, 'log_loss': baseline_log_loss},
            'thresholds': thresholds,
            'reasons': reasons,
            'action': 'REVIEW_MODEL; NO_AUTOMATIC_RETRAIN_OR_DEACTIVATION',
        }
    except Exception as exc:
        return {'status': 'MONITORING_UNAVAILABLE', 'model_version': active['version'], 'reason': f'{type(exc).__name__}: {exc}'}
