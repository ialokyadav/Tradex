"""Encrypted, integrity-checked local backups for private TradeX installations.

The backup contains a portable Django data fixture, user media and local ML
artifacts. It deliberately excludes environment files, broker credentials,
Django API tokens and sessions.
"""
import base64
import binascii
import hashlib
import io
import json
import os
import secrets
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.core.management import call_command
from django.db import transaction

FORMAT_VERSION = 1
MAGIC = b'TRDXBK01'
NONCE_BYTES = 12
TAG_BYTES = 16
CHUNK_SIZE = 1024 * 1024
EXCLUDED_FIXTURES = [
    'contenttypes',
    'auth.permission',
    'authtoken.token',
    'sessions.session',
]
EXCLUDED_NAMES = {
    '.env', '.env.local', '.env.development', '.env.production',
    'credentials.json', 'secrets.json', 'id_rsa', 'id_ed25519',
}
EXCLUDED_SUFFIXES = {'.pem', '.key', '.p12', '.pfx', '.keystore'}


def _backup_key():
    encoded = os.getenv('TRADEX_BACKUP_KEY', '').strip()
    if not encoded:
        raise RuntimeError(
            'TRADEX_BACKUP_KEY is required. Generate one with '
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\" "
            'and store it securely outside the repository.'
        )
    try:
        key = base64.urlsafe_b64decode(encoded.encode('ascii'))
    except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError('TRADEX_BACKUP_KEY must be URL-safe base64 and decode to exactly 32 bytes.') from exc
    if len(key) != 32:
        raise RuntimeError('TRADEX_BACKUP_KEY must decode to exactly 32 bytes.')
    return key


def _backup_directory():
    configured = os.getenv('TRADEX_BACKUP_DIR', '').strip()
    directory = Path(configured).expanduser() if configured else Path(settings.BASE_DIR) / 'backups'
    return directory.resolve()


def _artifact_directory():
    from ai_options.model_registry import ARTIFACT_DIR
    return Path(ARTIFACT_DIR).resolve()


def _is_sensitive_file(path):
    name = Path(path).name.lower()
    sensitive_markers = ('token', 'secret', 'credential', 'password')
    return (
        name.startswith('.env')
        or name in EXCLUDED_NAMES
        or any(marker in name for marker in sensitive_markers)
        or Path(name).suffix.lower() in EXCLUDED_SUFFIXES
    )


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(CHUNK_SIZE), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_tree(source_root, stage_root, archive_prefix):
    source_root = Path(source_root)
    if not source_root.exists():
        return 0
    copied = 0
    for current_root, directories, filenames in os.walk(source_root, followlinks=False):
        current = Path(current_root)
        directories[:] = [
            name for name in directories
            if not (current / name).is_symlink() and name not in {'.git', '__pycache__'}
        ]
        for filename in filenames:
            source = current / filename
            if source.is_symlink() or _is_sensitive_file(source):
                continue
            relative = source.relative_to(source_root)
            destination = Path(stage_root) / archive_prefix / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            copied += 1
    return copied


def _encrypt_file(source_path, destination_path, key):
    nonce = secrets.token_bytes(NONCE_BYTES)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(MAGIC)
    destination_path = Path(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with Path(source_path).open('rb') as source, destination_path.open('wb') as destination:
        destination.write(MAGIC + nonce)
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b''):
            destination.write(encryptor.update(chunk))
        destination.write(encryptor.finalize())
        destination.write(encryptor.tag)
        destination.flush()
        os.fsync(destination.fileno())
    os.chmod(destination_path, 0o600)


def _decrypt_file(source_path, destination_path, key):
    source_path = Path(source_path)
    destination_path = Path(destination_path)
    size = source_path.stat().st_size
    header_size = len(MAGIC) + NONCE_BYTES
    if size < header_size + TAG_BYTES:
        raise ValueError('Backup file is truncated or has an unsupported format.')
    with source_path.open('rb') as source:
        header = source.read(header_size)
        if header[:len(MAGIC)] != MAGIC:
            raise ValueError('Backup file format marker is invalid.')
        nonce = header[len(MAGIC):]
        source.seek(-TAG_BYTES, os.SEEK_END)
        tag = source.read(TAG_BYTES)
        ciphertext_size = size - header_size - TAG_BYTES
        source.seek(header_size)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        decryptor.authenticate_additional_data(MAGIC)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with destination_path.open('wb') as destination:
                remaining = ciphertext_size
                while remaining:
                    chunk = source.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise ValueError('Backup ciphertext ended unexpectedly.')
                    remaining -= len(chunk)
                    destination.write(decryptor.update(chunk))
                destination.write(decryptor.finalize())
                destination.flush()
                os.fsync(destination.fileno())
        except (InvalidTag, ValueError):
            destination_path.unlink(missing_ok=True)
            raise
    return destination_path


