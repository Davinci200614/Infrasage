"""Mocked checks for the extended Voting App probes: one measurement, no lab mutation."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from lab import voting_app_probes as probes
from lab.voting_app_probes import EXTENDED_PROBES, ProbeContext, classify_log_lines, execute_probe

IDS = {'redis': '1' * 64, 'worker': '2' * 64, 'db': '3' * 64, 'vote': '4' * 64, 'result': '5' * 64}
NETWORKS = {'redis-tier': 'r' * 64, 'db-tier': 'd' * 64}
FORBIDDEN = ('start', 'stop', 'restart', 'kill', 'remove', 'pause', 'disconnect', 'connect')


class FakeContainer:
    def __init__(self, service, status='running', exit_code=0, oom=False, networks=None, logs=b''):
        self.id = IDS[service]
        self.name = f'lab-{service}-1'
        self.status = status
        self.exit_code = exit_code
        self.oom = oom
        self.networks = list(NETWORKS) if networks is None else networks
        self.log_bytes = logs
        self.calls = []
        self.exec_reply = SimpleNamespace(exit_code=0, output=b'accepting connections')

    @property
    def attrs(self):
        return {'Id': self.id, 'Name': '/' + self.name,
                'State': {'Status': self.status, 'Running': self.status == 'running', 'ExitCode': self.exit_code,
                          'OOMKilled': self.oom, 'StartedAt': 't0', 'FinishedAt': 't1'},
                'Config': {'Image': 'img'},
                'NetworkSettings': {'Networks': {role: {'NetworkID': NETWORKS[role]} for role in self.networks}}}

    def exec_run(self, command, **kwargs):
        self.calls.append(('exec_run', command))
        return self.exec_reply

    def logs(self, **kwargs):
        self.calls.append(('logs', kwargs))
        return self.log_bytes

    def __getattr__(self, name):
        if name in FORBIDDEN:
            raise AssertionError(f'probe called forbidden {name}')
        raise AttributeError(name)


class FakeCollector:
    def __init__(self, containers):
        self.containers = containers
        self.client = MagicMock()
        self.client.api.timeout = 60
        self.client.containers.get.side_effect = lambda identifier: next(
            c for c in containers.values() if c.id == identifier)
        self.client.info.return_value = {'DockerRootDir': '/'}

    def inspect_runtime(self, *, container_id=None, container_name=None):
        container = self.client.containers.get(container_id)
        return {'source': 'docker', 'status': 'completed',
                'target': {'container_id': container.id, 'container_name': container.name},
                'data': {'id': container.id, 'name': container.name, 'status': container.status,
                         'exit_code': container.exit_code, 'started_at': 't0'}}


@pytest.fixture
def lab():
    containers = {service: FakeContainer(service) for service in IDS}
    context = ProbeContext(dict(IDS), dict(NETWORKS), {'redis': ('172.19.0.2', 6379), 'db': ('172.18.0.2', 5432)},
                           {'vote': 'http://127.0.0.1:8080', 'result': 'http://127.0.0.1:8081'},
                           'sha256:' + 'h' * 64)
    return containers, FakeCollector(containers), context


def run(test_id, collector, context, budget=10.0):
    import time
    return execute_probe(test_id, collector, context, time.monotonic() + budget)


def outcome(record):
    assert record['status'] == 'completed', record
    assert record['target']['container_id'] == IDS[EXTENDED_PROBES[record['test_id']].service]
    assert record['target_identifier'] == 'docker:' + record['target']['container_id']
    assert record['observed_at']
    return record['data']['outcome']


@pytest.mark.parametrize('status,expected', [('running', 'running'), ('exited', 'stopped'),
                                             ('restarting', 'restarting')])
def test_postgres_runtime_state(lab, status, expected):
    containers, collector, context = lab
    containers['db'].status = status
    assert outcome(run('postgres_runtime_state', collector, context)) == expected


@pytest.mark.parametrize('code,expected', [(0, 'healthy'), (1, 'degraded'), (2, 'unreachable')])
def test_pg_isready_exit_codes(lab, code, expected):
    containers, collector, context = lab
    containers['db'].exec_reply = SimpleNamespace(exit_code=code, output=b'')
    assert outcome(run('postgres_service_health', collector, context)) == expected
    assert containers['db'].calls[0] == ('exec_run', probes.PG_ISREADY)


def test_pg_isready_requires_running_db_and_known_exit_code(lab):
    containers, collector, context = lab
    containers['db'].exec_reply = SimpleNamespace(exit_code=3, output=b'')
    assert run('postgres_service_health', collector, context)['status'] == 'failed'
    containers['db'].status = 'exited'
    record = run('postgres_service_health', collector, context)
    assert record['status'] == 'unavailable' and 'outcome' not in (record['data'] or {})


@pytest.mark.parametrize('networks,expected', [
    (['redis-tier', 'db-tier'], 'attached'), (['db-tier'], 'redis_tier_detached'), (['redis-tier'], 'db_tier_detached'),
])
def test_worker_network_attachment_survives_exit(lab, networks, expected):
    containers, collector, context = lab
    containers['worker'].networks = networks
    containers['worker'].status = 'exited'
    assert outcome(run('worker_network_attachment', collector, context)) == expected


@pytest.mark.parametrize('status,code,oom,expected', [
    ('running', 0, False, 'running'), ('exited', 0, False, 'clean_stop'), ('exited', 143, False, 'clean_stop'),
    ('exited', 1, False, 'crashed'), ('exited', 137, True, 'oom_killed'),
])
def test_worker_exit_reason(lab, status, code, oom, expected):
    containers, collector, context = lab
    worker = containers['worker']
    worker.status, worker.exit_code, worker.oom = status, code, oom
    assert outcome(run('worker_exit_reason', collector, context)) == expected


@pytest.mark.parametrize('lines,expected', [
    ([], 'none'), (['Processing vote for a'], 'none'),
    (['Redis connection lost: SocketFailure', 'Waiting for redis'], 'redis_error'),
    (['Npgsql.NpgsqlException: connection refused', 'Waiting for db'], 'postgres_error'),
    (['Unhandled exception. System.Foo'], 'other_error'),
    (['Redis error', 'db error', 'db timeout'], 'postgres_error'),
])
def test_log_classification(lines, expected):
    assert classify_log_lines(lines) == expected


def test_worker_error_signature_reads_bounded_logs(lab):
    containers, collector, context = lab
    containers['worker'].log_bytes = b'Connecting to redis\nRedis connection lost\n'
    record = run('worker_error_signature', collector, context)
    assert outcome(record) == 'redis_error'
    kwargs = containers['worker'].calls[0][1]
    assert kwargs['tail'] == probes.LOG_TAIL and kwargs['since'] > 0
    assert 'Redis connection lost' not in str(record)  # only classified counts leave the probe


def test_tcp_probes_use_the_helper_from_the_source_namespace(lab, monkeypatch):
    containers, collector, context = lab
    seen = []

    def fake_probe(collector_arg, target, config, *, deadline_at=None):
        seen.append((target, config['redis_host'], config['redis_port']))
        cid = target['container_id']
        return {'status': 'completed', 'target': {'container_id': cid, 'container_name': 'x'},
                'data': {'outcome': 'network_unreachable'}}
    monkeypatch.setattr(probes, 'run_worker_probe', fake_probe)
    assert outcome(run('worker_postgres_connectivity', collector, context)) == 'network_unreachable'
    assert outcome(run('vote_to_redis_connectivity', collector, context)) == 'network_unreachable'
    assert outcome(run('result_postgres_connectivity', collector, context)) == 'network_unreachable'
    assert seen == [({'container_id': IDS['worker']}, '172.18.0.2', 5432),
                    ({'container_id': IDS['vote']}, '172.19.0.2', 6379),
                    ({'container_id': IDS['result']}, '172.18.0.2', 5432)]


def test_tcp_probe_without_endpoint_is_unavailable(lab):
    containers, collector, context = lab
    context = ProbeContext(dict(IDS), dict(NETWORKS), {}, {}, None)
    record = run('worker_postgres_connectivity', collector, context)
    assert record['status'] == 'unavailable' and record['data'] is None


@pytest.mark.parametrize('response,expected', [
    (httpx.Response(200), 'healthy'), (httpx.Response(302), 'healthy'), (httpx.Response(502), 'error'),
    (httpx.ConnectError('refused'), 'unreachable'), (httpx.ReadTimeout('slow'), 'unreachable'),
    # Twin transfer test: with db stopped, the result service resets the connection mid-read.
    (httpx.ReadError('[Errno 104] Connection reset by peer'), 'unreachable'),
    (httpx.WriteError('broken pipe'), 'unreachable'),
    (httpx.RemoteProtocolError('server disconnected'), 'unreachable'),
])
def test_http_checks(lab, monkeypatch, response, expected):
    containers, collector, context = lab

    def fake_get(url, **kwargs):
        assert url == 'http://127.0.0.1:8080' and kwargs['follow_redirects'] is False
        if isinstance(response, Exception):
            raise response
        return response
    monkeypatch.setattr(probes.httpx, 'get', fake_get)
    assert outcome(run('vote_http_check', collector, context)) == expected


def test_stopped_frontend_without_url_is_unreachable(lab):
    containers, collector, context = lab
    containers['result'].status = 'exited'
    context = ProbeContext(dict(IDS), dict(NETWORKS), {}, {'vote': 'http://127.0.0.1:8080'}, None)
    assert outcome(run('result_http_check', collector, context)) == 'unreachable'


def test_non_loopback_urls_are_rejected():
    with pytest.raises(ValueError):
        ProbeContext(dict(IDS), urls={'vote': 'http://10.0.0.5:80'})
    with pytest.raises(ValueError):
        ProbeContext({'db': 'short'})


@pytest.mark.parametrize('test_id', ['host_cpu_pressure', 'host_memory_pressure', 'host_disk_pressure'])
def test_host_metrics(lab, test_id):
    containers, collector, context = lab
    record = run(test_id, collector, context)
    assert record['source'] == 'host'
    assert outcome(record) in ('normal', 'high', 'critical')


def test_host_thresholds(lab, monkeypatch):
    containers, collector, context = lab
    monkeypatch.setattr(probes.os, 'getloadavg', lambda: (8.0, 0, 0))
    monkeypatch.setattr(probes.os, 'cpu_count', lambda: 4)
    assert outcome(run('host_cpu_pressure', collector, context)) == 'critical'
    monkeypatch.setattr(probes.os, 'getloadavg', lambda: (3.6, 0, 0))
    assert outcome(run('host_cpu_pressure', collector, context)) == 'high'


def test_provider_errors_and_deadlines_are_data(lab):
    containers, collector, context = lab
    collector.client.containers.get.side_effect = RuntimeError('daemon gone')
    record = run('postgres_runtime_state', collector, context)
    assert record['status'] == 'failed' and 'daemon gone' in record['error']
    assert run('postgres_runtime_state', collector, context, budget=-1)['status'] == 'unavailable'
    assert run('not_a_probe', collector, context)['status'] == 'unavailable'
    assert collector.client.api.timeout == 60  # restored after every call


def test_catalogue_vocabularies_cover_probe_outcomes():
    from backend.diagnosis.catalogue_loader import load_catalogues
    loaded = load_catalogues(research_mode=True)
    expected = {
        'postgres_runtime_state': {'running', 'stopped', 'restarting'},
        'postgres_service_health': set(probes.PG_OUTCOMES.values()),
        'worker_postgres_connectivity': set(probes.TCP_EXTENDED),
        'vote_to_redis_connectivity': set(probes.TCP_EXTENDED),
        'result_postgres_connectivity': set(probes.TCP_EXTENDED),
        'worker_network_attachment': {'attached', 'redis_tier_detached', 'db_tier_detached'},
        'worker_process_state': {'running', 'frozen', 'stopped', 'restarting'},
        'worker_redis_endpoint': {'correct', 'incorrect'},
        'worker_exit_reason': {'running', 'clean_stop', 'crashed', 'oom_killed'},
        'worker_error_signature': {'none', 'redis_error', 'postgres_error', 'other_error'},
    }
    for test_id in EXTENDED_PROBES:
        assert test_id in loaded.tests
    for test_id, outcomes in expected.items():
        assert outcomes <= set(loaded.tests[test_id].outcomes), test_id
    groups = [loaded.test_metadata[test_id]['evidence_group'] for test_id in EXTENDED_PROBES]
    assert len(groups) == len(set(groups))


def test_worker_process_state_distinguishes_frozen_from_running(lab):
    containers, collector, context = lab
    containers['worker'].exec_reply = SimpleNamespace(
        exit_code=0, output=b'Name:\tdotnet\nState:\tT (stopped)\n')
    frozen = run('worker_process_state', collector, context)
    assert frozen['status'] == 'completed'
    assert frozen['data']['outcome'] == 'frozen'
    containers['worker'].exec_reply = SimpleNamespace(
        exit_code=0, output=b'Name:\tdotnet\nState:\tS (sleeping)\n')
    running = run('worker_process_state', collector, context)
    assert running['data']['outcome'] == 'running'


def test_worker_redis_endpoint_compares_the_resolved_address(lab):
    containers, collector, context = lab
    containers['worker'].exec_reply = SimpleNamespace(exit_code=0, output=b'172.19.0.2\tredis\n')
    assert outcome(run('worker_redis_endpoint', collector, context)) == 'correct'
    assert containers['worker'].calls[-1] == ('exec_run', ['getent', 'hosts', 'redis'])
    containers['worker'].exec_reply = SimpleNamespace(exit_code=0, output=b'10.255.255.1\tredis\n')
    assert outcome(run('worker_redis_endpoint', collector, context)) == 'incorrect'


def test_worker_redis_endpoint_keeps_a_failed_lookup_out_of_evidence(lab):
    containers, collector, context = lab
    containers['worker'].exec_reply = SimpleNamespace(exit_code=2, output=b'')
    record = run('worker_redis_endpoint', collector, context)
    assert record['status'] == 'failed' and 'exit 2' in record['error']
    empty = ProbeContext(dict(IDS), dict(NETWORKS), {}, {}, 'sha256:' + 'h' * 64)
    assert run('worker_redis_endpoint', collector, empty)['status'] == 'unavailable'


def test_worker_process_state_reports_stopped_without_exec(lab):
    containers, collector, context = lab
    containers['worker'].status = 'exited'
    result = run('worker_process_state', collector, context)
    assert result['data']['outcome'] == 'stopped'
    assert not any(call[0] == 'exec_run' for call in containers['worker'].calls)


def test_worker_process_state_keeps_a_failed_read_out_of_the_update(lab):
    containers, collector, context = lab
    containers['worker'].exec_reply = SimpleNamespace(exit_code=1, output=b'')
    result = run('worker_process_state', collector, context)
    assert result['status'] == 'failed' and result['data'] is None


def test_worker_process_state_is_a_live_probe():
    assert EXTENDED_PROBES['worker_process_state'].service == 'worker'
    assert 'worker_process_state' in probes.LIVE_PROBES


def test_http_request_errors_remain_acquisition_failures(lab, monkeypatch):
    containers, collector, context = lab

    def fake_get(url, **kwargs):
        raise httpx.UnsupportedProtocol('bad scheme')
    monkeypatch.setattr(probes.httpx, 'get', fake_get)
    record = run('vote_http_check', collector, context)
    assert record['status'] == 'failed' and record['data'] is None
