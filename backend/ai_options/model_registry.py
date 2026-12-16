"""Local, versioned registry for TradeX ML artifacts and monitoring reports.

Artifacts and the registry live under the ignored private artifacts directory. The
registry never downloads models and only activates files that already exist locally.
"""
import hashlib
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ARTIFACT_DIR = Path(__file__).resolve().parent / 'artifacts'
REGISTRY_PATH = ARTIFACT_DIR / 'model_registry.json'
LOCK_PATH = ARTIFACT_DIR / '.model_registry.lock'
_VERSION_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')
_MODEL_TYPE_RE = re.compile(r'^[a-z][a-z0-9_]{1,63}$')
_LOCAL_LOCK = threading.RLock()

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def new_model_version():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + uuid4().hex[:8]


def _empty_registry():
    return {
        'schema_version': 1,
        'models': [],
        'active_versions': {},
        'activation_history': [],
        'drift_reports': [],
    }


@contextmanager
def _registry_lock():
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _LOCAL_LOCK:
        with LOCK_PATH.open('a+', encoding='utf-8') as lock_file:
            if fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _read_registry():
    if not REGISTRY_PATH.exists():
        return _empty_registry()
    try:
        payload = json.loads(REGISTRY_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise RuntimeError('TradeX model registry is unreadable; preserve the file and inspect it before retraining.') from exc
    if not isinstance(payload, dict) or payload.get('schema_version') != 1:
        raise RuntimeError('TradeX model registry schema is unsupported.')
    for key, default in _empty_registry().items():
        if key not in payload:
            payload[key] = default
    if not all(isinstance(payload[key], list) for key in ('models', 'activation_history', 'drift_reports')):
        raise RuntimeError('TradeX model registry contains invalid collection fields.')
    if not isinstance(payload['active_versions'], dict):
        raise RuntimeError('TradeX model registry active-version map is invalid.')
    return payload


def _write_registry(payload):
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary_path = tempfile.mkstemp(prefix='.model-registry-', suffix='.tmp', dir=ARTIFACT_DIR)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as temporary_file:
            json.dump(payload, temporary_file, indent=2, sort_keys=True)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, REGISTRY_PATH)
        os.chmod(REGISTRY_PATH, 0o600)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _active_key(model_type, provider, interval=None):
    return f'{model_type}:{provider}:{interval or "*"}'


def _validate_model_identity(model_type, version):
    if not isinstance(model_type, str) or not _MODEL_TYPE_RE.fullmatch(model_type):
        raise ValueError('model_type is invalid.')
    if not isinstance(version, str) or not _VERSION_RE.fullmatch(version):
        raise ValueError('model version is invalid.')


def _artifact_relative_path(artifact_path):
    path = Path(artifact_path).resolve()
    root = ARTIFACT_DIR.resolve()
    try:
        return path.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError('Model artifacts must be stored inside the private TradeX artifacts directory.') from exc


def _resolve_artifact(relative_path):
    path = (ARTIFACT_DIR / relative_path).resolve()
    root = ARTIFACT_DIR.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise RuntimeError('Registered model artifact path escapes the private artifacts directory.') from exc
    return path


