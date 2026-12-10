"""validate_in_twin: the one tool that writes, and only to disposable sandboxes.

It asks the digital twin to reproduce up to two named causes, each in its own
matched T1 sandbox, and compares the probe pattern with the real lab. The real lab
is only probed. The twin runs in a separate process (``backend.twin.agent_validation``)
because no diagnostic module may import ``backend.twin`` (ground-truth isolation);
this module reads back one JSON report. The result is labelled sandbox evidence and
never enters a likelihood update.

Fault injection needs an explicit request: the tool exists only when the operator
sets ``INFRASAGE_AGENT_TWIN_VALIDATION=1`` (process environment or the project .env).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from backend.tools.diagnosis import _catalogue, exclusive_live_action
from backend.tools.schemas import PROBE_SERVICES, ValidateInTwinArgs

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / '.env'
SWITCH = 'INFRASAGE_AGENT_TWIN_VALIDATION'
TIMEOUT_SECONDS = 600
SANDBOX_SECONDS = 540
MODULE = 'backend.twin.agent_validation'


def enabled() -> bool:
    """True only when the operator opted in and the active app has a digital twin.

    The .env value wins over a stale export.
    """
    from lab.apps.registry import active_app
    if not active_app().supports_sandbox_validation:
        return False
    value = ''
    if ENV_FILE.is_file():
        try:
            from dotenv import dotenv_values
        except ImportError:
            dotenv_values = None
        if dotenv_values is not None:
            value = (dotenv_values(ENV_FILE).get(SWITCH) or '').strip()
    value = value or os.getenv(SWITCH, '').strip()
    return value.lower() in ('1', 'true', 'yes', 'on')


def _interpret(report: dict[str, Any]) -> tuple[str, str | None, list[str]]:
    candidates = report.get('candidates') or []
    reproduced = report.get('reproduced') or []
    statuses = {candidate['status'] for candidate in candidates}
    differing = sorted({difference['test_id'] for candidate in candidates if candidate['status'] == 'different'
                        for difference in candidate.get('differences') or []
                        if difference['test_id'] in PROBE_SERVICES})
    if len(reproduced) == 1:
        return 'confirmed', reproduced[0], differing
    if len(reproduced) > 1:
        return 'inconclusive', None, differing
    if 'different' in statuses:
        return 'refuted', None, differing
    if statuses == {'no_fault'}:
        return 'not_testable', None, differing
    return 'inconclusive', None, differing


def validate_in_twin(args: ValidateInTwinArgs) -> dict[str, Any]:
    if not enabled():
        raise PermissionError(f'twin validation is disabled; the operator enables it with {SWITCH}=1')
    known = set(_catalogue().initial_prior)
    unknown = [h for h in args.hypotheses if h not in known]
    if unknown:
        raise KeyError(f'Unknown hypothesis: {unknown}')
    command = [sys.executable, '-m', MODULE, '--allow-fault-injection', '--json',
               '--max-seconds', str(SANDBOX_SECONDS)]
    for hypothesis in args.hypotheses:
        command += ['--hypothesis', hypothesis]
    with exclusive_live_action():
        try:
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                       timeout=TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError(f'twin validation exceeded {TIMEOUT_SECONDS} s') from error
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    try:
        report = json.loads(lines[-1]) if lines else None
    except ValueError:
        report = None
    if not isinstance(report, dict):
        detail = (completed.stderr or completed.stdout or '').strip()[-400:]
        raise RuntimeError(f'twin validation returned no report (exit {completed.returncode}): {detail}')
    if not report.get('ok'):
        raise RuntimeError(f"twin validation failed: {report.get('error', 'unknown error')}")
    interpretation, validated, differing = _interpret(report)
    return {
        'evidence_kind': 'sandbox_validation',
        'enters_posterior': False,
        'investigation_id': args.investigation_id,
        'hypotheses': args.hypotheses,
        'interpretation': interpretation,
        'validated_hypothesis': validated,
        'differing_probes': differing,
        'observed_decision': report.get('observed_decision'),
        'candidates': report.get('candidates'),
        'statement': report.get('statement'),
        'elapsed_seconds': report.get('elapsed_seconds'),
        'note': ('Sandbox evidence: each named cause was injected into a disposable copy of the lab and '
                 'its probe pattern compared with the real one. It does not change any probability. '
                 'confirmed = only this cause reproduces the real pattern; refuted = it does not, see '
                 'differing_probes; not_testable = no catalogued sandbox fault for it.'),
    }
