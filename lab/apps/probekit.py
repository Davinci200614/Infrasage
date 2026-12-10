"""Reusable read-only probes for any Docker Compose application.

Each factory returns ``probe(targets) -> outcome`` for one service or one dependency edge.
A probe measures once and never changes lab state. It raises ``ProbeUnavailable`` when it
could not measure (the container to look into is not running, a port is unknown); an
unavailable probe is an acquisition failure and never reaches the likelihood update.

``Targets`` carries the ownership-checked identities an app's lab resolved.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import requests

HTTP_TIMEOUT = 3.0
TCP_TIMEOUT = 2.0
TCP_DEADLINE = 10.0  # the helper's maximum (tcp_probe.valid_probe_config); start-up can take seconds
# The TCP helper's socket outcomes, mapped to the generic catalogue outcomes.
TCP_OUTCOMES = {'connected': 'connected', 'refused': 'refused', 'timeout': 'timeout',
                'dns_error': 'dns_error', 'network_unreachable': 'unreachable'}

Probe = Callable[[Any], str]


class ProbeUnavailable(RuntimeError):
    pass


@dataclass
class Targets:
    """Resolved, ownership-checked identities for the probes."""
    containers: dict[str, Any]
    networks: dict[str, Any]
    ports: dict[str, int | None]
    client: Any = None
    # container TCP port each service listens on, for dependency-edge checks
    service_ports: dict[str, int] = field(default_factory=dict)


def _fresh(targets, service):
    container = targets.containers[service]
    container.reload()
    return container


def runtime(service: str) -> Probe:
    def probe(targets) -> str:
        return 'running' if _fresh(targets, service).status == 'running' else 'stopped'
    return probe


def health(service: str) -> Probe:
    """The declared health check's verdict; a stopped container reports unavailable."""
    def probe(targets) -> str:
        container = _fresh(targets, service)
        if container.status != 'running':
            return 'unavailable'
        status = (container.attrs.get('State', {}).get('Health') or {}).get('Status')
        return {'healthy': 'healthy', 'unhealthy': 'unhealthy'}.get(status, 'unavailable')
    return probe


def process_state(service: str) -> Probe:
    """PID 1's scheduler state from /proc: a SIGSTOPped process reads frozen."""
    def probe(targets) -> str:
        container = _fresh(targets, service)
        if container.status != 'running':
            raise ProbeUnavailable(f'{service} is not running, so its process state cannot be read')
        result = container.exec_run(['cat', '/proc/1/status'])
        if result.exit_code != 0:
            raise ProbeUnavailable(f'reading /proc/1/status failed with exit code {result.exit_code}')
        for line in result.output.decode(errors='replace').splitlines():
            if line.startswith('State:'):
                return 'frozen' if line.split()[1] in ('T', 't') else 'running'
        raise ProbeUnavailable('/proc/1/status has no State line')
    return probe


def http(service: str) -> Probe:
    """GET / on the service's loopback-published port."""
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


def network_attachment(service: str, role: str) -> Probe:
    def probe(targets) -> str:
        attached = _fresh(targets, service).attrs.get('NetworkSettings', {}).get('Networks') or {}
        network = targets.networks[role].id
        return 'attached' if any(entry.get('NetworkID') == network for entry in attached.values()) else 'detached'
    return probe


def _ips(container, networks) -> dict[str, str]:
    attached = (container.attrs.get('NetworkSettings') or {}).get('Networks') or {}
    by_id = {network.id: role for role, network in networks.items()}
    return {by_id[entry['NetworkID']]: entry.get('IPAddress')
            for entry in attached.values()
            if isinstance(entry, dict) and entry.get('NetworkID') in by_id and entry.get('IPAddress')}


def helper_connect(client, container_id: str, host: str, port: int) -> str:
    """Run the pinned TCP helper in ``container_id``'s namespace; the socket outcome or an error text."""
    from backend.collectors.docker import DockerCollector
    from backend.collectors.tcp_probe import run_worker_probe
    from lab.investigation_service import helper_image

    image_id, reason = helper_image(client)
    if image_id is None:
        raise ProbeUnavailable(reason)
    collector = DockerCollector.__new__(DockerCollector)
    collector.client = client
    result = run_worker_probe(collector, {'container_id': container_id},
                              dict(redis_host=host, redis_port=port, connection_timeout=TCP_TIMEOUT,
                                   execution_deadline=TCP_DEADLINE, helper_image=image_id))
    if result.get('status') != 'completed':
        return str(result.get('error') or result.get('status'))
    return (result.get('data') or {}).get('outcome')


def tcp(source: str, destination: str, port: int | None = None) -> Probe:
    """TCP connect from inside ``source``'s network namespace to ``destination``.

    The pinned InfraSage helper (``backend/collectors/tcp_probe.py``) runs in the source
    container's namespace, so the check needs nothing in the application image. Docker's
    service DNS answers only on a shared network and only for a running container, so a
    destination with no address on any network the source shares reads ``dns_error``.
    """
    def probe(targets) -> str:
        source_container = _fresh(targets, source)
        if source_container.status != 'running':
            raise ProbeUnavailable(f'{source} is not running, so its connection to {destination} cannot be tested')
        destination_port = port or targets.service_ports.get(destination)
        if destination_port is None:
            raise ProbeUnavailable(f'{destination} exposes no known TCP port')
        shared = _ips(source_container, targets.networks)
        reachable = _ips(_fresh(targets, destination), targets.networks)
        host = next((reachable[role] for role in sorted(shared) if role in reachable), None)
        if host is None:
            return 'dns_error'
        outcome = helper_connect(targets.client or source_container.client, source_container.id,
                                 host, destination_port)
        if outcome not in TCP_OUTCOMES:
            raise ProbeUnavailable(f'TCP helper did not complete: {outcome}')
        return TCP_OUTCOMES[outcome]
    return probe