def _manifest_for(stage_root, media_count, artifact_count):
    files = {}
    for path in sorted(Path(stage_root).rglob('*')):
        if path.is_file() and path.name != 'manifest.json':
            relative = path.relative_to(stage_root).as_posix()
            files[relative] = {'sha256': _sha256(path), 'size_bytes': path.stat().st_size}
    return {
        'format_version': FORMAT_VERSION,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'database_engine': settings.DATABASES['default'].get('ENGINE', 'unknown'),
        'media_file_count': media_count,
        'model_artifact_file_count': artifact_count,
        'files': files,
        'excluded': ['.env files', 'private keys', 'Django API tokens', 'sessions', 'broker credentials'],
    }


def create_backup(destination=None):
    key = _backup_key()
    backup_dir = _backup_directory()
    media_root = Path(settings.MEDIA_ROOT).resolve()
    artifact_root = _artifact_directory()
    if backup_dir == media_root or media_root in backup_dir.parents:
        raise RuntimeError('TRADEX_BACKUP_DIR must not be inside MEDIA_ROOT.')
    if backup_dir == artifact_root or artifact_root in backup_dir.parents:
        raise RuntimeError('TRADEX_BACKUP_DIR must not be inside the ML artifact directory.')

    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    with tempfile.TemporaryDirectory(prefix='tradex-backup-stage-') as temporary:
        stage = Path(temporary)
        database_path = stage / 'database.json'
        with database_path.open('w', encoding='utf-8') as output:
            call_command(
                'dumpdata',
                format='json',
                indent=2,
                natural_foreign=True,
                natural_primary=True,
                exclude=EXCLUDED_FIXTURES,
                stdout=output,
            )
        media_count = _copy_tree(media_root, stage, 'media')
        artifact_count = _copy_tree(artifact_root, stage, 'model_artifacts')
        manifest = _manifest_for(stage, media_count, artifact_count)
        (stage / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding='utf-8')

        archive_path = stage / 'backup.tar.gz'
        with tarfile.open(archive_path, mode='w:gz') as archive:
            archive.add(stage / 'manifest.json', arcname='manifest.json', recursive=False)
            for relative in sorted(manifest['files']):
                archive.add(stage / relative, arcname=relative, recursive=False)

        if destination:
            output_path = Path(destination).expanduser().resolve()
        else:
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            output_path = backup_dir / f'tradex-backup-{stamp}-{uuid4().hex[:8]}.trdx'
        if output_path.suffix.lower() != '.trdx':
            raise ValueError('Encrypted TradeX backup files must use the .trdx extension.')
        if output_path == media_root or media_root in output_path.parents:
            raise ValueError('Backup output must not be written inside MEDIA_ROOT.')
        if output_path == artifact_root or artifact_root in output_path.parents:
            raise ValueError('Backup output must not be written inside the ML artifact directory.')
        if output_path.exists() or output_path.is_symlink():
            raise FileExistsError('Backup destination already exists; choose a new .trdx filename.')
        _encrypt_file(archive_path, output_path, key)
        return {
            'path': str(output_path),
            'size_bytes': output_path.stat().st_size,
            'sha256': _sha256(output_path),
            'created_at': manifest['created_at'],
            'media_file_count': media_count,
            'model_artifact_file_count': artifact_count,
            'database_engine': manifest['database_engine'],
        }


def _safe_member_path(name, root):
    if not isinstance(name, str) or '\\' in name:
        raise ValueError('Backup archive contains an invalid path.')
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or any(part in ('', '.', '..') for part in relative.parts):
        raise ValueError('Backup archive contains a path traversal entry.')
    if relative.parts[0] not in {'manifest.json', 'database.json', 'media', 'model_artifacts'}:
        raise ValueError('Backup archive contains an unsupported file category.')
    if relative.parts[0] in {'manifest.json', 'database.json'} and len(relative.parts) != 1:
        raise ValueError('Backup archive contains an invalid root-level file path.')
    if relative.parts[0] in {'media', 'model_artifacts'} and len(relative.parts) < 2:
        raise ValueError('Backup archive contains an invalid data path.')
    destination = (Path(root) / Path(*relative.parts)).resolve()
    try:
        destination.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise ValueError('Backup archive path escapes the restore staging directory.') from exc
    return destination


