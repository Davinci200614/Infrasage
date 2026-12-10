"""Second application (vendored nginx-flask-mysql): probes, adapter, catalogue and lab, all mocked."""
from collections import namedtuple
from types import SimpleNamespace

import pytest
import requests
import yaml

from backend.core.models import ExecutionStatus
from backend.diagnosis.catalogue_loader import load_catalogues
from lab.apps import probekit
from lab.apps.flask_mysql import investigation, lab as lab_module, probes
from lab.apps.flask_mysql.descriptor import FLASK_MYSQL
from lab.apps.flask_mysql.investigation import CATALOGUE_DIR, FlaskMysqlAdapter, run_app_investigation
from lab.apps.flask_mysql.lab import PROJECT, SCENARIOS, FlaskMysqlLab, OwnershipError, Targets

Exec = namedtuple('Exec', 'exit_code output')
NETWORK = SimpleNamespace(id='backnet-id')


class FakeContainer:
    def __init__(self, service, status='running', health='healthy', pid1='S', tcp='connected', attached=True):
        self.id = f'{service}-container-id-0000'
        self.short_id = self.id[:10]
        self.status = status
        self.labels = {'com.docker.compose.project': PROJECT, 'com.docker.compose.service': service}
        self.pid1, self.tcp, self.exec_calls, self.client = pid1, tcp, [], None
        address = {'IPAddress': f'10.0.0.{len(service)}'} if status == 'running' else {}
        networks = {'backnet': {'NetworkID': 'backnet-id', **address}} if attached else {}
        self.attrs = {'State': {'Health': {'Status': health}}, 'NetworkSettings': {'Networks': networks, 'Ports': {}}}

    def reload(self):
        pass

    def exec_run(self, command, **_):
        self.exec_calls.append(command)
        if command[:2] == ['cat', '/proc/1/status']:
            return Exec(0, f'Name:\tmariadbd\nState:\t{self.pid1} (state)\n'.encode())
        return Exec(0, (self.tcp + '\n').encode())


# What each scenario looks like to the probes; HTTP outcomes are mocked separately.
STATES = {
    'healthy': ({}, {'proxy': 200, 'backend': 200}),
    'db_stopped': ({'db': {'status': 'exited'}, 'backend': {'tcp': 'dns_error'}}, {'proxy': 500, 'backend': 500}),
    'backend_stopped': ({'backend': {'status': 'exited'}}, {'proxy': 502, 'backend': 'refused'}),
    'proxy_stopped': ({'proxy': {'status': 'exited'}}, {'proxy': 'refused', 'backend': 200}),
    'db_frozen': ({'db': {'pid1': 'T'}}, {'proxy': 'timeout', 'backend': 'timeout'}),
    'backend_db_network_failure': ({'backend': {'attached': False, 'tcp': 'dns_error'}}, {'proxy': 500, 'backend': 500}),
}
EXPECTED = {'db_stopped': 'db_service_stopped', 'backend_stopped': 'backend_service_stopped',
            'proxy_stopped': 'proxy_service_stopped', 'db_frozen': 'db_process_frozen',
            'backend_db_network_failure': 'backend_db_network_failure'}


def make_targets(scenario):
    changes, _ = STATES[scenario]
    containers = {service: FakeContainer(service, **changes.get(service, {})) for service in ('proxy', 'backend', 'db')}
    CONTAINERS[:] = containers.values()
    return Targets(containers, {'backnet': NETWORK, 'frontnet': SimpleNamespace(id='frontnet-id')},
                   {'proxy': 1001, 'backend': 1002})


@pytest.fixture(autouse=True)
def tcp_helper(monkeypatch):
    """The pinned TCP helper, scripted: each fake source container says what it would see."""
    calls = []

    def connect(client, container_id, host, port):
        calls.append((container_id, host, port))
        return next(c for c in CONTAINERS if c.id == container_id).tcp.replace('unreachable', 'network_unreachable')
    monkeypatch.setattr(probekit, 'helper_connect', connect)
    return calls


CONTAINERS = []


@pytest.fixture
def http(monkeypatch):
    answers = {}

    def get(url, timeout):
        answer = answers[{1001: 'proxy', 1002: 'backend'}[int(url.split(':')[2].split('/')[0])]]
        if answer == 'timeout':
            raise requests.Timeout()
        if answer == 'refused':
            raise requests.ConnectionError()
        return SimpleNamespace(status_code=answer)
    monkeypatch.setattr(probes.requests, 'get', get)
    return answers


def test_catalogue_loads_and_every_probe_has_a_test_and_a_group():
    loaded = load_catalogues(CATALOGUE_DIR, research_mode=True)
    assert set(loaded.tests) == set(probes.PROBES)
    assert {'no_fault', 'other_unknown', *EXPECTED.values()} == set(loaded.initial_prior)
    groups = [loaded.test_metadata[t]['evidence_group'] for t in loaded.tests]
    assert len(set(groups)) == len(groups)
    assumptions = ' '.join(loaded.metadata['model']['assumptions'])
    assert 'uncalibrated' in assumptions  # the AGENTS.md rule for a probe without calibration


