"""The generic Compose adapter: topology, generated catalogue, probes, ownership and diagnosis, all mocked."""
from collections import namedtuple
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from backend.diagnosis.catalogue_loader import load_catalogues
from lab.apps import probekit
from lab.apps.base import run_table_investigation, table_agent_check
from lab.apps.compose_app import lab as compose_lab
from lab.apps.compose_app.app import descriptor_for
from lab.apps.compose_app import model
from lab.apps.compose_app.model import (
    Topology, catalogue_documents, hypotheses_for, ident, probe_table, topology_from_config,
    write_catalogue,
)

# A shop that is not the Voting App or flask-mysql: web -> api -> (cache, db), worker -> db.
CONFIG = {'services': {
    'web': {'image': 'web', 'depends_on': {'api': {'condition': 'service_started'}},
            'networks': {'front': None}, 'ports': [{'target': 80, 'published': '8080', 'protocol': 'tcp'}]},
    'api': {'image': 'api', 'depends_on': {'cache': {}, 'db': {'condition': 'service_healthy'}},
            'networks': {'front': None, 'back': None}},
    'cache': {'image': 'cache', 'networks': {'back': None}},
    'db': {'image': 'db', 'networks': {'back': None},
           'healthcheck': {'test': ['CMD', 'pg_isready'], 'interval': '5s'}},
    'worker': {'image': 'worker', 'depends_on': ['db'], 'networks': {'back': None}},
}}
PORTS = {'web': 80, 'api': 8000, 'cache': 6379, 'db': 5432, 'worker': 9000}


@pytest.fixture
def topology():
    topo = topology_from_config(CONFIG)
    topo.http_services = {'web': 80}
    topo.service_ports = dict(PORTS)
    return topo


def test_topology_reads_dependencies_networks_and_health_checks(topology):
    assert topology.services == ['api', 'cache', 'db', 'web', 'worker']
    assert topology.depends_on['api'] == ['cache', 'db'] and topology.depends_on['worker'] == ['db']
    assert topology.healthchecks == {'db'}
    assert topology.edges == [('api', 'cache'), ('api', 'db'), ('web', 'api'), ('worker', 'db')]
    assert topology.upstream('web') == {'api', 'cache', 'db'}
    order = topology.pipeline()
    assert order.index('web') < order.index('api') < order.index('db')
    assert Topology.from_json(json.loads(json.dumps(topology.to_json()))).to_json() == topology.to_json()


def test_generated_catalogue_passes_the_runtime_loader(topology, tmp_path):
    loaded = load_catalogues(write_catalogue(topology, 'shop', tmp_path / 'catalogue'), research_mode=True)
    assert set(loaded.initial_prior) == set(hypotheses_for(topology))
    assert {'no_fault', 'other_unknown', 'db_unhealthy', 'api_back_detached', 'web_front_detached',
            'worker_frozen'} <= set(
        loaded.initial_prior)
    assert 'cache_unhealthy' not in loaded.initial_prior  # no health check declared
    assert set(loaded.tests) == set(model.tests_for(topology)) == set(probe_table(topology))
    assert 'web_http_check' in loaded.tests and 'api_http_check' not in loaded.tests
    groups = [loaded.test_metadata[t]['evidence_group'] for t in loaded.tests]
    assert len(groups) == len(set(groups))
    assert 'uncalibrated' in ' '.join(loaded.metadata['model']['assumptions'])
    assert abs(sum(loaded.initial_prior.values()) - 1) < 1e-9


