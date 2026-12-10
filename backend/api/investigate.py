"""Public diagnostic entry point shared with the offline digital twin.

Only target identities enter this API: a Compose project name and its service
labels. Ground truth and fault injection stay in the caller, and diagnostic
packages never import the twin. The investigation runs the same calibrated
engine, Voting App adapter and live probes as ``./infrasage.sh investigate``.

The twin lab (``lab/compose.twin.yaml``) puts Redis, PostgreSQL and the worker
on one ``back-tier`` network, while the calibrated demo lab has separate
``redis-tier`` and ``db-tier`` networks. When a project has no network for a
role, both roles map to ``back-tier``; results on that topology are a transfer
test of the calibrated model, not a re-measurement of it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import ipaddress
import json
import math
import time
from typing import Any, Literal

import docker

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from backend.tools.diagnosis import healthy_refuters
from lab.investigation_service import (
    DEFAULT_CONFIDENCE, DEFAULT_DEADLINE, DEFAULT_MAX_ATTEMPTS, DEFAULT_MAX_ENERGY, NULL_HYPOTHESES, helper_image,
)
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)
from lab.voting_app_probes import ProbeContext

Outcome = str  # Native catalogue vocabulary: runtime state is not TCP status.
ExecutionStatus = Literal['completed', 'error']
EnergyMethod = Literal['measured', 'estimated', 'not_measured']

SERVICES = ('vote', 'redis', 'worker', 'db', 'result')
ROLE_NETWORKS = ('redis-tier', 'db-tier')
SHARED_NETWORK = 'back-tier'
EXHAUSTIVE_DEADLINE_SECONDS = 120.0
COLLECTOR_VERSION = 'voting-app-adapter-v2'


@dataclass(frozen=True)
class LabTarget:
    compose_project: str = 'infrasage-lab'
    services: tuple[str, ...] = SERVICES
    # Redis address captured by the caller before any change to the lab. A stopped Redis
    # loses its IP, and the TCP probes must keep testing the endpoint the worker used.
    redis_host: str | None = None


@dataclass(frozen=True)
class TestResult:
    __test__ = False  # Not a pytest test class.
    test_id: str
    outcome: Outcome
    execution_status: ExecutionStatus
    latency_ms: int
    observed_at: str | None = None
    collector_version: str | None = None
    energy_joules: float | None = None
    energy_method: EnergyMethod = 'not_measured'
    raw_reference: str | None = None
    target_identifier: str | None = None


@dataclass(frozen=True)
class InvestigationResult:
    decision: str
    abstained: bool
    posterior: dict[str, float] = field(default_factory=dict)
    tests: list[TestResult] = field(default_factory=list)
    total_tests: int = 0
    elapsed_seconds: float = 0.0
    # Full JSON-safe engine payload (observations and evidence records) for calibration
    # export. The twin's run record picks its fields explicitly and never stores this.
    payload: dict[str, Any] | None = field(default=None, compare=False, repr=False)


def _resolve_container(client, project, service):
    matches = client.containers.list(all=True, filters={'label': [
        f'com.docker.compose.project={project}', f'com.docker.compose.service={service}']})
    if len(matches) != 1:
        raise ValueError(f'Expected one {service} container in project {project}; found {len(matches)}')
    container = matches[0]
    container.reload()
    labels = container.attrs.get('Config', {}).get('Labels') or {}
    if (labels.get('com.docker.compose.project') != project
            or labels.get('com.docker.compose.service') != service):
        raise ValueError('Container labels changed during resolution')
    return container


def _resolve_network(client, project, name):
    matches = client.networks.list(filters={'label': [
        f'com.docker.compose.project={project}', f'com.docker.compose.network={name}']})
    if len(matches) > 1:
        raise ValueError(f'Ambiguous {name} network in project {project}')
    return matches[0] if matches else None


def _role_networks(client, project) -> dict[str, Any]:
    """Map each probe network role to a project network, falling back to the shared tier."""
    shared = _resolve_network(client, project, SHARED_NETWORK)
    roles = {}
    for role in ROLE_NETWORKS:
        network = _resolve_network(client, project, role) or shared
        if network is None:
            raise ValueError(f'Project {project} has neither a {role} nor a {SHARED_NETWORK} network')
        roles[role] = network
    return roles


def _network_ip(container, network) -> str | None:
    attachments = (container.attrs.get('NetworkSettings') or {}).get('Networks') or {}
    endpoints = [value for value in attachments.values() if value.get('NetworkID') == network.id]
    if len(endpoints) > 1:
        raise ValueError(f'Ambiguous {network.name} endpoint')
    return (endpoints[0].get('IPAddress') or None) if endpoints else None


def _loopback_url(container) -> str | None:
    if container.attrs.get('State', {}).get('Status') != 'running':
        return None
    bindings = (container.attrs.get('NetworkSettings') or {}).get('Ports', {}).get('80/tcp') or []
    loopback = [b for b in bindings if b.get('HostIp') == '127.0.0.1' and str(b.get('HostPort', '')).isdigit()]
    return f'http://127.0.0.1:{loopback[0]["HostPort"]}/' if len(loopback) == 1 else None


def _probe_context(client, target: LabTarget, helper_id: str | None) -> tuple[dict, ProbeContext, str | None]:
    containers = {service: _resolve_container(client, target.compose_project, service) for service in SERVICES}
    networks = _role_networks(client, target.compose_project)
    endpoints = {}
    redis_ip = target.redis_host or _network_ip(containers['redis'], networks['redis-tier'])
    if redis_ip is not None:
        ipaddress.ip_address(redis_ip)
    if redis_ip:
        endpoints['redis'] = (redis_ip, 6379)
    db_ip = _network_ip(containers['db'], networks['db-tier'])
    if db_ip:
        endpoints['db'] = (db_ip, 5432)
    urls = {service: url for service in ('vote', 'result') if (url := _loopback_url(containers[service]))}
    context = ProbeContext({service: c.id for service, c in containers.items()},
                           {role: network.id for role, network in networks.items()},
                           endpoints, urls, helper_id)
    return containers, context, redis_ip


def _stopping(test_count: int, exhaustive: bool) -> StoppingConfig:
    if exhaustive:
        # Calibration needs every probe's outcome (guide section 14: fixed core test set).
        return StoppingConfig(confidence_threshold=1.0, max_tests=test_count,
                              max_energy_joules=100.0, minimum_information_gain_bits=0.0)
    return StoppingConfig(confidence_threshold=DEFAULT_CONFIDENCE, max_tests=DEFAULT_MAX_ATTEMPTS,
                          max_energy_joules=DEFAULT_MAX_ENERGY)


def _measure_action(energy_client, test_func):
    """Telemetry is optional: never lose or repeat an executed diagnostic."""
    start_failed = False
    try:
        energy_client.start_measurement()
    except Exception:
        start_failed = True
    reading = None
    try:
        raw = test_func()
    finally:
        try:
            reading = energy_client.stop_measurement()
        except Exception:
            pass
    if reading is not None and not start_failed:
        value, method = reading.energy_joules, reading.energy_method
        if (method in ('measured', 'estimated') and isinstance(value, (int, float))
                and not isinstance(value, bool) and math.isfinite(value) and value >= 0):
            return raw, value, method
    return raw, None, 'not_measured'


def _agent_check(catalogues, manager, config, live, energy_measure) -> dict[str, Any]:
    """The agent's HEALTHY check without the model: the rule assess_investigation applies.

    When the first round ends HEALTHY, every unused probe that could refute no_fault runs
    in one resumed round that may not stop before each reports. It starts from the first
    round's posterior and excludes its tests and evidence groups, so the pair equals one
    run over the same evidence. The first round's verdict is left as it was.
    """
    observations = live.result.observations
    attempted = list(dict.fromkeys(obs.test_identifier for obs in observations))
    groups = sorted({group for test_id in attempted
                     for group in [catalogues.test_metadata.get(test_id, {}).get('evidence_group')]
                     if isinstance(group, str)})
    unavailable = {obs.test_identifier for obs in observations
                   if _map_execution_status(obs.execution_status) != 'completed'}
    refuters = [row['test_id'] for row in healthy_refuters(
        catalogues, {'excluded_tests': attempted, 'excluded_groups': groups}, unavailable)
        if row['test_id'] in config.test_ids]
    if not refuters:
        return {'ran': False, 'reason': 'no unused bound probe could refute no_fault'}
    stopping = StoppingConfig(confidence_threshold=DEFAULT_CONFIDENCE, max_tests=len(refuters),
                              max_energy_joules=DEFAULT_MAX_ENERGY,
                              minimum_successful_observations=len(refuters))
    second = run_voting_app_investigation(
        catalogues, manager, replace(config, test_ids=tuple(refuters)),
        DiagnosticPolicy('ratio', tuple(refuters), .02, .01), stopping,
        energy_measure=energy_measure, initial_beliefs=dict(live.result.final_beliefs),
        excluded_tests=attempted, excluded_groups=groups)
    diagnosed = second.result.diagnosed_hypothesis
    return {
        'ran': True,
        'rule': 'assess_investigation: HEALTHY is not accepted while an unused probe could refute no_fault',
        'probes': refuters,
        'decision': diagnosed if diagnosed is not None else 'abstain',
        'posterior': dict(second.result.final_beliefs),
        'tests': [{'test_id': obs.test_identifier, 'outcome': _map_outcome(obs.observed_outcome),
                   'execution_status': _map_execution_status(obs.execution_status)}
                  for obs in second.result.observations],
    }


def investigate(target: LabTarget, energy_client=None, *, exhaustive: bool = False,
                agent_check: bool = False) -> InvestigationResult:
    """Investigate one Compose project with the calibrated engine and every bindable live probe.

    ``exhaustive`` runs every bound probe without stopping early; callers set it from
    the run's split (calibration), never from the fault. ``agent_check`` adds the agent's
    HEALTHY check (see ``_agent_check``) to a non-exhaustive run and records it in the
    payload beside the unchanged first verdict.
    """
    started = time.monotonic()
    catalogues = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    client = None
    manager = None
    try:
        client = docker.from_env(timeout=3)
        helper_id, _ = helper_image(client)
        containers, context, redis_ip = _probe_context(client, target, helper_id)
        runtime_only = redis_ip is None or helper_id is None
        config = build_investigation_config(
            {'container_id': containers['redis'].id}, {'container_id': containers['worker'].id},
            redis_host=redis_ip, helper_image=helper_id, runtime_only=runtime_only,
            maximum_duration_seconds=EXHAUSTIVE_DEADLINE_SECONDS if exhaustive else DEFAULT_DEADLINE,
            probe_context=context)
        manager = CollectorManager(catalogues)
        methods: dict[str, str] = {}

        def measure(test_id, action):
            raw, joules, method = _measure_action(energy_client, action)
            methods[test_id] = method
            return raw, joules, method

        stopping = _stopping(len(config.test_ids), exhaustive)
        live = run_voting_app_investigation(
            catalogues, manager, config, DiagnosticPolicy('ratio', config.test_ids, .02, .01), stopping,
            energy_measure=measure if energy_client is not None else None)
        tests = [TestResult(
            test_id=obs.test_identifier, outcome=_map_outcome(obs.observed_outcome),
            execution_status=_map_execution_status(obs.execution_status),
            latency_ms=int(obs.duration_seconds * 1000), observed_at=obs.timestamp.isoformat(),
            collector_version=COLLECTOR_VERSION, energy_joules=obs.measured_energy_joules,
            energy_method=methods.get(obs.test_identifier, 'not_measured') if obs.measured_energy_joules is not None
            else 'not_measured',
            target_identifier=obs.target_identifier,
        ) for obs in live.result.observations]
        diagnosed = live.result.diagnosed_hypothesis
        decision = diagnosed if diagnosed is not None else 'abstain'
        check = None
        if agent_check and not exhaustive:
            check = (_agent_check(catalogues, manager, config, live,
                                  measure if energy_client is not None else None)
                     if diagnosed in NULL_HYPOTHESES else {'ran': False, 'reason': 'first round was not HEALTHY'})
        payload = json.loads(json.dumps({
            'model': {k: catalogues.metadata['model'][k] for k in ('model_id', 'version', 'status')},
            'stopping': asdict(stopping) | {'exhaustive': exhaustive},
            'healthy': diagnosed in NULL_HYPOTHESES,
            'investigation': asdict(live),
            **({'agent_check': check} if check is not None else {}),
        }, default=str, allow_nan=False))
        return InvestigationResult(decision, decision == 'abstain', dict(live.result.final_beliefs),
                                   tests, len(tests), time.monotonic() - started, payload)
    finally:
        if manager is not None:
            manager.close()
        if client is not None:
            client.close()


def _map_outcome(outcome: str | None) -> str:
    return outcome if outcome is not None else 'unknown'


def _map_execution_status(status) -> str:
    return 'completed' if str(status).lower() == 'completed' else 'error'
