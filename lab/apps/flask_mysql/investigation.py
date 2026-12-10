"""Core V1 adapter and investigation runner for the flask-mysql lab.

The orchestrator, planner and Bayesian engine are the unchanged Core ones; this module
only binds the catalogue's tests to the lab's probes. Capability checks do no I/O, and a
selected probe executes once.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any
import uuid

from backend.core.models import (
    Capability, CandidateBinding, Evidence, ExecutionStatus, InvestigationRequest, Observation,
)
from backend.core.orchestrator import StoppingConfig, run_live_investigation
from backend.diagnosis.catalogue_loader import LoadedCatalogues, load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from lab.apps.flask_mysql.probes import LIVE_PROBES, PROBES, ProbeUnavailable

CATALOGUE_DIR = Path(__file__).resolve().parents[3] / 'backend' / 'diagnosis' / 'catalogues' / 'flask_mysql'
NULL_HYPOTHESES = ('no_fault',)
UNKNOWN_HYPOTHESES = ('other_unknown',)
PROBE_TIMEOUT = 8.0


class FlaskMysqlAdapter:
    """Implements backend.core.models.InvestigationAdapter for the owned flask-mysql lab."""

    def __init__(self, catalogues: LoadedCatalogues, targets, test_ids=None):
        self.catalogues = catalogues
        self.targets = targets
        self.test_ids = tuple(test_ids or [t for t in catalogues.tests if t in PROBES])

    def _reference(self, test_id: str) -> str:
        service = PROBES[test_id][0]
        return f'{service}:{self.targets.containers[service].id[:12]}'

    def bindings(self) -> tuple[CandidateBinding, ...]:
        return tuple(CandidateBinding(
            self.catalogues.tests[test_id], self._reference(test_id),
            self.catalogues.test_metadata[test_id]['evidence_group'], PROBE_TIMEOUT,
        ) for test_id in self.test_ids)

    def check_capability(self, binding: CandidateBinding) -> Capability:
        test_id = binding.test.identifier
        if test_id not in PROBES:
            return Capability(False, 'no probe implements this test')
        if binding.target_reference != self._reference(test_id):
            return Capability(False, 'binding target does not match the owned container')
        return Capability(True, 'bound to an owned container')

    def execute(self, binding: CandidateBinding, *, deadline_seconds: float) -> Evidence:
        test_id = binding.test.identifier
        started = time.monotonic()
        try:
            outcome = PROBES[test_id][1](self.targets)
            status, reason = ExecutionStatus.COMPLETED, None
        except ProbeUnavailable as error:
            outcome, status, reason = None, ExecutionStatus.UNAVAILABLE, str(error)
        except Exception as error:  # a provider failure is an acquisition failure, never evidence
            outcome, status, reason = None, ExecutionStatus.FAILED, f'{type(error).__name__}: {error}'
        if outcome is not None and outcome not in binding.test.outcomes:
            outcome, status, reason = None, ExecutionStatus.FAILED, f'outcome {outcome!r} is outside the catalogue'
        observation = Observation(test_id, binding.target_reference, status, outcome,
                                  duration_seconds=time.monotonic() - started,
                                  timestamp=datetime.now(timezone.utc))
        metadata = {'provider': 'docker', 'probe': test_id, **({'reason': reason} if reason else {})}
        return Evidence(observation, metadata,
                        measurement_id=(test_id, uuid.uuid4().hex) if outcome is not None else None,
                        target_reference=binding.target_reference)


def _decision(diagnosed: str | None) -> str:
    return ('HEALTHY' if diagnosed in NULL_HYPOTHESES else 'DIAGNOSED') if diagnosed else 'ABSTAIN'


def _ranked(beliefs) -> list[dict[str, Any]]:
    return [{'hypothesis': h, 'posterior': round(p, 4)} for h, p in sorted(beliefs.items(), key=lambda i: -i[1])[:5]]


def _agent_check(catalogues, adapter, first, confidence_threshold, deadline_seconds) -> dict[str, Any]:
    """The agent's HEALTHY check (assess_investigation's rule), without a model.

    Every unused probe that could refute no_fault runs in one resumed round from the first
    round's posterior, its tests and evidence groups excluded, with no early stop.
    """
    from backend.tools.diagnosis import healthy_refuters  # catalogue-only rule shared with the agent
    attempted = list(dict.fromkeys(o.test_identifier for o in first.observations))
    groups = sorted({catalogues.test_metadata[t]['evidence_group'] for t in attempted})
    unavailable = {o.test_identifier for o in first.observations if o.execution_status != ExecutionStatus.COMPLETED}
    refuters = [row['test_id'] for row in healthy_refuters(
        catalogues, {'excluded_tests': attempted, 'excluded_groups': groups}, unavailable, probes=LIVE_PROBES)]
    if not refuters:
        return {'ran': False, 'reason': 'no unused probe could refute no_fault'}
    resumed = FlaskMysqlAdapter(catalogues, adapter.targets, refuters)
    request = InvestigationRequest(dict(first.final_beliefs), resumed.bindings(), deadline_seconds,
                                   excluded_tests=tuple(attempted), excluded_groups=tuple(groups),
                                   open_world_prior=dict(catalogues.initial_prior))
    stopping = StoppingConfig(confidence_threshold=confidence_threshold, max_tests=len(refuters),
                              minimum_successful_observations=len(refuters), unknown_hypotheses=UNKNOWN_HYPOTHESES)
    second = run_live_investigation(request, resumed, DiagnosticPolicy('ratio', resumed.test_ids, .02, .01), stopping).result
    return {'ran': True, 'probes': refuters, 'decision': _decision(second.diagnosed_hypothesis),
            'diagnosed_hypothesis': second.diagnosed_hypothesis, 'top_beliefs': _ranked(second.final_beliefs),
            'observations': [{'test_id': o.test_identifier, 'status': str(o.execution_status),
                              'outcome': o.observed_outcome} for o in second.observations]}


def run_app_investigation(targets, *, max_attempts: int = 8, confidence_threshold: float = 0.80,
                          deadline_seconds: float = 45.0, exhaustive: bool = False, agent_check: bool = False,
                          catalogue_dir: Path = CATALOGUE_DIR) -> dict[str, Any]:
    """One investigation of the owned lab; returns a JSON-safe payload like the launcher's.

    ``exhaustive`` runs every probe without stopping early, then judges the final posterior
    against ``confidence_threshold``. ``agent_check`` adds the agent's HEALTHY check.
    """
    catalogues = load_catalogues(catalogue_dir, research_mode=True)
    adapter = FlaskMysqlAdapter(catalogues, targets)
    request = InvestigationRequest(catalogues.initial_prior, adapter.bindings(), deadline_seconds,
                                   open_world_prior=dict(catalogues.initial_prior))
    test_count = len(adapter.test_ids)
    stopping = (StoppingConfig(confidence_threshold=1.0, max_tests=test_count, minimum_information_gain_bits=0.0,
                               unknown_hypotheses=UNKNOWN_HYPOTHESES)
                if exhaustive else
                StoppingConfig(confidence_threshold=confidence_threshold, max_tests=max_attempts,
                               unknown_hypotheses=UNKNOWN_HYPOTHESES))
    live = run_live_investigation(request, adapter, DiagnosticPolicy('ratio', adapter.test_ids, .02, .01), stopping)
    result = live.result
    leader = max(result.final_beliefs.items(), key=lambda item: item[1])
    diagnosed = result.diagnosed_hypothesis
    if exhaustive:  # every probe ran; the threshold judges only the final posterior
        diagnosed = leader[0] if leader[1] >= confidence_threshold else None
    decision = _decision(diagnosed)
    payload = {
        'application': 'flask-mysql',
        'model': {k: catalogues.metadata['model'][k] for k in ('model_id', 'version', 'status')},
        'decision': decision,
        'diagnosed_hypothesis': diagnosed,
        'leader': {'hypothesis': leader[0], 'posterior': round(leader[1], 4)},
        'top_beliefs': _ranked(result.final_beliefs),
        'reason': result.reason,
        'observations': [{'test_id': o.test_identifier, 'status': str(o.execution_status),
                          'outcome': o.observed_outcome, 'duration_s': round(o.duration_seconds, 3)}
                         for o in result.observations],
        'stopping': {'max_attempts': stopping.max_tests, 'confidence_threshold': stopping.confidence_threshold,
                     'exhaustive': exhaustive},
        'investigation': asdict(live),
    }
    if agent_check and not exhaustive:
        payload['agent_check'] = (_agent_check(catalogues, adapter, result, confidence_threshold, deadline_seconds)
                                  if decision == 'HEALTHY' else {'ran': False, 'reason': 'first round was not HEALTHY'})
    return json.loads(json.dumps(payload, default=str))