def test_descriptor_comes_from_the_vendored_compose_file():
    declared = yaml.safe_load((lab_module.UPSTREAM / 'compose.yaml').read_text())['services']
    assert set(FLASK_MYSQL.services) == set(declared) == {'proxy', 'backend', 'db'}
    assert FLASK_MYSQL.pipeline_text == 'proxy -> backend -> db'
    assert FLASK_MYSQL.resolve_service('MariaDB') == 'db' and FLASK_MYSQL.resolve_service('nginx') == 'proxy'


@pytest.mark.parametrize('scenario', sorted(STATES))
def test_probes_read_each_scenario_without_changing_anything(scenario, http):
    targets = make_targets(scenario)
    http.update(STATES[scenario][1])
    outcomes = {}
    for test_id, (_, probe) in probes.PROBES.items():
        try:
            outcomes[test_id] = probe(targets)
        except probes.ProbeUnavailable:
            outcomes[test_id] = None
    if scenario == 'healthy':
        loaded = load_catalogues(CATALOGUE_DIR, research_mode=True)
        assert outcomes == {t: loaded.test_metadata[t]['normal_outcome'] for t in loaded.tests}
    if scenario == 'db_frozen':
        assert outcomes['db_process_state'] == 'frozen' and outcomes['db_runtime_state'] == 'running'
    if scenario == 'db_stopped':
        assert outcomes['db_process_state'] is None  # cannot exec into a stopped container: no evidence
    # Probes only read: exec calls are the two read-only helpers.
    for container in targets.containers.values():
        for command in container.exec_calls:
            assert command[:2] == ['cat', '/proc/1/status'] or command[:2] == ['python3', '-c']


@pytest.mark.parametrize('scenario', sorted(EXPECTED))
def test_exhaustive_investigation_names_each_injected_fault(scenario, http):
    http.update(STATES[scenario][1])
    payload = run_app_investigation(make_targets(scenario), exhaustive=True)
    assert payload['decision'] == 'DIAGNOSED' and payload['diagnosed_hypothesis'] == EXPECTED[scenario]


def test_healthy_lab_is_reported_healthy(http):
    http.update(STATES['healthy'][1])
    payload = run_app_investigation(make_targets('healthy'))
    assert payload['decision'] == 'HEALTHY' and payload['leader']['hypothesis'] == 'no_fault'


def test_agent_check_turns_a_silent_frozen_db_into_a_diagnosis(http, monkeypatch):
    http.update(STATES['db_frozen'][1])
    # The frozen db still passes its health check for a while: the first round can stop HEALTHY.
    payload = run_app_investigation(make_targets('db_frozen'), agent_check=True)
    check = payload['agent_check']
    if payload['decision'] == 'HEALTHY':
        assert check['ran'] and 'db_process_state' in check['probes']
        assert check['diagnosed_hypothesis'] == 'db_process_frozen'
        assert not set(check['probes']) & {o['test_id'] for o in payload['observations']}
    else:
        assert check == {'ran': False, 'reason': 'first round was not HEALTHY'}


def test_an_unavailable_probe_is_an_acquisition_failure_not_evidence():
    loaded = load_catalogues(CATALOGUE_DIR, research_mode=True)
    targets = make_targets('db_stopped')
    adapter = FlaskMysqlAdapter(loaded, targets, ['db_process_state'])
    [binding] = adapter.bindings()
    assert adapter.check_capability(binding).eligible
    evidence = adapter.execute(binding, deadline_seconds=5)
    assert evidence.observation.execution_status == ExecutionStatus.UNAVAILABLE
    assert evidence.observation.observed_outcome is None and evidence.measurement_id is None
    assert 'not running' in evidence.metadata['reason']


def test_lab_refuses_foreign_containers_and_unrequested_faults(tmp_path):
    manifest = tmp_path / 'manifest.json'
    foreign = FakeContainer('db')
    foreign.labels['com.docker.compose.project'] = 'someone-else'
    client = SimpleNamespace(containers=SimpleNamespace(get=lambda _id: foreign),
                             networks=SimpleNamespace(get=lambda _id: SimpleNamespace(id='n', attrs={'Labels': {}})))
    manifest.write_text('{"project": "%s", "containers": {"backend": "a", "db": "b", "proxy": "c"}, '
                        '"networks": {"backnet": "n", "frontnet": "m"}}' % PROJECT)
    lab = FlaskMysqlLab(client, manifest)
    with pytest.raises(OwnershipError):
        lab.targets()
    with pytest.raises(PermissionError):
        lab.inject('db_stopped')
    with pytest.raises(OwnershipError):
        lab.inject('db_stopped', allow_fault_injection=True)
    assert set(SCENARIOS) == {'healthy', *EXPECTED}


def test_core_stays_free_of_this_application():
    import backend.core.orchestrator as orchestrator
    assert 'flask' not in open(orchestrator.__file__).read().lower()
    from lab.apps import base
    assert base.run_live_investigation is orchestrator.run_live_investigation  # the unchanged Core loop