def _extract_and_verify(archive_path, stage_root):
    stage_root = Path(stage_root)
    names = set()
    with tarfile.open(archive_path, mode='r:gz') as archive:
        for member in archive.getmembers():
            if not member.isfile() or member.issym() or member.islnk():
                raise ValueError('Backup archive contains a non-regular file.')
            destination = _safe_member_path(member.name, stage_root)
            relative = PurePosixPath(member.name).as_posix()
            if relative in names:
                raise ValueError('Backup archive contains duplicate file paths.')
            names.add(relative)
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise ValueError('Backup archive file could not be read.')
            with source, destination.open('wb') as output:
                shutil.copyfileobj(source, output, length=CHUNK_SIZE)
            if destination.stat().st_size != member.size:
                raise ValueError(f'Backup archive member size mismatch: {relative}')

    manifest_path = stage_root / 'manifest.json'
    if not manifest_path.is_file() or not (stage_root / 'database.json').is_file():
        raise ValueError('Backup archive is missing its manifest or database fixture.')
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError('Backup manifest is invalid.') from exc
    if not isinstance(manifest, dict) or manifest.get('format_version') != FORMAT_VERSION:
        raise ValueError('Backup format version is unsupported.')
    expected_files = manifest.get('files')
    if not isinstance(expected_files, dict) or set(expected_files) != names - {'manifest.json'}:
        raise ValueError('Backup manifest file list does not match the archive contents.')
    for relative, metadata in expected_files.items():
        path = _safe_member_path(relative, stage_root)
        if not isinstance(metadata, dict) or not path.is_file():
            raise ValueError(f'Backup file is missing or has invalid metadata: {relative}')
        if path.stat().st_size != int(metadata.get('size_bytes', -1)):
            raise ValueError(f'Backup file size mismatch: {relative}')
        if _sha256(path) != metadata.get('sha256'):
            raise ValueError(f'Backup file checksum mismatch: {relative}')
    return manifest


def verify_backup_file(backup_path):
    key = _backup_key()
    backup_path = Path(backup_path).expanduser().resolve()
    if not backup_path.is_file() or backup_path.suffix.lower() != '.trdx':
        raise ValueError('Provide an existing encrypted .trdx backup file.')
    with tempfile.TemporaryDirectory(prefix='tradex-backup-verify-') as temporary:
        stage = Path(temporary)
        archive_path = stage / 'decrypted.tar.gz'
        _decrypt_file(backup_path, archive_path, key)
        extracted = stage / 'contents'
        extracted.mkdir()
        manifest = _extract_and_verify(archive_path, extracted)
        return {
            'status': 'VERIFIED',
            'path': str(backup_path),
            'created_at': manifest.get('created_at'),
            'file_count': len(manifest.get('files', {})),
            'media_file_count': manifest.get('media_file_count', 0),
            'model_artifact_file_count': manifest.get('model_artifact_file_count', 0),
            'database_engine': manifest.get('database_engine'),
            'sha256': _sha256(backup_path),
        }


def restore_backup(backup_path):
    key = _backup_key()
    backup_path = Path(backup_path).expanduser().resolve()
    if not backup_path.is_file() or backup_path.suffix.lower() != '.trdx':
        raise ValueError('Provide an existing encrypted .trdx backup file.')

    with tempfile.TemporaryDirectory(prefix='tradex-restore-stage-') as temporary:
        stage = Path(temporary)
        archive_path = stage / 'decrypted.tar.gz'
        _decrypt_file(backup_path, archive_path, key)
        extracted = stage / 'contents'
        extracted.mkdir()
        manifest = _extract_and_verify(archive_path, extracted)

        # A fresh encrypted safety copy is mandatory before any destructive DB restore.
        safety_backup = create_backup()
        try:
            with transaction.atomic(using='default'):
                call_command('flush', database='default', interactive=False, verbosity=0)
                call_command('loaddata', str(extracted / 'database.json'), database='default', verbosity=0)

            media_root = Path(settings.MEDIA_ROOT).resolve()
            artifact_root = _artifact_directory()
            for archive_prefix, destination_root in (('media', media_root), ('model_artifacts', artifact_root)):
                source_root = extracted / archive_prefix
                if not source_root.exists():
                    continue
                destination_root.mkdir(parents=True, exist_ok=True)
                for source in source_root.rglob('*'):
                    if not source.is_file():
                        continue
                    relative = source.relative_to(source_root)
                    destination = (destination_root / relative).resolve()
                    try:
                        destination.relative_to(destination_root.resolve())
                    except ValueError as exc:
                        raise ValueError('Restored file path escapes its destination directory.') from exc
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
        except Exception as exc:
            raise RuntimeError(
                f'Restore failed. The pre-restore safety backup was preserved at {safety_backup["path"]}. '
                f'Cause: {type(exc).__name__}: {exc}'
            ) from exc

        return {
            'status': 'RESTORED',
            'backup_path': str(backup_path),
            'backup_created_at': manifest.get('created_at'),
            'safety_backup_path': safety_backup['path'],
            'media_file_count': manifest.get('media_file_count', 0),
            'model_artifact_file_count': manifest.get('model_artifact_file_count', 0),
            'note': 'Database contents were replaced. Backed-up media and model artifacts were restored; files not present in the backup were left untouched.',
        }