def test_propagation_rules_point_each_probe_at_its_own_fault(topology):
    _, _, probabilities = catalogue_documents(topology, 'shop')
    rows = probabilities['likelihoods']
    assert rows['db_runtime_state']['db_stopped']['stopped'] > .9
    assert rows['db_process_state']['db_frozen']['frozen'] > .9
    assert rows['api_db_connectivity']['db_stopped']['dns_error'] > .8
    # One network serves both of api's dependencies: losing it is one fault, seen on both paths.
    assert rows['api_db_connectivity']['api_back_detached']['dns_error'] > .8
    assert rows['api_cache_connectivity']['api_back_detached']['dns_error'] > .8
    assert rows['api_back_attachment']['api_back_detached']['detached'] > .9
    assert rows['api_front_attachment']['api_back_detached']['attached'] > .9
    assert rows['web_http_check']['db_frozen']['timeout'] > rows['web_http_check']['no_fault']['timeout']
    assert rows['web_http_check']['worker_stopped']['ok'] > .9  # web does not depend on worker
    for test in rows.values():
        for distribution in test.values():
            assert abs(sum(distribution.values()) - 1) < 1e-6 and min(distribution.values()) > 0


def test_descriptor_comes_from_the_topology(topology):
    descriptor = descriptor_for('shop', topology, probe_table(topology))
    assert descriptor.services == tuple(topology.services) and descriptor.ui_services == ('web',)
    assert descriptor.tcp_probe.endswith('_connectivity') and descriptor.default_probe in descriptor.live_probes
    assert ident('My-App.v2') == 'my_app_v2' and ident('9lives') == 's_9lives'


def test_overlay_rebinds_published_ports_to_loopback_and_labels_every_service():
    rendered = compose_lab.overlay(CONFIG, 'tok')
    assert rendered['services']['web']['ports'] == ['127.0.0.1::80/tcp']
    assert all(entry['labels'][compose_lab.TOKEN_LABEL] == 'tok' for entry in rendered['services'].values())
    assert 'ports' not in rendered['services']['db']


# ---------------------------------------------------------------- fakes for probes and runs
Exec = namedtuple('Exec', 'exit_code output')
NETWORKS = {'front': SimpleNamespace(id='front-id'), 'back': SimpleNamespace(id='back-id')}


class FakeContainer:
    def __init__(self, service, networks, status='running', pid1='S', tcp='connected', health='healthy'):
        self.id = f'{service}-0000000000000000'
        self.short_id = self.id[:10]
        self.status, self.pid1, self.tcp, self.client = status, pid1, tcp, None
        self.service = service
        self.labels = {'com.docker.compose.project': 'infrasage-c-shop', 'com.docker.compose.service': service,
                       compose_lab.TOKEN_LABEL: 'tok'}
        address = {'IPAddress': f'10.0.0.{len(service)}'} if status == 'running' else {}
        self.attrs = {'State': {'Health': {'Status': health}},
                      'NetworkSettings': {'Networks': {n: {'NetworkID': NETWORKS[n].id, **address} for n in networks},
                                          'Ports': {}}}

    def reload(self):
        pass

    def exec_run(self, command, **_):
        return Exec(0, f'Name:\tx\nState:\t{self.pid1} (s)\n'.encode())


# scenario -> (container changes, web HTTP answer)
SCENARIOS = {
    'no_fault': ({}, 200),
    'db_stopped': ({'db': {'status': 'exited'}}, 502),
    'api_stopped': ({'api': {'status': 'exited'}}, 502),
    'cache_frozen': ({'cache': {'pid1': 'T'}, 'api': {'tcp_to': {'cache': 'connected'}}}, 'timeout'),
    'api_back_detached': ({'api': {'networks': ['front']}}, 502),
}


def make_targets(topology, scenario):
    changes, _ = SCENARIOS[scenario]
    containers = {}
    for service in topology.services:
        change = {k: v for k, v in changes.get(service, {}).items() if k != 'tcp_to'}
        networks = change.pop('networks', topology.networks[service])
        containers[service] = FakeContainer(service, networks, **change)
    return probekit.Targets(containers, dict(NETWORKS), {'web': 1001}, None, dict(PORTS))


@pytest.fixture
def lab_world(monkeypatch, topology):
    state = {}

    def connect(client, container_id, host, port):
        return 'connected'

    def get(url, timeout):
        answer = SCENARIOS[state['scenario']][1]
        if answer == 'timeout':
            raise requests.Timeout()
        return SimpleNamespace(status_code=answer)
    monkeypatch.setattr(probekit, 'helper_connect', connect)
    monkeypatch.setattr(probekit.requests, 'get', get)
    return state


