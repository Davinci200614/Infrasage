"""The confirmation script must refuse to inject without an explicit flag."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/confirm_sandbox.py"


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                          capture_output=True, text=True, timeout=60)


def test_confirmation_requires_explicit_fault_injection():
    result = _run()
    assert result.returncode == 2
    assert "--allow-fault-injection" in result.stderr


def test_help_needs_no_docker_or_lab():
    result = _run("--help")
    assert result.returncode == 0
    assert "--allow-fault-injection" in result.stdout
