"""What every diagnosable application offers the tools, agent, console and watchdog.

An application is a ``LabApp``: a name and title, its adapter descriptor, its catalogue,
an ownership-checked view of its running containers (``owned``), one investigation
(``investigate``) and one probe (``probe``). The tools and the agent call only this
interface, so they hold no application names.

Apps whose probes are plain functions of resolved ``Targets`` (flask-mysql, any Compose
project) share ``ProbeTableAdapter`` and ``run_table_investigation``: Core V1's loop
unchanged, the launcher's payload shape, and resume support for the agent's rounds.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Callable, Iterator, Mapping, Sequence
import uuid

from backend.core.models import (
    Capability, CandidateBinding, Evidence, ExecutionStatus, InvestigationRequest, Observation,
)
from backend.core.orchestrator import StoppingConfig, run_live_investigation
from backend.diagnosis.catalogue_loader import LoadedCatalogues, load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from lab.apps.probekit import Probe, ProbeUnavailable, Targets

NULL_HYPOTHESES = ('no_fault',)
PROBE_TIMEOUT = 20.0


class LabApp:
    """One diagnosable application. Subclasses fill the attributes and the three methods."""
    name: str
    title: str
    descriptor: Any
    catalogue_dir: Path
    compose_path: Path
    supports_sandbox_validation: bool = False

    @contextmanager
    def owned(self) -> Iterator[tuple[Any, Any]]:
        """Yield ``(lab, client)``: an ownership-checked lab view and its Docker client."""
        raise NotImplementedError

    def investigate(self, *, max_attempts: int, confidence_threshold: float, policy: str = 'ratio',
                    resume: Mapping[str, Any] | None = None, include_tests: Sequence[str] | None = None,
                    run_all_included: bool = False) -> dict[str, Any]:
        raise NotImplementedError

    def probe(self, name: str) -> dict[str, Any]:
        """One probe: ``observation``, ``admitted``, ``admission_reason``, ``final_beliefs``."""
        raise NotImplementedError

    def public(self) -> dict[str, Any]:
        prefix = './infrasage.sh' if self.name == 'voting-app' else f'./infrasage.sh --app {self.name}'
        return {'app': self.name, 'title': self.title, 'sandbox_validation': self.supports_sandbox_validation,
                'start_command': f'{prefix} start', 'watch_command': f'{prefix} watch'}


class OwnedTargets:
    """The lab view the evidence tools read, built from ownership-checked ``Targets``."""

    def __init__(self, targets: Targets, ui_services: Sequence[str] = ()):
        self.targets = targets
        self.ui_services = tuple(ui_services)
        self.manifest = {
            'services': {service: container.id for service, container in targets.containers.items()},
            'networks': {role: network.id for role, network in targets.networks.items()},
            'images': {},
        }

    def validate_resources(self) -> None:
        """Every resolved container still carries the Compose project it was resolved under."""
        projects = set()
        for service, container in self.targets.containers.items():
            container.reload()
            labels = container.labels or {}
            if labels.get('com.docker.compose.service') != service:
                raise ValueError(f'{service}: container {container.id[:12]} changed service label')
            projects.add(labels.get('com.docker.compose.project'))
        if len(projects) != 1:
            raise ValueError(f'resolved containers span projects {sorted(map(str, projects))}')

    def owned_container(self, service: str):
        if service not in self.targets.containers:
            raise ValueError(f'unknown service {service!r}')
        container = self.targets.containers[service]
        container.reload()
        return container

    def owned_network(self, role: str):
        if role not in self.targets.networks:
            raise ValueError(f'unknown network {role!r}')
        return self.targets.networks[role]

    def service_url(self, service: str) -> str:
        port = self.targets.ports.get(service)
        if service not in self.ui_services or port is None:
            raise ValueError(f'{service} publishes no loopback HTTP port')
        return f'http://127.0.0.1:{port}/'


class ProbeTableAdapter:
    """Implements backend.core.models.InvestigationAdapter from a ``{test_id: (service, probe)}`` table."""

    def __init__(self, catalogues: LoadedCatalogues, targets: Targets,
                 probes: Mapping[str, tuple[str, Probe]], test_ids: Sequence[str] | None = None):
        self.catalogues = catalogues
        self.targets = targets
        self.probes = probes
        self.test_ids = tuple(test_ids or [t for t in catalogues.tests if t in probes])

    def _reference(self, test_id: str) -> str:
        service = self.probes[test_id][0]
        return f'{service}:{self.targets.containers[service].id[:12]}'

    def bindings(self) -> tuple[CandidateBinding, ...]:
        return tuple(CandidateBinding(
            self.catalogues.tests[test_id], self._reference(test_id),
            self.catalogues.test_metadata[test_id]['evidence_group'], PROBE_TIMEOUT,
        ) for test_id in self.test_ids)

    def check_capability(self, binding: CandidateBinding) -> Capability:
        test_id = binding.test.identifier
        if test_id not in self.probes:
            return Capability(False, 'no probe implements this test')
        if binding.target_reference != self._reference(test_id):
            return Capability(False, 'binding target does not match the owned container')
        return Capability(True, 'bound to an owned container')

    def execute(self, binding: CandidateBinding, *, deadline_seconds: float) -> Evidence:
        from lab.progress import report_progress  # the console's per-run observer
        test_id = binding.test.identifier
        started = time.monotonic()
        report_progress(phase='probe_started', test_id=test_id)
        try:
            outcome = self.probes[test_id][1](self.targets)
            status, reason = ExecutionStatus.COMPLETED, None
        except ProbeUnavailable as error:
            outcome, status, reason = None, ExecutionStatus.UNAVAILABLE, str(error)
        except Exception as error:  # a provider failure is an acquisition failure, never evidence
            outcome, status, reason = None, ExecutionStatus.FAILED, f'{type(error).__name__}: {error}'
        if outcome is not None and outcome not in binding.test.outcomes:
            outcome, status, reason = None, ExecutionStatus.FAILED, f'outcome {outcome!r} is outside the catalogue'
        report_progress(phase='probe_finished', test_id=test_id, status=status.value, outcome=outcome)
        observation = Observation(test_id, binding.target_reference, status, outcome,
                                  duration_seconds=time.monotonic() - started,
                                  timestamp=datetime.now(timezone.utc))
        metadata = {'provider': 'docker', 'probe': test_id, **({'reason': reason} if reason else {}),
                    **({'execution_result': {'error': reason}} if reason else {})}
        return Evidence(observation, metadata,
                        measurement_id=(test_id, uuid.uuid4().hex) if outcome is not None else None,
                        target_reference=binding.target_reference)


def ranked(beliefs: Mapping[str, float], count: int = 5) -> list[dict[str, Any]]:
    return [{'hypothesis': h, 'posterior': round(p, 4)}
            for h, p in sorted(beliefs.items(), key=lambda item: (-item[1], item[0]))[:count]]


def decision_for(diagnosed: str | None) -> str:
    return ('HEALTHY' if diagnosed in NULL_HYPOTHESES else 'DIAGNOSED') if diagnosed else 'ABSTAIN'


def run_table_investigation(catalogue_dir: Path, targets: Targets, probes: Mapping[str, tuple[str, Probe]], *,
                            application: str, max_attempts: int = 8, confidence_threshold: float = 0.80,
                            deadline_seconds: float = 45.0, policy: str = 'ratio', exhaustive: bool = False,
                            resume: Mapping[str, Any] | None = None, include_tests: Sequence[str] | None = None,
                            run_all_included: bool = False, unknown_hypotheses: Sequence[str] = ('other_unknown',),
                            catalogues: LoadedCatalogues | None = None) -> dict[str, Any]:
    """One investigation through the unchanged Core loop; returns the launcher's payload shape.

    ``resume`` (``initial_beliefs``, ``excluded_tests``, ``excluded_groups``) continues a
    stored round; ``include_tests`` binds only those probes; ``run_all_included`` keeps the
    threshold from stopping before each included probe reports. ``exhaustive`` runs every
    probe and judges only the final posterior against ``confidence_threshold``.
    """
    from lab.investigation_service import _summarize_checks

    resume = resume or {}
    catalogues = catalogues or load_catalogues(catalogue_dir, research_mode=True)
    adapter = ProbeTableAdapter(catalogues, targets, probes)
    if include_tests:
        requested = list(dict.fromkeys(include_tests))
        unbound = [test_id for test_id in requested if test_id not in adapter.test_ids]
        if unbound:
            raise ValueError(f'probes cannot be bound in this lab: {unbound}')
        adapter = ProbeTableAdapter(catalogues, targets, probes, requested)
    request = InvestigationRequest(
        dict(resume.get('initial_beliefs') or catalogues.initial_prior), adapter.bindings(), deadline_seconds,
        excluded_tests=tuple(resume.get('excluded_tests') or ()),
        excluded_groups=tuple(resume.get('excluded_groups') or ()),
        open_world_prior=dict(catalogues.initial_prior))
    count = len(adapter.test_ids)
    if exhaustive:
        stopping = StoppingConfig(confidence_threshold=1.0, max_tests=count, minimum_information_gain_bits=0.0,
                                  unknown_hypotheses=tuple(unknown_hypotheses))
    else:
        stopping = StoppingConfig(
            confidence_threshold=confidence_threshold, max_tests=max_attempts,
            minimum_successful_observations=count if include_tests and run_all_included else 1,
            unknown_hypotheses=tuple(unknown_hypotheses))
    live = run_live_investigation(request, adapter, DiagnosticPolicy(policy, adapter.test_ids, .02, .01), stopping)
    result = live.result
    leader = max(result.final_beliefs.items(), key=lambda item: item[1])
    diagnosed = result.diagnosed_hypothesis
    attempted = {o.test_identifier for o in result.observations}
    every_included_ran = bool(include_tests) and run_all_included and set(adapter.test_ids) <= attempted
    if exhaustive or every_included_ran:
        # Every requested probe was attempted (a failed one included): the threshold judges
        # only the final posterior, so one probe that could not collect cannot force ABSTAIN.
        diagnosed = leader[0] if leader[1] >= confidence_threshold else None
    investigation = asdict(live)
    summary = _summarize_checks(investigation, None)
    summary['diagnosed_hypothesis'] = diagnosed
    summary['decision'] = decision_for(diagnosed)
    payload = {
        'application': application,
        'mode': 'research prototype; see model.status for how the likelihoods were obtained',
        'model': {k: catalogues.metadata['model'][k] for k in ('model_id', 'version', 'status')},
        'stopping': {'max_attempts': stopping.max_tests, 'confidence_threshold': confidence_threshold,
                     'policy': policy, **({'exhaustive': True} if exhaustive else {})},
        **summary,
        'leader': {'hypothesis': leader[0], 'posterior': round(leader[1], 4)},
        'top_beliefs': ranked(result.final_beliefs),
        'observations': [{'test_id': o.test_identifier, 'status': str(o.execution_status),
                          'outcome': o.observed_outcome, 'duration_s': round(o.duration_seconds, 3)}
                         for o in result.observations],
        'investigation': investigation,
    }
    return json.loads(json.dumps(payload, default=str))


def table_agent_check(catalogues: LoadedCatalogues, targets: Targets, probes: Mapping[str, tuple[str, Probe]],
                      payload: Mapping[str, Any], confidence_threshold: float, deadline_seconds: float,
                      unknown_hypotheses: Sequence[str] = ('other_unknown',)) -> dict[str, Any]:
    """The agent's HEALTHY check (assess_investigation's rule), without a model.

    After a HEALTHY first round, every unused probe that could refute no_fault runs in one
    resumed round from that round's posterior, its tests and groups excluded, no early stop.
    """
    if payload['decision'] != 'HEALTHY':
        return {'ran': False, 'reason': 'first round was not HEALTHY'}
    from backend.tools.diagnosis import healthy_refuters  # catalogue-only rule shared with the agent
    first = payload['investigation']['result']
    attempted = list(dict.fromkeys(o['test_identifier'] for o in first['observations']))
    groups = sorted({catalogues.test_metadata[t]['evidence_group'] for t in attempted})
    unavailable = {o['test_identifier'] for o in first['observations'] if o['execution_status'] != 'completed'}
    live = {test_id: service for test_id, (service, _) in probes.items()}
    refuters = [row['test_id'] for row in healthy_refuters(
        catalogues, {'excluded_tests': attempted, 'excluded_groups': groups}, unavailable, probes=live)]
    if not refuters:
        return {'ran': False, 'reason': 'no unused probe could refute no_fault'}
    second = run_table_investigation(
        Path(), targets, probes, application=str(payload.get('application')), max_attempts=len(refuters),
        confidence_threshold=confidence_threshold, deadline_seconds=deadline_seconds,
        resume={'initial_beliefs': first['final_beliefs'], 'excluded_tests': attempted, 'excluded_groups': groups},
        include_tests=refuters, run_all_included=True, unknown_hypotheses=unknown_hypotheses, catalogues=catalogues)
    return {'ran': True, 'probes': refuters, 'decision': second['decision'],
            'diagnosed_hypothesis': second['diagnosed_hypothesis'], 'top_beliefs': second['top_beliefs'],
            'observations': [{k: o[k] for k in ('test_id', 'status', 'outcome')} for o in second['observations']]}


class TableApp(LabApp):
    """A ``LabApp`` whose probes are a ``{test_id: (service, probe)}`` table over ``Targets``."""
    probes: Mapping[str, tuple[str, Probe]]
    unknown_hypotheses: tuple[str, ...] = ('other_unknown',)

    def targets(self, client) -> Targets:
        raise NotImplementedError

    @contextmanager
    def _client(self):
        import docker
        client = docker.from_env(timeout=10)
        try:
            yield client
        finally:
            client.close()

    @contextmanager
    def owned(self):
        with self._client() as client:
            yield OwnedTargets(self.targets(client), self.descriptor.ui_services), client

    def _run(self, **options) -> dict[str, Any]:
        with self._client() as client:
            return run_table_investigation(self.catalogue_dir, self.targets(client), self.probes,
                                           application=self.name, unknown_hypotheses=self.unknown_hypotheses,
                                           **options)

    def investigate(self, *, max_attempts, confidence_threshold, policy='ratio', resume=None,
                    include_tests=None, run_all_included=False):
        return self._run(max_attempts=max_attempts, confidence_threshold=confidence_threshold, policy=policy,
                         resume=resume, include_tests=include_tests, run_all_included=run_all_included)

    def probe(self, name: str) -> dict[str, Any]:
        if name not in self.probes:
            raise RuntimeError(f'{name} is not a probe of {self.title}')
        payload = self._run(max_attempts=1, confidence_threshold=1.0, policy='fixed', include_tests=[name])
        result = payload['investigation']['result']
        event = next((e for e in payload['investigation']['trace'] if e['event'] == 'observation'), {})
        return {'observation': result['observations'][0] if result['observations'] else None,
                'admitted': event.get('admitted', False), 'admission_reason': event.get('reason'),
                'final_beliefs': result['final_beliefs']}


def resolve_targets_from_manifest(client, manifest: Mapping[str, Any], project: str,
                                  port_map: Mapping[str, str], error: Callable[[str], Exception]) -> Targets:
    """Ownership-checked ``Targets`` from a Compose manifest: every container and network must
    carry the project's Compose label, and published ports must bind to loopback."""
    containers, networks, ports = {}, {}, {}
    for service, identifier in manifest['containers'].items():
        container = client.containers.get(identifier)
        labels = container.labels
        if (labels.get('com.docker.compose.project') != project
                or labels.get('com.docker.compose.service') != service):
            raise error(f'{service}: container {container.short_id} is not owned by {project}')
        containers[service] = container
    for role, identifier in manifest['networks'].items():
        network = client.networks.get(identifier)
        if network.attrs.get('Labels', {}).get('com.docker.compose.project') != project:
            raise error(f'{role}: network is not owned by {project}')
        networks[role] = network
    for service, port in port_map.items():
        bindings = (containers[service].attrs.get('NetworkSettings', {}).get('Ports') or {}).get(port) or []
        ports[service] = next((int(b['HostPort']) for b in bindings if b.get('HostIp') == '127.0.0.1'),
                              (manifest.get('ports') or {}).get(service))
    return Targets(containers, networks, ports, client)