@pytest.mark.parametrize('scenario', [s for s in SCENARIOS if s != 'no_fault'])
def test_exhaustive_run_names_each_fault(scenario, topology, tmp_path, lab_world):
    lab_world['scenario'] = scenario
    directory = write_catalogue(topology, 'shop', tmp_path / 'catalogue')
    payload = run_table_investigation(directory, make_targets(topology, scenario), probe_table(topology),
                                      application='shop', exhaustive=True)
    assert payload['decision'] == 'DIAGNOSED' and payload['diagnosed_hypothesis'] == scenario


def test_healthy_project_is_healthy_and_the_agent_check_keeps_it(topology, tmp_path, lab_world):
    lab_world['scenario'] = 'no_fault'
    directory = write_catalogue(topology, 'shop', tmp_path / 'catalogue')
    catalogues = load_catalogues(directory, research_mode=True)
    targets, probes = make_targets(topology, 'no_fault'), probe_table(topology)
    payload = run_table_investigation(directory, targets, probes, application='shop', catalogues=catalogues)
    assert payload['decision'] == 'HEALTHY'
    check = table_agent_check(catalogues, targets, probes, payload, .8, 45)
    assert check['ran'] and check['decision'] == 'HEALTHY'
    assert not set(check['probes']) & {o['test_id'] for o in payload['observations']}


def test_a_failed_probe_in_a_run_all_round_does_not_force_abstain(topology, tmp_path, lab_world, monkeypatch):
    lab_world['scenario'] = 'cache_frozen'
    directory = write_catalogue(topology, 'shop', tmp_path / 'catalogue')
    probes = dict(probe_table(topology))
    service, _ = probes['api_cache_connectivity']

    def broken(targets):
        raise RuntimeError('helper crashed')
    probes['api_cache_connectivity'] = (service, broken)
    included = ['cache_process_state', 'api_cache_connectivity', 'web_http_check']
    payload = run_table_investigation(directory, make_targets(topology, 'cache_frozen'), probes, application='shop',
                                      include_tests=included, run_all_included=True, max_attempts=3,
                                      confidence_threshold=.7)
    assert payload['failed_checks'][0]['test_id'] == 'api_cache_connectivity'
    assert payload['decision'] == 'DIAGNOSED' and payload['diagnosed_hypothesis'] == 'cache_frozen'


def test_ownership_token_and_adopted_projects_refuse_faults(tmp_path, monkeypatch, topology):
    monkeypatch.setattr(compose_lab, 'STATE_ROOT', tmp_path)
    containers = make_targets(topology, 'no_fault').containers
    client = MagicMock()
    client.containers.get.side_effect = lambda identifier: next(c for c in containers.values() if c.id == identifier)
    client.networks.get.side_effect = lambda identifier: SimpleNamespace(
        id=identifier, attrs={'Labels': {'com.docker.compose.project': 'infrasage-c-shop'}})
    lab = compose_lab.ComposeLab(client, 'shop')
    lab.dir.mkdir(parents=True)
    manifest = {'project': 'infrasage-c-shop', 'files': ['x'], 'owned': False, 'token': None,
                'containers': {s: c.id for s, c in containers.items()},
                'networks': {r: n.id for r, n in NETWORKS.items()}, 'ports': {}, 'port_keys': {},
                'topology': topology.to_json()}
    (lab.dir / 'manifest.json').write_text(json.dumps(manifest))
    assert set(lab.status()) == set(topology.services)
    with pytest.raises(PermissionError, match='adopted'):
        lab.inject('stop', 'db', allow_fault_injection=True)
    with pytest.raises(PermissionError):
        lab.restore()
    (lab.dir / 'manifest.json').write_text(json.dumps({**manifest, 'owned': True, 'token': 'other'}))
    with pytest.raises(compose_lab.OwnershipError, match='token'):
        lab.targets()
    (lab.dir / 'manifest.json').write_text(json.dumps({**manifest, 'owned': True, 'token': 'tok'}))
    with pytest.raises(PermissionError, match='allow_fault_injection'):
        lab.inject('stop', 'db')
    containers['db'].labels['com.docker.compose.project'] = 'someone-else'
    with pytest.raises(compose_lab.OwnershipError, match='not owned'):
        lab.inject('stop', 'db', allow_fault_injection=True)


