"""The scenario exporter writes one replay file per valid run."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/export_agent_scenarios.py"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                          capture_output=True, text=True, timeout=60)


def _record(run_id: str, *, valid: bool = True) -> dict:
    return {
        'run_id': run_id,
        'split': 'evaluation',
        'lab_status': 'valid' if valid else 'invalid',
        'diagnosis': {
            'decision': 'abstain',
            'posterior': {'redis_process_stopped': 0.445, 'no_fault': 0.2},
            'tests': [{'test_id': 'redis_runtime_state', 'execution_status': 'completed',
                       'outcome': 'stopped'}],
        },
    }


def test_help_needs_no_data():
    result = _run("--help")
    assert result.returncode == 0
    assert "--split" in result.stdout


def test_writes_one_scenario_per_valid_run(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "good.json").write_text(json.dumps(_record("run-1")))
    (runs / "bad.json").write_text(json.dumps(_record("run-2", valid=False)))
    out = tmp_path / "out"

    result = _run("--runs", str(runs), "--out", str(out))

    assert result.returncode == 0
    files = list(out.glob("*.json"))
    assert [path.name for path in files] == ["twin-run-1.json"]
    scenario = json.loads(files[0].read_text())
    assert scenario["expect"]["tools_any_of"] == ["run_investigation"]


def test_empty_directory_returns_a_failure(tmp_path):
    result = _run("--runs", str(tmp_path), "--out", str(tmp_path / "out"))
    assert result.returncode == 1