def _artifact_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as artifact:
        for chunk in iter(lambda: artifact.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_artifact(entry, path):
    if not path.is_file():
        raise RuntimeError('Active model artifact is missing; no fallback model was substituted.')
    expected = entry.get('sha256')
    if expected and _artifact_sha256(path) != expected:
        raise RuntimeError('Active model artifact checksum mismatch; the model was not loaded.')


def register_model(model_type, version, provider, artifact_path, metadata, interval=None, activate_if_none=True):
    """Register a fully written artifact; the first version becomes active by default."""
    _validate_model_identity(model_type, version)
    if provider not in ('upstox', 'yahoo'):
        raise ValueError('Model provider must be upstox or yahoo.')
    if not isinstance(metadata, dict):
        raise ValueError('Model metadata must be an object.')
    relative_path = _artifact_relative_path(artifact_path)
    resolved_path = _resolve_artifact(relative_path)
    if not resolved_path.is_file():
        raise ValueError('Model artifact must exist before it can be registered.')

    key = _active_key(model_type, provider, interval)
    with _registry_lock():
        registry = _read_registry()
        if any(item.get('model_type') == model_type and item.get('version') == version for item in registry['models']):
            raise ValueError('This model version is already registered.')
        entry = {
            'model_type': model_type,
            'version': version,
            'provider': provider,
            'interval': interval,
            'artifact_path': relative_path,
            'sha256': _artifact_sha256(resolved_path),
            'trained_at': metadata.get('trained_at') or _utc_now(),
            'metrics': metadata.get('metrics') or {},
            'data_coverage': metadata.get('data') or metadata.get('training_data') or {},
            'metadata': metadata,
            'status': 'CANDIDATE',
            'registered_at': _utc_now(),
            'latest_drift': None,
        }
        active_version = registry['active_versions'].get(key)
        if activate_if_none and not active_version:
            entry['status'] = 'ACTIVE'
            registry['active_versions'][key] = version
            registry['activation_history'].append({
                'model_type': model_type,
                'provider': provider,
                'interval': interval,
                'version': version,
                'activated_at': _utc_now(),
                'reason': 'FIRST_REGISTERED_VERSION',
            })
        registry['models'].append(entry)
        _write_registry(registry)
        return dict(entry)


def get_active_model(model_type, provider, interval=None):
    _validate_model_identity(model_type, 'active_lookup')
    if provider not in ('upstox', 'yahoo'):
        return None
    key = _active_key(model_type, provider, interval)
    with _registry_lock():
        registry = _read_registry()
        version = registry['active_versions'].get(key)
        if not version:
            return None
        entry = next((
            item for item in registry['models']
            if item.get('model_type') == model_type
            and item.get('provider') == provider
            and item.get('interval') == interval
            and item.get('version') == version
        ), None)
        if not entry:
            raise RuntimeError('Active model registry entry is missing; no model was loaded.')
        artifact_path = _resolve_artifact(entry.get('artifact_path', ''))
        _verify_artifact(entry, artifact_path)
        return {**entry, 'artifact_path': str(artifact_path)}


def activate_model(model_type, version):
    _validate_model_identity(model_type, version)
    with _registry_lock():
        registry = _read_registry()
        entry = next((
            item for item in registry['models']
            if item.get('model_type') == model_type and item.get('version') == version
        ), None)
        if not entry:
            raise ValueError('Model version was not found in the local registry.')
        artifact_path = _resolve_artifact(entry.get('artifact_path', ''))
        if not artifact_path.is_file():
            raise ValueError('Model artifact is missing; activation was not changed.')
        if entry.get('sha256') and _artifact_sha256(artifact_path) != entry['sha256']:
            raise ValueError('Model artifact checksum mismatch; activation was not changed.')
        key = _active_key(model_type, entry.get('provider'), entry.get('interval'))
        previous_version = registry['active_versions'].get(key)
        if previous_version == version:
            return dict(entry)
        for item in registry['models']:
            if item.get('model_type') == model_type and item.get('provider') == entry.get('provider') and item.get('interval') == entry.get('interval'):
                item['status'] = 'SUPERSEDED' if item.get('version') == previous_version else item.get('status', 'CANDIDATE')
        entry['status'] = 'ACTIVE'
        registry['active_versions'][key] = version
        registry['activation_history'].append({
            'model_type': model_type,
            'provider': entry.get('provider'),
            'interval': entry.get('interval'),
            'version': version,
            'previous_version': previous_version,
            'activated_at': _utc_now(),
            'reason': 'USER_ACTIVATED',
        })
        _write_registry(registry)
        return dict(entry)


def list_models():
    with _registry_lock():
        registry = _read_registry()
        return {
            'schema_version': registry['schema_version'],
            'models': sorted(registry['models'], key=lambda item: item.get('registered_at', ''), reverse=True),
            'active_versions': dict(registry['active_versions']),
            'activation_history': list(reversed(registry['activation_history'][-100:])),
            'latest_drift_reports': list(reversed(registry['drift_reports'][-50:])),
        }


def active_models():
    with _registry_lock():
        registry = _read_registry()
        active = []
        for key, version in registry['active_versions'].items():
            entry = next((item for item in registry['models'] if item.get('version') == version), None)
            if entry:
                artifact_path = _resolve_artifact(entry.get('artifact_path', ''))
                active.append({**entry, 'artifact_path': str(artifact_path), 'registry_key': key})
        return active


def record_drift_report(model_type, version, report):
    _validate_model_identity(model_type, version)
    if not isinstance(report, dict):
        raise ValueError('Drift report must be an object.')
    with _registry_lock():
        registry = _read_registry()
        entry = next((
            item for item in registry['models']
            if item.get('model_type') == model_type and item.get('version') == version
        ), None)
        if not entry:
            raise ValueError('Drift report model version was not found.')
        stored = {
            'model_type': model_type,
            'version': version,
            'provider': entry.get('provider'),
            'interval': entry.get('interval'),
            'checked_at': _utc_now(),
            **report,
        }
        entry['latest_drift'] = stored
        registry['drift_reports'].append(stored)
        registry['drift_reports'] = registry['drift_reports'][-100:]
        _write_registry(registry)
        return stored


def get_drift_reports(model_type=None, limit=50):
    limit = min(max(int(limit), 1), 100)
    with _registry_lock():
        reports = _read_registry()['drift_reports']
        if model_type:
            reports = [item for item in reports if item.get('model_type') == model_type]
        return list(reversed(reports[-limit:]))
