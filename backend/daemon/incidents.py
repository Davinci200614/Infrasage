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
    with path.open('a+b') as handle:
        # Start on a fresh line if a crash left the previous record without its newline.
        handle.seek(0, os.SEEK_END)
        if handle.tell():
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b'\n':
                line = '\n' + line
        handle.write((line + '\n').encode('utf-8'))
        handle.flush()
        os.fsync(handle.fileno())
    return path


def read_incidents(path: str | Path = INCIDENTS_PATH) -> list[dict[str, Any]]:
    """Return valid records oldest first, each with an ``incident_id``.

    Records written before IDs existed get ``line-<n>`` (1-based file line), which
    is stable because the log is append-only. Truncated or malformed lines are skipped.
    """
    path = Path(path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except FileNotFoundError:
        return []
    records = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            if not isinstance(record.get('incident_id'), str):
                record = {**record, 'incident_id': f'line-{number}'}
            records.append(record)
    return records


def latest_incident(path: str | Path = INCIDENTS_PATH) -> dict[str, Any] | None:
    """Return the newest valid record; a truncated or malformed line is skipped."""
    records = read_incidents(path)
    return records[-1] if records else None
