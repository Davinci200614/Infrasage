"""Append-only JSONL incident log shared by the watchdog and the tool registry."""
import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DAEMON_DATA_DIR = ROOT / 'experiments/data/daemon'
INCIDENTS_PATH = DAEMON_DATA_DIR / 'incidents.jsonl'
LOCK_PATH = DAEMON_DATA_DIR / 'daemon.lock'
SCHEMA_VERSION = 1


def append_incident(record: dict[str, Any], path: str | Path = INCIDENTS_PATH) -> Path:
    """Append one JSON line and fsync it so a crash cannot lose a completed record."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, default=str, allow_nan=False, separators=(',', ':'))
    with path.open('a', encoding='utf-8') as handle:
        handle.write(line + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    return path


def latest_incident(path: str | Path = INCIDENTS_PATH) -> dict[str, Any] | None:
    """Return the newest valid record; a truncated or malformed line is skipped."""
    path = Path(path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return None
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            return record
    return None
