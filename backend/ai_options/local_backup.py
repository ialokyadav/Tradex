"""Safe, local-only backup and restore for a single-owner TradeX install."""
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from django.conf import settings


BACKUP_FORMAT_VERSION = 1


def _sqlite_database_path():
    config = settings.DATABASES.get('default') or {}
    if not str(config.get('ENGINE', '')).endswith('sqlite3'):
        raise ValueError('Local backup currently supports the configured SQLite database only.')
    name = config.get('NAME')
    if not name or str(name) == ':memory:':
        raise ValueError('A file-backed SQLite database is required for local backups.')
    path = Path(name).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f'SQLite database file does not exist: {path}')
    return path


def _private_data_path():
    return Path(settings.BASE_DIR) / 'private_data'


def _media_path():
    value = getattr(settings, 'MEDIA_ROOT', None)
    return Path(value).expanduser().resolve() if value else None


def _secure_directory(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _copy_private_tree(source, destination):
    source = Path(source)
    if source.is_symlink() or any(path.is_symlink() for path in source.rglob('*')):
        raise ValueError(f'Symlinks are not allowed in private backup sources: {source}')
    shutil.copytree(
        source,
        destination,
        symlinks=False,
        ignore=shutil.ignore_patterns('.env', '.env.*'),
    )


def _snapshot_sqlite(source_path, destination_path):
    source = sqlite3.connect(str(source_path), timeout=30)
    destination = sqlite3.connect(destination_path)
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()


def create_local_backup(output_dir=None):
    """Create a consistent SQLite snapshot plus private data/media; never archive .env."""
    database_path = _sqlite_database_path()
    destination_dir = Path(output_dir or (Path(settings.BASE_DIR) / 'backups')).expanduser().resolve()
    _secure_directory(destination_dir)
    created = datetime.now(timezone.utc)
    filename = 'tradex-local-backup-' + created.strftime('%Y%m%dT%H%M%SZ') + '.tar.gz'
    archive_path = destination_dir / filename

    with tempfile.TemporaryDirectory(prefix='tradex-backup-', dir=destination_dir) as temporary:
        staging = Path(temporary)
        _snapshot_sqlite(database_path, staging / 'database.sqlite3')

        private_data = _private_data_path()
        private_included = private_data.is_dir()
        if private_included:
            _copy_private_tree(private_data, staging / 'private_data')

        media_path = _media_path()
        media_included = bool(media_path and media_path.is_dir())
        if media_included:
            _copy_private_tree(media_path, staging / 'media')

        manifest = {
            'format_version': BACKUP_FORMAT_VERSION,
            'created_at': created.isoformat(),
            'database_engine': 'sqlite3',
            'database_filename': database_path.name,
            'private_data_included': private_included,
            'media_included': media_included,
            'env_file_included': False,
            'restore_note': 'Restore only while the TradeX backend is stopped. Recreate secrets from your secure password manager; .env is intentionally excluded.',
        }
        (staging / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')

        temporary_archive = destination_dir / (filename + '.tmp')
        try:
            with tarfile.open(temporary_archive, 'w:gz') as archive:
                archive.add(staging / 'database.sqlite3', arcname='database.sqlite3')
                archive.add(staging / 'manifest.json', arcname='manifest.json')
                if private_included:
                    archive.add(staging / 'private_data', arcname='private_data')
                if media_included:
                    archive.add(staging / 'media', arcname='media')
            try:
                os.chmod(temporary_archive, 0o600)
            except OSError:
                pass
            os.replace(temporary_archive, archive_path)
        finally:
            if temporary_archive.exists():
                temporary_archive.unlink()

    return {
        'status': 'CREATED',
        'archive': str(archive_path),
        'created_at': created.isoformat(),
        'private_data_included': private_included,
        'media_included': media_included,
        'env_file_included': False,
    }


def _safe_archive_members(archive):
    allowed_roots = {'database.sqlite3', 'manifest.json', 'private_data', 'media'}
    members = archive.getmembers()
    if len(members) > 100000 or sum(member.size for member in members if member.isfile()) > 20 * 1024 * 1024 * 1024:
        raise ValueError('Backup archive exceeds the local restore safety limits.')
    for member in members:
        path = PurePosixPath(member.name)
        if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] not in allowed_roots:
            raise ValueError(f'Unsafe path in backup archive: {member.name}')
        if any(part == '.env' or part.startswith('.env.') for part in path.parts):
            raise ValueError('Environment secret files are not accepted in local backup archives.')
        if member.issym() or member.islnk() or member.isdev() or (not member.isdir() and not member.isfile()):
            raise ValueError(f'Only regular files and directories are allowed in backup archives: {member.name}')
    return members


def _replace_directory(source, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + '.restore-tmp')
    previous = destination.with_name(destination.name + '.pre-restore')
    if temporary.exists():
        shutil.rmtree(temporary)
    if previous.exists():
        raise ValueError(f'Previous restore safety directory already exists: {previous}')
    shutil.copytree(source, temporary, symlinks=False)
    moved_previous = False
    try:
        if destination.exists():
            os.replace(destination, previous)
            moved_previous = True
        os.replace(temporary, destination)
    except Exception:
        if moved_previous and previous.exists() and not destination.exists():
            os.replace(previous, destination)
        raise


def restore_local_backup(archive_path, confirm=False, safety_backup_dir=None):
    """Restore a validated archive after creating a safety backup of current local data."""
    if not confirm:
        raise ValueError('Restore is destructive. Re-run with --confirm after stopping the backend.')
    archive_path = Path(archive_path).expanduser().resolve()
    if not archive_path.is_file():
        raise ValueError(f'Backup archive does not exist: {archive_path}')

    with tarfile.open(archive_path, 'r:gz') as archive:
        members = _safe_archive_members(archive)
        names = {member.name for member in members}
        if 'database.sqlite3' not in names or 'manifest.json' not in names:
            raise ValueError('Backup archive is missing database.sqlite3 or manifest.json.')
        with tempfile.TemporaryDirectory(prefix='tradex-restore-') as temporary:
            staging = Path(temporary)
            for member in members:
                target = staging.joinpath(*PurePosixPath(member.name).parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise ValueError(f'Unable to read backup member: {member.name}')
                with source, target.open('wb') as destination:
                    shutil.copyfileobj(source, destination)

            manifest = json.loads((staging / 'manifest.json').read_text(encoding='utf-8'))
            if manifest.get('format_version') != BACKUP_FORMAT_VERSION or manifest.get('database_engine') != 'sqlite3':
                raise ValueError('Unsupported TradeX backup format or database engine.')

            database_config = settings.DATABASES.get('default') or {}
            if not str(database_config.get('ENGINE', '')).endswith('sqlite3') or not database_config.get('NAME') or str(database_config.get('NAME')) == ':memory:':
                raise ValueError('Restore requires a file-backed SQLite database configuration.')
            database_path = Path(database_config['NAME']).expanduser().resolve()
            private_source = staging / 'private_data'
            media_source = staging / 'media'
            media_destination = _media_path()
            if media_source.is_dir() and media_destination is None:
                raise ValueError('Backup contains media files but MEDIA_ROOT is not configured.')

            safety_backup = None
            if database_path.is_file():
                if safety_backup_dir is None:
                    safety_backup_dir = Path(settings.BASE_DIR) / 'backups' / 'pre-restore'
                safety_backup = create_local_backup(safety_backup_dir)

            database_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_database = database_path.with_name(database_path.name + '.restore-tmp')
            shutil.copy2(staging / 'database.sqlite3', temporary_database)
            check = sqlite3.connect(temporary_database)
            try:
                integrity = check.execute('PRAGMA integrity_check').fetchone()
                if not integrity or integrity[0] != 'ok':
                    raise ValueError('Backup database failed SQLite integrity_check.')
            finally:
                check.close()
            os.replace(temporary_database, database_path)

            if private_source.is_dir():
                _replace_directory(private_source, _private_data_path())
            if media_source.is_dir():
                _replace_directory(media_source, media_destination)

            private_restored = private_source.is_dir()
            media_restored = media_source.is_dir()

    return {
        'status': 'RESTORED',
        'archive': str(archive_path),
        'safety_backup': safety_backup['archive'] if safety_backup else None,
        'private_data_restored': private_restored,
        'media_restored': media_restored,
        'env_file_restored': False,
    }