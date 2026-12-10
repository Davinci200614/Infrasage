"""Read-only probes for the flask-mysql lab. Each measures once and never changes lab state.

A probe returns its symbolic outcome, or raises ``ProbeUnavailable`` when it could not
measure (the container to exec into is not running, a port is unknown). An unavailable
probe is an acquisition failure: it never reaches the likelihood update.
"""
from __future__ import annotations

import socket
from typing import Any, Callable

import requests

HTTP_TIMEOUT = 3.0
TCP_TIMEOUT = 2.0
DB_PORT = 3306


class ProbeUnavailable(RuntimeError):
    pass


def _runtime(service: str) -> Callable:
    def probe(targets) -> str:
        container = targets.containers[service]
        container.reload()
        return 'running' if container.status == 'running' else 'stopped'
    return probe


def db_service_health(targets) -> str:
    container = targets.containers['db']
    container.reload()
    if container.status != 'running':
        return 'unavailable'
    status = (container.attrs.get('State', {}).get('Health') or {}).get('Status')
    return {'healthy': 'healthy', 'unhealthy': 'unhealthy'}.get(status, 'unavailable')


def db_process_state(targets) -> str:
    container = targets.containers['db']
    container.reload()
    if container.status != 'running':
        raise ProbeUnavailable('db is not running, so its process state cannot be read')
    result = container.exec_run(['cat', '/proc/1/status'])
    if result.exit_code != 0:
        raise ProbeUnavailable(f'reading /proc/1/status failed with exit code {result.exit_code}')
    for line in result.output.decode(errors='replace').splitlines():
        if line.startswith('State:'):
            return 'frozen' if line.split()[1] in ('T', 't') else 'running'
    raise ProbeUnavailable('/proc/1/status has no State line')


def _http(service: str) -> Callable:
    def probe(targets) -> str:
        port = targets.ports.get(service)
        if port is None:
            raise ProbeUnavailable(f'{service} has no known loopback port')
        try:
            response = requests.get(f'http://127.0.0.1:{port}/', timeout=HTTP_TIMEOUT)
        except requests.Timeout:
            return 'timeout'
        except requests.ConnectionError:
            return 'unreachable'
        return 'ok' if response.status_code < 400 else 'server_error'
    return probe


# Runs inside the backend container, so it sees the backend's own DNS and networks.
_CONNECT = (
    'import socket,sys\n'
    'try:\n'
    ' address=socket.getaddrinfo("db",%d,type=socket.SOCK_STREAM)[0][4]\n'
    'except OSError:\n'
    ' print("dns_error");sys.exit(0)\n'
    's=socket.socket();s.settimeout(%s)\n'
    'try:\n'
    ' s.connect(address);print("connected")\n'
    'except socket.timeout:\n'
    ' print("timeout")\n'
    'except ConnectionRefusedError:\n'
    ' print("refused")\n'
    'except OSError:\n'
    ' print("unreachable")\n'
) % (DB_PORT, TCP_TIMEOUT)


def backend_db_connectivity(targets) -> str:
    container = targets.containers['backend']
    container.reload()
    if container.status != 'running':
        raise ProbeUnavailable('backend is not running, so its connection to db cannot be tested')
    result = container.exec_run(['python3', '-c', _CONNECT])
    outcome = result.output.decode(errors='replace').strip()
    if result.exit_code != 0 or outcome not in ('connected', 'refused', 'timeout', 'dns_error', 'unreachable'):
        raise ProbeUnavailable(f'connectivity helper failed: {outcome[:120]!r}')
    return outcome


def backend_network_attachment(targets) -> str:
    container = targets.containers['backend']
    container.reload()
    attached = container.attrs.get('NetworkSettings', {}).get('Networks') or {}
    backnet = targets.networks['backnet'].id
    return 'attached' if any(net.get('NetworkID') == backnet for net in attached.values()) else 'detached'


# test id -> (service the probe is about, probe function)
PROBES: dict[str, tuple[str, Callable[[Any], str]]] = {
    'proxy_runtime_state': ('proxy', _runtime('proxy')),
    'backend_runtime_state': ('backend', _runtime('backend')),
    'db_runtime_state': ('db', _runtime('db')),
    'db_service_health': ('db', db_service_health),
    'db_process_state': ('db', db_process_state),
    'proxy_http_check': ('proxy', _http('proxy')),
    'backend_http_check': ('backend', _http('backend')),
    'backend_db_connectivity': ('backend', backend_db_connectivity),
    'backend_network_attachment': ('backend', backend_network_attachment),
}
LIVE_PROBES = {test_id: service for test_id, (service, _) in PROBES.items()}
