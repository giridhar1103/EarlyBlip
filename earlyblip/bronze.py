"""Transient raw files. Written atomically, read once into silver, deleted after the commit."""
import gzip
import json
import os
import zipfile
from datetime import timezone
from pathlib import Path

from . import config


def path_for(source, window_start):
    window_start = window_start.astimezone(timezone.utc)
    stamp = window_start.strftime('%Y%m%dT%H%M')
    ext = 'jsonl.gz' if source == 'hn' else 'gkg.csv.zip'
    return config.BRONZE_DIR / source / window_start.strftime('%Y-%m-%d') / f'{stamp}.{ext}'


def write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.part')
    with open(tmp, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    return len(data)


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.part')
    with gzip.open(tmp, 'wt', encoding='utf-8') as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
    os.replace(tmp, path)
    return path.stat().st_size


def read_jsonl(path):
    with gzip.open(path, 'rt', encoding='utf-8') as handle:
        return [json.loads(line) for line in handle if line.strip()]


def is_valid(path):
    """A retained file from an earlier failed attempt is reused only if it is intact."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return False
    try:
        if path.name.endswith('.zip'):
            with zipfile.ZipFile(path) as archive:
                return archive.testzip() is None
        with gzip.open(path, 'rb') as handle:
            while handle.read(1 << 20):
                pass
        return True
    except (OSError, EOFError, zipfile.BadZipFile):
        return False


def delete(path):
    path = Path(path)
    size = path.stat().st_size if path.exists() else 0
    path.unlink(missing_ok=True)   # empty day folders are removed by the sweeper, not here (lanes race)
    return size


def held_bytes():
    if not config.BRONZE_DIR.exists():
        return 0, 0
    files = [p for p in config.BRONZE_DIR.rglob('*') if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)
