import errno
import socket
from unittest.mock import MagicMock

import pytest

from backend.collectors import tcp_probe_helper as helper


CONFIG = {'redis_host': 'redis', 'redis_port': 6379, 'request_id': 'request',
          'worker_id': 'worker', 'connection_timeout': .5}
ADDRESS = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('172.20.0.3', 6379))


@pytest.fixture
def conn(monkeypatch):
    connection = MagicMock()
    connection.__enter__.return_value = connection
    monkeypatch.setattr(helper.socket, 'getaddrinfo', lambda *args, **kwargs: [ADDRESS])
    monkeypatch.setattr(helper.socket, 'socket', lambda *args: connection)
    return connection


@pytest.mark.parametrize('error,outcome', [
    (None, 'connected'),
    (ConnectionRefusedError(), 'refused'),
    (OSError(errno.ECONNREFUSED, 'refused'), 'refused'),
    (TimeoutError(), 'timeout'),
    (socket.timeout(), 'timeout'),
    (OSError(errno.ETIMEDOUT, 'timed out'), 'timeout'),
    (OSError(errno.ENETUNREACH, 'no network route'), 'network_unreachable'),
    (OSError(errno.EHOSTUNREACH, 'no host route'), 'network_unreachable'),
])
def test_tcp_socket_outcomes(conn, error, outcome):
    conn.connect.side_effect = error
    result = helper.run_probe(CONFIG)
    assert result['status'] == 'completed'
    assert result['outcome'] == outcome
    assert 'error' not in result


@pytest.mark.parametrize('error,status,outcome', [
    (socket.gaierror('no name'), 'completed', 'dns_error'),
    (helper.ProbeDeadline(), 'failed', None),
])
def test_dns_outcome_is_distinct_from_overall_deadline(monkeypatch, error, status, outcome):
    def resolve(*args, **kwargs):
        raise error

    monkeypatch.setattr(helper.socket, 'getaddrinfo', resolve)
    result = helper.run_probe(CONFIG)
    assert result['status'] == status
    assert result.get('outcome') == outcome


def test_unknown_socket_error_is_execution_failure(conn):
    conn.connect.side_effect = OSError(errno.EACCES, 'blocked')
    result = helper.run_probe(CONFIG)
    assert result['status'] == 'failed'
    assert 'outcome' not in result


@pytest.mark.parametrize('first,second,outcome', [
    (OSError(errno.ENETUNREACH, 'no IPv6 route'), None, 'connected'),
    (TimeoutError(), ConnectionRefusedError(), 'refused'),
    (ConnectionRefusedError(), TimeoutError(), 'refused'),
])
def test_multi_address_probe_retains_most_informative_result(monkeypatch, conn, first, second, outcome):
    ipv6 = (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('::1', 6379, 0, 0))
    monkeypatch.setattr(helper.socket, 'getaddrinfo', lambda *args, **kwargs: [ipv6, ADDRESS])
    conn.connect.side_effect = [first, second]
    result = helper.run_probe(CONFIG)
    assert result['status'] == 'completed'
    assert result['outcome'] == outcome
    assert conn.connect.call_count == 2
