"""Generate probes and an uncalibrated catalogue for any Docker Compose application.

Input is the project's normalized configuration (``docker compose config --format json``)
plus facts measured once when InfraSage starts or adopts it (which published ports answer
HTTP, the container TCP port each service listens on). Nothing here is app-specific.

Hypotheses, per service ``s``: ``s_stopped``, ``s_frozen``, ``s_unhealthy`` (only with a
declared health check); per dependency ``a -> b`` that shares a network:
``a_<network>_detached`` (``a`` lost a network its dependency path uses). Plus ``no_fault`` and
``other_unknown``.

Probes, per service: ``s_runtime_state``, ``s_process_state``, ``s_service_health`` (with
a health check), ``s_http_check`` (a published HTTP port), ``s_<network>_attachment``;
per dependency with a known port: ``a_b_connectivity``.

Likelihoods follow written propagation rules (``_expected``): a fault shows strongly on
its own service's probes and weakly, through ``depends_on``, on its dependents. Every row
is an engineering estimate and the model says so (``uncalibrated``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any

import yaml

FLOOR = 0.01
# Illustrative planner costs. An HTTP check on an entry point sees every fault upstream of it,
# so it is priced close to a metadata read; the TCP helper starts a container and costs more.
COSTS = {'runtime': {'energy_j': .05, 'latency_ms': 40}, 'attachment': {'energy_j': .05, 'latency_ms': 40},
         'health': {'energy_j': .05, 'latency_ms': 40}, 'process': {'energy_j': .08, 'latency_ms': 150},
         'http': {'energy_j': .06, 'latency_ms': 60}, 'tcp': {'energy_j': .3, 'latency_ms': 600}}
NAME = re.compile(r'[^a-z0-9]+')


def ident(text: str) -> str:
    """A catalogue identifier from a Compose name (lower case, underscores)."""
    value = NAME.sub('_', text.lower()).strip('_')
    if not value or not value[0].isalpha():
        value = 's_' + value
    return value


@dataclass
class Topology:
    services: list[str]
    depends_on: dict[str, list[str]]            # a -> [b, ...]
    networks: dict[str, list[str]]              # service -> declared networks
    healthchecks: set[str] = field(default_factory=set)
    http_services: dict[str, int] = field(default_factory=dict)   # service -> container port answering HTTP
    service_ports: dict[str, int] = field(default_factory=dict)   # service -> container TCP port

    def shared(self, a: str, b: str) -> list[str]:
        return sorted(set(self.networks.get(a, ())) & set(self.networks.get(b, ())))

    @property
    def edges(self) -> list[tuple[str, str]]:
        return [(a, b) for a in self.services for b in self.depends_on.get(a, ()) if self.shared(a, b)]

    def partitions(self) -> list[tuple[str, str]]:
        """(service, network) pairs whose loss cuts a dependency: one hypothesis each."""
        return sorted({(a, n) for a, b in self.edges for n in self.shared(a, b)})

    def upstream(self, service: str) -> set[str]:
        """Every service ``service`` depends on, transitively."""
        seen, stack = set(), list(self.depends_on.get(service, ()))
        while stack:
            current = stack.pop()
            if current not in seen:
                seen.add(current)
                stack.extend(self.depends_on.get(current, ()))
        return seen

    def pipeline(self) -> list[str]:
        """Entry points first, then what they depend on (a stable topological order)."""
        order, placed = [], set()
        dependents = {s: [a for a in self.services if s in self.depends_on.get(a, ())] for s in self.services}
        remaining = list(self.services)
        while remaining:
            ready = sorted(s for s in remaining if all(d in placed for d in dependents[s]))
            ready = ready or sorted(remaining)[:1]
            for service in ready:
                order.append(service)
                placed.add(service)
                remaining.remove(service)
        return order

    def to_json(self) -> dict[str, Any]:
        return {'services': self.services, 'depends_on': self.depends_on, 'networks': self.networks,
                'healthchecks': sorted(self.healthchecks), 'http_services': self.http_services,
                'service_ports': self.service_ports}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> 'Topology':
        return cls(list(data['services']), {k: list(v) for k, v in data['depends_on'].items()},
                   {k: list(v) for k, v in data['networks'].items()}, set(data.get('healthchecks') or ()),
                   dict(data.get('http_services') or {}), dict(data.get('service_ports') or {}))


def topology_from_config(config: dict[str, Any]) -> Topology:
    """Read services, dependencies, networks and health checks from a normalized config."""
    services = config.get('services') or {}
    if not services:
        raise ValueError('the compose configuration declares no services')
    names = sorted(services)
    depends, networks, health = {}, {}, set()
    for name in names:
        spec = services[name] or {}
        declared = spec.get('depends_on') or {}
        depends[name] = sorted(d for d in (declared if isinstance(declared, dict) else declared) if d in services)
        attached = spec.get('networks')
        networks[name] = sorted(attached) if attached else (['default'] if spec.get('network_mode') is None else [])
        check = spec.get('healthcheck') or {}
        if check and not check.get('disable') and check.get('test') not in (None, ['NONE']):
            health.add(name)
    return Topology(names, depends, networks, health)


# ---------------------------------------------------------------- tests and hypotheses
def tests_for(topology: Topology) -> dict[str, dict[str, Any]]:
    """test id -> {service, kind, outcomes, normal, description, args}."""
    tests: dict[str, dict[str, Any]] = {}

    def add(test_id, service, kind, outcomes, description, **args):
        tests[test_id] = {'service': service, 'kind': kind, 'outcomes': outcomes, 'normal': outcomes[0],
                          'description': description, 'args': args}
    for s in topology.services:
        i = ident(s)
        add(f'{i}_runtime_state', s, 'runtime', ['running', 'stopped'], f'Docker state of the {s} container')
        add(f'{i}_process_state', s, 'process', ['running', 'frozen'],
            f'Scheduler state of PID 1 in {s} (/proc/1/status); frozen when SIGSTOPped')
        if s in topology.healthchecks:
            add(f'{i}_service_health', s, 'health', ['healthy', 'unhealthy', 'unavailable'],
                f'Docker health-check status of {s}')
        if s in topology.http_services:
            add(f'{i}_http_check', s, 'http', ['ok', 'server_error', 'timeout', 'unreachable'],
                f'HTTP GET / on the loopback port {s} publishes')
        for network in topology.networks.get(s, ()):
            add(f'{i}_{ident(network)}_attachment', s, 'attachment', ['attached', 'detached'],
                f'Whether {s} is attached to the {network} network', network=network)
    for a, b in topology.edges:
        if b in topology.service_ports:
            add(f'{ident(a)}_{ident(b)}_connectivity', a, 'tcp',
                ['connected', 'refused', 'timeout', 'dns_error', 'unreachable'],
                f'TCP connect from inside {a} to {b}:{topology.service_ports[b]} (InfraSage helper)',
                destination=b, port=topology.service_ports[b])
    return tests


def hypotheses_for(topology: Topology) -> dict[str, dict[str, Any]]:
    """hypothesis id -> {kind, service, (peer), description}."""
    rows: dict[str, dict[str, Any]] = {'no_fault': {'kind': 'none', 'service': None,
                                                    'description': 'No fault: every service runs and serves requests'}}
    for s in topology.services:
        i = ident(s)
        rows[f'{i}_stopped'] = {'kind': 'stopped', 'service': s, 'description': f'The {s} container is stopped'}
        rows[f'{i}_frozen'] = {'kind': 'frozen', 'service': s,
                               'description': f'The {s} process is frozen while the container reports running'}
        if s in topology.healthchecks:
            rows[f'{i}_unhealthy'] = {'kind': 'unhealthy', 'service': s,
                                      'description': f'{s} runs but fails its declared health check'}
    for a, network in topology.partitions():
        peers = sorted({b for x, b in topology.edges if x == a and network in topology.shared(a, b)})
        rows[f'{ident(a)}_{ident(network)}_detached'] = {
            'kind': 'partition', 'service': a, 'networks': [network],
            'description': f'{a} lost its attachment to the {network} network (its path to {", ".join(peers)})'}
    rows['other_unknown'] = {'kind': 'unknown', 'service': None, 'description': 'A cause outside this catalogue'}
    return rows


# ---------------------------------------------------------------- propagation rules
def _affects_dependency(topology: Topology, service: str, hypothesis: dict[str, Any]) -> bool:
    """True when the hypothesis breaks something ``service`` relies on (not ``service`` itself)."""
    target = hypothesis.get('service')
    if target is None:
        return False
    upstream = topology.upstream(service)
    if hypothesis['kind'] == 'partition':
        return target == service or target in upstream
    return target in upstream


def _expected(topology: Topology, test: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, float]:
    """The engineering-estimate outcome distribution of one test under one hypothesis."""
    kind, service, h = test['kind'], test['service'], hypothesis
    own = h.get('service') == service
    if h['kind'] == 'unknown':
        normal = test['normal']
        rest = [o for o in test['outcomes'] if o != normal]
        return {normal: .5, **{o: .5 / len(rest) for o in rest}}
    if kind == 'runtime':
        if own and h['kind'] == 'stopped':
            return {'stopped': .95}
        return {'running': .98 if h['kind'] == 'none' else .97}
    if kind == 'process':
        if own and h['kind'] == 'frozen':
            return {'frozen': .95}
        return {'running': .98}
    if kind == 'health':
        if own and h['kind'] == 'stopped':
            return {'unavailable': .9, 'unhealthy': .05}
        if own and h['kind'] == 'unhealthy':
            return {'unhealthy': .9, 'unavailable': .05}
        if own and h['kind'] == 'frozen':
            return {'unhealthy': .6, 'healthy': .35}
        if _affects_dependency(topology, service, h):
            return {'healthy': .7, 'unhealthy': .25}
        return {'healthy': .97}
    if kind == 'http':
        if own and h['kind'] == 'stopped':
            return {'unreachable': .9, 'timeout': .04}
        if own and h['kind'] == 'frozen':
            return {'timeout': .85, 'unreachable': .05}
        if own and h['kind'] == 'unhealthy':
            return {'server_error': .5, 'ok': .3, 'timeout': .1}
        if _affects_dependency(topology, service, h):
            return {'stopped': {'server_error': .55, 'timeout': .15, 'unreachable': .1, 'ok': .2},
                    'frozen': {'timeout': .6, 'server_error': .2, 'ok': .15},
                    'partition': {'server_error': .6, 'timeout': .15, 'ok': .2},
                    'unhealthy': {'ok': .5, 'server_error': .35, 'timeout': .1}}[h['kind']]
        return {'ok': .95, 'server_error': .02}
    if kind == 'attachment':
        if h['kind'] == 'partition' and own and test['args']['network'] in h['networks']:
            return {'detached': .95}
        return {'attached': .98}
    if kind == 'tcp':
        destination = test['args']['destination']
        if h['kind'] == 'stopped' and h['service'] == destination:
            return {'dns_error': .85, 'refused': .1}
        if h['kind'] == 'frozen' and h['service'] == destination:
            return {'connected': .7, 'timeout': .25}  # the kernel still completes the handshake
        if (h['kind'] == 'partition' and own
                and set(topology.shared(service, destination)) <= set(h['networks'])):
            return {'dns_error': .85, 'unreachable': .1}
        return {'connected': .96}
    raise ValueError(f'unknown test kind {kind!r}')


def _distribution(outcomes: list[str], partial: dict[str, float]) -> dict[str, float]:
    """Spread the unassigned mass over the other outcomes, floor every outcome, normalize."""
    assigned = {o: p for o, p in partial.items() if o in outcomes}
    rest = [o for o in outcomes if o not in assigned]
    leftover = max(0.0, 1.0 - sum(assigned.values()))
    values = {o: assigned.get(o, leftover / len(rest) if rest else 0.0) for o in outcomes}
    values = {o: max(FLOOR, p) for o, p in values.items()}
    total = sum(values.values())
    rounded = {o: round(p / total, 4) for o, p in values.items()}
    first = outcomes[0]
    rounded[first] = round(rounded[first] + 1.0 - sum(rounded.values()), 4)
    return rounded


# ---------------------------------------------------------------- catalogue files
def catalogue_documents(topology: Topology, application: str) -> tuple[dict, dict, dict]:
    """``knowledge.yaml``, ``tests.yaml`` and ``probabilities.json`` for the loader."""
    tests = tests_for(topology)
    hypotheses = hypotheses_for(topology)
    basis = ['compose_topology']
    knowledge = {
        'schema_version': 1, 'catalogue_id': f'compose-{ident(application)}', 'version': '0.1.0',
        'status': 'candidate_unreviewed',
        'scope': {'application': application, 'deployment': 'docker_compose',
                  'single_primary_fault_assumption': True, 'contexts': list(topology.services)},
        'notes': ['Generated by lab/apps/compose_app/model.py from the Compose configuration.',
                  'Every likelihood is an engineering estimate from written propagation rules: uncalibrated.'],
        'sources': {'application': f'docker compose project {application}'},
        'hypotheses': {hid: {
            'component': row['service'] or ('none' if row['kind'] == 'none' else 'unknown'),
            'description': row['description'],
            'category': {'none': 'healthy_baseline', 'unknown': 'open_world'}.get(row['kind'], 'docker_runtime'),
            'environments': ['docker_compose'], 'review_status': 'proposed_unvalidated', 'source_basis': basis,
        } for hid, row in hypotheses.items()},
        'relationships': [],
    }
    test_docs = {
        'schema_version': 1, 'catalogue_id': f'compose-{ident(application)}-tests', 'version': '0.1.0',
        'live_execution_policy': 'deny_until_bound_and_verified',
        'assumption_policy': 'Probes are bound at runtime to the owned project by lab/apps/compose_app.',
        'tests': {tid: {
            'description': t['description'], 'component': t['service'],
            'target_selector': {'application': application, 'component': t['service']},
            'provider': 'docker',
            'execution': {'mode': 'on_demand_probe', 'logical_operation': t['kind'], 'live_binding': None,
                          'binding_status': 'runtime_verification_required', 'requires_configuration': True},
            'outcomes': list(t['outcomes']), 'normal_outcome': t['normal'],
            'availability': {'simulation': True, 'live': False, 'reason': 'Bound at runtime to the owned project'},
            'freshness_max_seconds': None,
            'synthetic_cost_for_planner_simulation': {**COSTS[t['kind']], 'status': 'illustrative_unmeasured'},
            'source_basis': [*basis, 'proposed_precision_probe'],
            'evidence_group': tid, 'review_status': 'proposed_unvalidated',
        } for tid, t in tests.items()},
    }
    faults = [h for h in hypotheses if h not in ('no_fault', 'other_unknown')]
    priors = {'no_fault': .4, **{h: round(.53 / len(faults), 6) for h in faults}, 'other_unknown': .07}
    priors['no_fault'] = round(1.0 - sum(p for h, p in priors.items() if h != 'no_fault'), 6)
    probabilities = {
        'schema_version': 1, 'model_id': f'compose-{ident(application)}-engineering-estimate', 'version': '0.1.0',
        'status': 'engineering_estimate_uncalibrated',
        'usage_policy': {'simulation': True, 'live_diagnosis': False,
                         'reason': 'Generated engineering estimates; not calibrated on fault-injection runs'},
        'assumptions': [
            'Single dominant initiating fault',
            'Per-test outcomes are conditionally independent given the hypothesis; each probe is its own evidence group',
            'uncalibrated: every row comes from the propagation rules in lab/apps/compose_app/model.py, not a fit',
            'other_unknown is deliberately uninformative: the normal outcome at 0.5 and the rest shared',
            'Priors are illustrative, not failure frequencies',
        ],
        'source_dataset': None, 'training_counts': None, 'priors': priors,
        'likelihoods': {tid: {hid: _distribution(t['outcomes'], _expected(topology, t, row))
                              for hid, row in hypotheses.items()}
                        for tid, t in tests.items()},
    }
    return knowledge, test_docs, probabilities


def write_catalogue(topology: Topology, application: str, directory: Path) -> Path:
    knowledge, tests, probabilities = catalogue_documents(topology, application)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'knowledge.yaml').write_text(yaml.safe_dump(knowledge, sort_keys=False))
    (directory / 'tests.yaml').write_text(yaml.safe_dump(tests, sort_keys=False))
    (directory / 'probabilities.json').write_text(json.dumps(probabilities, indent=2) + '\n')
    return directory


def probe_table(topology: Topology) -> dict[str, tuple[str, Any]]:
    """test id -> (service, probe) built from the shared probe kit."""
    from lab.apps import probekit
    table = {}
    for test_id, t in tests_for(topology).items():
        s = t['service']
        table[test_id] = (s, {
            'runtime': lambda: probekit.runtime(s),
            'process': lambda: probekit.process_state(s),
            'health': lambda: probekit.health(s),
            'http': lambda: probekit.http(s),
            'attachment': lambda: probekit.network_attachment(s, t['args'].get('network')),
            'tcp': lambda: probekit.tcp(s, t['args'].get('destination'), t['args'].get('port')),
        }[t['kind']]())
    return table
