"""Offline checks for the evidence-layer tools against a mocked, manifest-owned lab."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from lab.apps import voting_app as voting_app_module
from backend.tools import evidence, lab_access, registry
from backend.tools.redaction import MASK, redact

NETWORKS = {'redis-tier': 'n' * 64, 'db-tier': 'm' * 64, 'ui-tier': 'u' * 64}
FORBIDDEN = ('start', 'stop', 'restart', 'kill', 'exec_run', 'remove', 'pause', 'disconnect', 'connect')


def container_attrs(service, networks, ports, status='running', **extra):
    return {
        'State': {'Status': status, 'Running': status == 'running', 'ExitCode': extra.get('exit_code', 0),
                  'OOMKilled': extra.get('oom', False), 'Error': '', 'StartedAt': 's', 'FinishedAt': 'f',
                  'Health': extra.get('health', {})},
        'RestartCount': extra.get('restarts', 0),
        'Config': {'Image': f'{service}:pinned', 'Env': ['POSTGRES_PASSWORD=supersecret'],
                   'Cmd': extra.get('cmd', [service]), 'Entrypoint': None,
                   'ExposedPorts': {f'{port}/tcp': {} for port in ports}},
        'NetworkSettings': {'Networks': {
            f'proj_{role}': {'NetworkID': NETWORKS[role], 'IPAddress': ip} for role, ip in networks.items()}},
    }


SERVICES = {
    'redis': container_attrs('redis', {'redis-tier': '172.19.0.2'}, [6379], health={'Status': 'healthy'}),
    'worker': container_attrs('worker', {'redis-tier': '172.19.0.3', 'db-tier': '172.18.0.3'}, []),
    'db': container_attrs('db', {'db-tier': '172.18.0.2'}, [5432], cmd=['postgres'], health={
        'Status': 'unhealthy', 'FailingStreak': 3,
        'Log': [{'Start': f't{n}', 'ExitCode': 1, 'Output': f'check {n} password=hunter2'} for n in range(5)]}),
    'vote': container_attrs('vote', {'redis-tier': '172.19.0.4', 'ui-tier': '172.20.0.2'}, [80]),
    'result': container_attrs('result', {'db-tier': '172.18.0.4', 'ui-tier': '172.20.0.3'}, [80]),
}
IDS = {service: f'{index}' * 64 for index, service in enumerate(SERVICES, start=1)}


@pytest.fixture
def lab_env(tmp_path, monkeypatch):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{}')
    monkeypatch.setattr(voting_app_module, 'MANIFEST_PATH', manifest)
    client = MagicMock()
    opened = []
    monkeypatch.setattr(voting_app_module.docker, 'from_env', lambda **kwargs: opened.append(1) or client)
    containers = {service: MagicMock(id=IDS[service], status=attrs['State']['Status'], attrs=attrs)
                  for service, attrs in SERVICES.items()}
    for service, container in containers.items():
        container.name = f'lab-{service}-1'
    lab = MagicMock()
    lab.manifest = {'services': IDS, 'networks': NETWORKS}
    lab.owned_container.side_effect = containers.__getitem__
    lab.owned_network.side_effect = lambda role: SimpleNamespace(id=NETWORKS[role])
    lab.service_url.side_effect = lambda service: f'http://127.0.0.1:{8080 if service == "vote" else 8081}'
    monkeypatch.setattr(voting_app_module, 'VotingAppLab', lambda *args: lab)
    client.containers.get.side_effect = lambda identifier: next(
        c for c in containers.values() if c.id == identifier)
    yield client, lab, containers
    for container in containers.values():
        called = {call[0].split('.')[0] for call in container.method_calls}
        assert not called & set(FORBIDDEN), called
    assert client.close.call_count == len(opened)


def test_list_services_reports_topology(lab_env):
    result = registry.dispatch('list_services', {})
    assert result.ok, result.error
    services = result.data['services']
    assert set(services) == set(SERVICES)
    assert services['worker']['networks'] == {'redis-tier': '172.19.0.3', 'db-tier': '172.18.0.3'}
    assert services['redis']['exposed_ports'] == [6379] and services['redis']['health'] == 'healthy'
    assert services['vote']['url'] == 'http://127.0.0.1:8080' and services['redis']['url'] is None
    assert result.data['networks'] == sorted(NETWORKS)


def test_inspect_service_never_returns_environment_and_redacts(lab_env):
    result = registry.dispatch('inspect_service', {'service': 'db'})
    assert result.ok, result.error
    text = str(result.data)
    assert 'supersecret' not in text and 'POSTGRES_PASSWORD' not in text and 'Env' not in text
    assert 'hunter2' not in text
    assert [entry['start'] for entry in result.data['health_log']] == ['t2', 't3', 't4']
    assert result.data['health_log'][0]['output'] == f'check 2 password={MASK}'
    assert result.data['health'] == 'unhealthy' and result.data['failing_streak'] == 3
    assert result.data['command'] == 'postgres'
    assert result.warnings == ['3 credential-like value(s) redacted.']


def test_inspect_rejects_unknown_service(lab_env):
    result = registry.dispatch('inspect_service', {'service': 'netdata'})
    assert not result.ok and result.error.startswith('Invalid arguments')


def set_logs(containers, service, stdout, stderr=''):
    containers[service].logs.side_effect = lambda **kwargs: (stdout if kwargs['stdout'] else stderr).encode()


def test_get_logs_merges_filters_and_redacts(lab_env):
    _, _, containers = lab_env
    set_logs(containers, 'worker',
             '2026-01-01T00:00:02Z Found redis at 172.19.0.2\n2026-01-01T00:00:04Z Processing vote\n',
             '2026-01-01T00:00:01Z Connecting to redis\n'
             '2026-01-01T00:00:03Z Error: redis://user:s3cret@redis:6379 unreachable\n')
    result = registry.dispatch('get_logs', {'service': 'worker'})
    assert result.ok, result.error
    assert [line['ts'][-3:-1] for line in result.data['lines']] == ['01', '02', '03', '04']
    assert result.data['lines'][0]['stream'] == 'stderr'
    assert 's3cret' not in str(result.data) and result.warnings == ['1 credential-like value(s) redacted.']
    filtered = registry.dispatch('get_logs', {'service': 'worker', 'contains': 'REDIS', 'stream': 'stderr'})
    assert [line['text'] for line in filtered.data['lines']] == [
        'Connecting to redis', f'Error: redis://user:{MASK}@redis:6379 unreachable']
    assert containers['worker'].logs.call_args.kwargs['tail'] == evidence.MAX_FILTER_SCAN


def test_get_logs_truncates_to_newest_within_budget(lab_env):
    _, _, containers = lab_env
    lines = ''.join(f'2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z {"x" * 3000} line{n}\n' for n in range(20))
    set_logs(containers, 'db', lines)
    result = registry.dispatch('get_logs', {'service': 'db', 'tail': 20})
    assert result.ok and result.data['truncated'] is True
    assert result.data['matched_lines'] == 20 and 0 < result.data['returned_lines'] < 20
    assert all(len(line['text']) <= evidence.MAX_LINE_CHARS for line in result.data['lines'])
    assert sum(len(line['text']) for line in result.data['lines']) <= evidence.MAX_LOG_CHARS
    assert result.data['lines'][-1]['ts'].endswith('00:19Z')
    assert any('Output limited' in warning for warning in result.warnings)


@pytest.mark.parametrize('arguments', [
    {'service': 'worker', 'tail': 0}, {'service': 'worker', 'tail': 501},
    {'service': 'worker', 'since_seconds': 86_401}, {'service': 'worker', 'contains': 'x' * 201},
    {'service': 'worker', 'contains': ''}, {'service': 'worker', 'stream': 'all'}, {'service': 'other'},
])
def test_get_logs_bounds(arguments, lab_env):
    result = registry.dispatch('get_logs', arguments)
    assert not result.ok and result.error.startswith('Invalid arguments')


def raw_event(kind, action, actor, time=1_700_000_000, **attributes):
    return {'Type': kind, 'Action': action, 'Actor': {'ID': actor, 'Attributes': attributes}, 'time': time}


def test_get_recent_events_keeps_owned_containers_and_networks(lab_env):
    client, _, _ = lab_env
    client.events.return_value = [
        raw_event('container', 'die', IDS['redis'], exitCode='0'),
        raw_event('container', 'die', 'f' * 64),
        raw_event('network', 'disconnect', NETWORKS['redis-tier'], container=IDS['worker']),
        raw_event('network', 'disconnect', NETWORKS['redis-tier'], container='f' * 64),
        raw_event('network', 'disconnect', 'e' * 64, container=IDS['worker']),
        raw_event('container', 'start', IDS['redis'], time=1_700_000_005),
    ]
    result = registry.dispatch('get_recent_events', {})
    assert result.ok, result.error
    assert [(e['service'], e['action'], e['network']) for e in result.data['events']] == [
        ('redis', 'die', None), ('worker', 'disconnect', 'redis-tier'), ('redis', 'start', None)]
    assert result.data['events'][0]['exit_code'] == '0'
    assert client.events.call_args.kwargs['filters'] == evidence.EVENT_FILTERS
    only_worker = registry.dispatch('get_recent_events', {'service': 'worker'})
    assert [e['action'] for e in only_worker.data['events']] == ['disconnect']
    limited = registry.dispatch('get_recent_events', {'limit': 1})
    assert [e['action'] for e in limited.data['events']] == ['start']
    assert limited.warnings == ['Showing the newest 1 of 3 events.']


@pytest.fixture
def probe(monkeypatch):
    calls = []

    def fake_probe(collector, target, config):
        calls.append((target, config))
        return {'status': 'completed', 'data': {'outcome': 'connected'}, 'observed_at': 'now'}
    monkeypatch.setattr(evidence, 'run_worker_probe', fake_probe)
    monkeypatch.setattr(evidence, 'helper_image', lambda client: ('sha256:' + 'h' * 64, None))
    return calls


def test_connectivity_probes_shared_network(lab_env, probe):
    result = registry.dispatch('test_connectivity', {'from_service': 'worker', 'to_service': 'db', 'port': 5432})
    assert result.ok, result.error
    assert result.data['outcome'] == 'connected' and result.data['evidence_only'] is True
    assert result.data['shared_networks'] == ['db-tier'] and result.data['destination_ip'] == '172.18.0.2'
    target, config = probe[0]
    assert target == {'container_id': IDS['worker']}
    assert config['redis_host'] == '172.18.0.2' and config['redis_port'] == 5432


def test_connectivity_without_shared_network_does_not_probe(lab_env, probe):
    result = registry.dispatch('test_connectivity', {'from_service': 'vote', 'to_service': 'db', 'port': 5432})
    assert result.ok and result.data['outcome'] == 'no_shared_network' and result.data['probed'] is False
    assert probe == []


def test_connectivity_rejects_unexposed_port_and_same_service(lab_env, probe):
    unexposed = registry.dispatch('test_connectivity', {'from_service': 'worker', 'to_service': 'redis', 'port': 22})
    assert not unexposed.ok and 'does not expose TCP port 22' in unexposed.error
    same = registry.dispatch('test_connectivity', {'from_service': 'redis', 'to_service': 'redis', 'port': 6379})
    assert not same.ok and same.error.startswith('Invalid arguments')
    assert probe == []


def test_connectivity_source_not_running_and_missing_helper(lab_env, probe, monkeypatch):
    _, _, containers = lab_env
    monkeypatch.setitem(containers['worker'].attrs['State'], 'Status', 'exited')
    stopped = registry.dispatch('test_connectivity', {'from_service': 'worker', 'to_service': 'redis', 'port': 6379})
    assert stopped.ok and stopped.data['outcome'] == 'source_not_running'
    monkeypatch.setitem(containers['worker'].attrs['State'], 'Status', 'running')
    monkeypatch.setattr(evidence, 'helper_image', lambda client: (None, 'TCP helper image is not built.'))
    missing = registry.dispatch('test_connectivity', {'from_service': 'worker', 'to_service': 'redis', 'port': 6379})
    assert not missing.ok and 'TCP helper image is not built.' in missing.error
    assert probe == []


@pytest.mark.parametrize('text,secret', [
    ('POSTGRES_PASSWORD=postgres', 'postgres'),
    ('connecting to postgres://app:s3cret@db:5432/votes', 's3cret'),
    ('Authorization: Bearer abcdefghijklmnop', 'abcdefghijklmnop'),
    ('{"api_key": "sk-12345678"}', 'sk-12345678'),
    ('redis-server --requirepass hunter2', 'hunter2'),
    ('client_secret: xyz789', 'xyz789'),
])
def test_redaction_masks_credentials(text, secret):
    masked, count = redact(text)
    assert secret not in masked.replace(MASK, '') and count >= 1


@pytest.mark.parametrize('text', [
    'Connected to db', 'Processing vote for a by 7d3f', 'token expired after 30s', 'No password provided',
    '/var/run/postgresql:5432 - accepting connections',
])
def test_redaction_leaves_prose_alone(text):
    assert redact(text) == (text, 0)


def test_explain_path_uses_metadata_without_probing(lab_env):
    result = registry.dispatch('explain_path', {'from_service': 'worker', 'to_service': 'redis', 'port': 6379})
    assert result.ok, result.error
    data = result.data
    assert data['shared_networks'] == ['redis-tier']
    assert data['to_exposed_ports'] == [6379]
    assert data['port_exposed'] is True and data['reachable'] is True
    assert data['from_networks'] == {'redis-tier': '172.19.0.3', 'db-tier': '172.18.0.3'}


def test_explain_path_reports_no_shared_network(lab_env):
    result = registry.dispatch('explain_path', {'from_service': 'db', 'to_service': 'vote'})
    assert result.ok, result.error
    assert result.data['shared_networks'] == []
    assert result.data['reachable'] is False


def test_get_config_diff_flags_an_overridden_endpoint_without_values(lab_env, tmp_path, monkeypatch):
    client, lab, containers = lab_env
    compose = tmp_path / 'compose.yaml'
    compose.write_text('services:\n  worker:\n    networks: [redis-tier, db-tier]\n')
    monkeypatch.setattr(evidence, 'COMPOSE_PATH', compose)
    containers['worker'].attrs['Config']['Env'] = ['REDIS_HOST=wrong-host', 'POSTGRES_PASSWORD=supersecret']
    containers['worker'].attrs['Config']['Cmd'] = ['worker', '--verbose']
    client.images.get.return_value.attrs = {'Config': {
        'Env': ['REDIS_HOST=redis', 'POSTGRES_PASSWORD=supersecret'],
        'Cmd': ['worker'], 'Entrypoint': None}}
    result = registry.dispatch('get_config_diff', {'service': 'worker'})
    assert result.ok, result.error
    record = result.data['services']['worker']
    assert record['env_overridden'] == ['REDIS_HOST']
    assert record['env_added'] == [] and record['env_removed'] == []
    assert record['env_unexpected'] == ['REDIS_HOST']
    assert record['command_overridden'] is True and record['command_drift'] is True
    assert record['networks_match'] is True
    assert result.data['drift'] is True
    assert 'wrong-host' not in str(result.data) and 'supersecret' not in str(result.data)


def test_get_config_diff_treats_declared_config_as_expected(lab_env, tmp_path, monkeypatch):
    client, lab, containers = lab_env
    compose = tmp_path / 'compose.yaml'
    compose.write_text('services:\n  redis:\n    networks: [redis-tier]\n'
                       '    command: [redis-server, --save, ""]\n'
                       '    environment:\n      REDIS_PASSWORD: x\n')
    monkeypatch.setattr(evidence, 'COMPOSE_PATH', compose)
    containers['redis'].attrs['Config']['Cmd'] = ['redis-server', '--save', '']
    containers['redis'].attrs['Config']['Env'] = ['REDIS_PASSWORD=x']
    client.images.get.return_value.attrs = {'Config': {'Env': ['REDIS_PASSWORD=y'],
                                                       'Cmd': ['redis-server'], 'Entrypoint': None}}
    result = registry.dispatch('get_config_diff', {'service': 'redis'})
    assert result.ok, result.error
    record = result.data['services']['redis']
    assert record['command_overridden'] is True and record['command_drift'] is False
    assert record['env_overridden'] == ['REDIS_PASSWORD'] and record['env_unexpected'] == []
    assert result.data['drift'] is False


def test_events_before_the_current_run_are_marked(lab_env):
    client, _, containers = lab_env
    containers['redis'].attrs['State']['StartedAt'] = '2023-11-14T22:13:25.123456789Z'  # epoch 1_700_000_005
    client.events.return_value = [
        raw_event('container', 'die', IDS['redis'], exitCode='137'),
        raw_event('container', 'start', IDS['redis'], time=1_700_000_005),
        raw_event('network', 'disconnect', NETWORKS['redis-tier'], container=IDS['worker']),
    ]
    result = registry.dispatch('get_recent_events', {})
    assert result.ok, result.error
    marks = [(e['service'], e['action'], e['before_current_start']) for e in result.data['events']]
    # The die happened before redis's current run began; the worker's StartedAt is not a time.
    assert marks == [('redis', 'die', True), ('redis', 'start', False), ('worker', 'disconnect', None)]
    assert all(isinstance(e['age_seconds'], int) for e in result.data['events'])
    assert 'before_current_start' in result.data['note']
