"""Optional XGBoost model. Training data must be real provider OHLCV candles."""
import json
from pathlib import Path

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
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    final.save_model(str(MODEL_PATH))
    META_PATH.write_text(json.dumps({'features': FEATURES, 'metrics': metrics, 'provider': provider_name, 'interval': interval}, indent=2))
    return metrics

def predict(candles, provider_name='upstox', interval='15min'):
    if not MODEL_PATH.exists() or not META_PATH.exists():
        return {'available': False, 'reason': 'NIFTY XGBoost model is not trained. Run the documented training command using real historical provider candles.'}
    try:
        import numpy as np
        from xgboost import XGBClassifier
        metadata = json.loads(META_PATH.read_text())
        if metadata.get('provider') != provider_name or metadata.get('interval') != interval:
            return {'available': False, 'reason': 'The saved model was trained with a different data provider or timeframe. Retrain using the currently selected source and interval.'}
        metadata = json.loads(META_PATH.read_text())
        if metadata.get('provider') != provider_name or metadata.get('interval') != interval:
            return {'available': False, 'reason': 'The saved model was trained with a different data provider or timeframe. Retrain using the currently selected source and interval.'}
        rows, _ = _features(candles + [candles[-1], candles[-1], candles[-1]])
        model = XGBClassifier()
        model.load_model(str(MODEL_PATH))
        scores = model.predict_proba(np.asarray(rows[-1:]))[0]
        return {'available': True, 'bearish_score': float(scores[0]), 'neutral_score': float(scores[1]), 'bullish_score': float(scores[2]), 'model': 'XGBoost', 'metrics': json.loads(META_PATH.read_text()).get('metrics', {}), 'scores_are_calibrated_probabilities': False}
    except Exception as exc:
        return {'available': False, 'reason': f'Model inference unavailable: {exc}'}

def shap_explanation(candles):
    try:
        import numpy as np
        import shap
        from xgboost import XGBClassifier
        model = XGBClassifier()
        model.load_model(str(MODEL_PATH))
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