def test_restore_starts_what_stopped_and_restarts_its_running_dependents(tmp_path, monkeypatch, topology):
    monkeypatch.setattr(compose_lab, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(compose_lab, '_compose', lambda *args, **kwargs: None)
    containers = make_targets(topology, 'db_stopped').containers
    calls = []
    for service, container in containers.items():
        container.start = lambda s=service: calls.append(('start', s))
        container.restart = lambda timeout=None, s=service: calls.append(('restart', s))
    client = MagicMock()
    client.containers.get.side_effect = lambda identifier: next(c for c in containers.values() if c.id == identifier)
    client.networks.get.side_effect = lambda identifier: SimpleNamespace(
        id=identifier, attrs={'Labels': {'com.docker.compose.project': 'infrasage-c-shop'}})
    lab = compose_lab.ComposeLab(client, 'shop')
    lab.dir.mkdir(parents=True)
    (lab.dir / 'manifest.json').write_text(json.dumps({
        'project': 'infrasage-c-shop', 'files': ['x'], 'owned': True, 'token': 'tok',
        'containers': {s: c.id for s, c in containers.items()},
        'networks': {r: n.id for r, n in NETWORKS.items()}, 'ports': {}, 'port_keys': {},
        'topology': topology.to_json()}))
    lab.restore()
    # db was stopped: start it, then restart api, web and worker (they depend on it); cache is untouched.
    assert calls[0] == ('start', 'db')
    assert {c for c in calls[1:]} == {('restart', 'api'), ('restart', 'web'), ('restart', 'worker')}


def test_restore_escalates_to_a_full_restart_when_the_app_still_does_not_serve(tmp_path, monkeypatch, topology):
    monkeypatch.setattr(compose_lab, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(compose_lab, '_compose', lambda *args, **kwargs: None)
    answers = iter([False, True])
    monkeypatch.setattr(compose_lab, '_serves', lambda port: next(answers))
    containers = make_targets(topology, 'no_fault').containers
    restarts = []
    for service, container in containers.items():
        container.restart = lambda timeout=None, s=service: restarts.append(s)
    client = MagicMock()
    client.containers.get.side_effect = lambda identifier: next(c for c in containers.values() if c.id == identifier)
    client.networks.get.side_effect = lambda identifier: SimpleNamespace(
        id=identifier, attrs={'Labels': {'com.docker.compose.project': 'infrasage-c-shop'}})
    lab = compose_lab.ComposeLab(client, 'shop')
    lab.dir.mkdir(parents=True)
    (lab.dir / 'manifest.json').write_text(json.dumps({
        'project': 'infrasage-c-shop', 'files': ['x'], 'owned': True, 'token': 'tok',
        'containers': {s: c.id for s, c in containers.items()},
        'networks': {r: n.id for r, n in NETWORKS.items()}, 'ports': {'web': 1001}, 'port_keys': {},
        'topology': topology.to_json()}))
    lab.restore()
    # Nothing looked broken, but the app did not serve: every service restarts, dependencies first.
    assert restarts == list(reversed(topology.pipeline()))


def test_the_kit_tcp_config_is_one_the_pinned_helper_accepts():
    from backend.collectors.tcp_probe import valid_probe_config
    config = dict(redis_host='10.0.0.3', redis_port=3306, connection_timeout=probekit.TCP_TIMEOUT,
                  execution_deadline=probekit.TCP_DEADLINE, helper_image='sha256:' + 'a' * 64)
    assert valid_probe_config(config)
