"""Extended Voting App probes: one bounded, read-only measurement per call.

Each executor returns a raw record with one catalogue outcome in ``data.outcome``
or a non-completed status. Outcomes are decided here, at measurement time, so the
adapter only validates identity, freshness and vocabulary. Unavailable or failed
measurements never carry an outcome and are never admitted as Bayesian evidence.

The original four probes keep their stricter binding verification in
``lab.voting_app_diagnostics``; nothing here starts, stops, restarts or kills a
container. ``exec_run`` is used only for ``pg_isready`` inside the owned db.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any, Callable

import httpx

from backend.collectors.docker import DockerCollector, valid_container_id
from backend.collectors.tcp_probe import run_worker_probe

RUNTIME_OUTCOMES = {'running': 'running', 'exited': 'stopped', 'restarting': 'restarting',
                    'created': 'stopped', 'dead': 'stopped', 'paused': 'stopped'}
TCP_EXTENDED = ('connected', 'refused', 'timeout', 'dns_error', 'network_unreachable')
CLEAN_EXIT_CODES = (0, 137, 143)  # exit, SIGKILL after a stop timeout, SIGTERM
LOG_WINDOW_SECONDS = 120
LOG_TAIL = 300
HTTP_TIMEOUT = 2.0
PG_ISREADY = ['timeout', '3', 'pg_isready', '-h', '127.0.0.1', '-p', '5432', '-t', '2']
PG_OUTCOMES = {0: 'healthy', 1: 'degraded', 2: 'unreachable'}
ERRORISH = re.compile(r'exception|error|fail|refused|timed? ?out|lost|unable|cannot|could not|waiting for',
                      re.IGNORECASE)
REDIS_WORDS = re.compile(r'redis', re.IGNORECASE)
POSTGRES_WORDS = re.compile(r'postgres|npgsql|\bdb\b|database', re.IGNORECASE)
CPU_THRESHOLDS = (0.8, 1.5)        # 1-minute load per CPU: high, critical
MEMORY_THRESHOLDS = (20.0, 10.0)   # percent available: high below, critical below
DISK_THRESHOLDS = (85.0, 95.0)     # percent used: high, critical


@dataclass(frozen=True)
class ProbeContext:
    """Everything the extended probes may touch, resolved from the manifest-owned lab."""
    containers: dict[str, str]                       # service -> full container ID
    networks: dict[str, str] = field(default_factory=dict)   # role -> network ID
    endpoints: dict[str, tuple[str, int]] = field(default_factory=dict)  # service -> (ip, port)
    urls: dict[str, str] = field(default_factory=dict)       # vote/result -> loopback URL
    helper_image: str | None = None
    connection_timeout: float = 1.0
    probe_deadline: float = 8.0

    def __post_init__(self):
        for service, identifier in self.containers.items():
            if not valid_container_id(identifier):
                raise ValueError(f'{service}: a full container ID is required')
        for service, url in self.urls.items():
            if not url.startswith(('http://127.0.0.1:', 'http://localhost:')):
                raise ValueError(f'{service}: only loopback lab URLs are probed')


@dataclass(frozen=True)
class ProbeSpec:
    service: str            # target container for identity and the evidence reference
    kind: str               # docker | host | http | tcp
    timeout: float
    run: Callable[..., dict[str, Any]]
    destination: str | None = None   # tcp probes only


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _record(test_id, source, status, *, target=None, data=None, error=None, started):
    record = {'test_id': test_id, 'source': source, 'status': status, 'data': data,
              'target': target, 'observed_at': _now() if status == 'completed' else None,
              'retrieved_at': _now(), 'duration_seconds': time.monotonic() - started}
    if target is not None:
        record['target_identifier'] = 'docker:' + target['container_id']
    if error is not None:
        record['error'] = error
    return record


def _inspect(collector: DockerCollector, container_id: str) -> dict[str, Any]:
    inspection = collector.inspect_runtime(container_id=container_id)
    if inspection.get('status') == 'completed' and inspection['target']['container_id'] != container_id:
        return {**inspection, 'status': 'failed', 'error': 'Container identity changed'}
    return inspection


def _completed(test_id, inspection, outcome, started, *, source='docker', **details):
    return _record(test_id, source, 'completed', target=inspection['target'],
                   data={'outcome': outcome, 'container_status': inspection['data']['status'], **details},
                   started=started)


def _not_completed(test_id, inspection, started, default='Docker inspect unavailable'):
    return _record(test_id, 'docker', inspection.get('status') if inspection.get('status') in
                   ('failed', 'unavailable') else 'failed', target=inspection.get('target'),
                   error=inspection.get('error', default), started=started)


def runtime_state(test_id, service):
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        outcome = RUNTIME_OUTCOMES.get(inspection['data']['status'])
        if outcome is None:
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error=f'No runtime mapping for {inspection["data"]["status"]}', started=started)
        return _completed(test_id, inspection, outcome, started)
    return run


def exit_reason(test_id, service):
    """running, or why the container is no longer running: clean_stop, crashed or oom_killed."""
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        data = inspection['data']
        attrs = collector.client.containers.get(context.containers[service]).attrs or {}
        oom = bool((attrs.get('State') or {}).get('OOMKilled'))
        if data['status'] in ('running', 'restarting'):
            outcome = 'running'
        elif oom:
            outcome = 'oom_killed'
        elif data.get('exit_code') in CLEAN_EXIT_CODES:
            outcome = 'clean_stop'
        else:
            outcome = 'crashed'
        return _completed(test_id, inspection, outcome, started, exit_code=data.get('exit_code'), oom_killed=oom)
    return run


def process_state(test_id, service):
    """running, frozen (SIGSTOP), stopped or restarting. Docker state cannot see SIGSTOP."""
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        status = inspection['data']['status']
        if status in ('exited', 'dead', 'stopped'):
            return _completed(test_id, inspection, 'stopped', started)
        if status == 'restarting':
            return _completed(test_id, inspection, 'restarting', started)
        if status == 'paused':
            return _completed(test_id, inspection, 'frozen', started, process_state='paused')
        if status != 'running':
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error=f'No process-state mapping for {status}', started=started)
        container = collector.client.containers.get(context.containers[service])
        try:
            reply = container.exec_run(['cat', '/proc/1/status'])
        except Exception as error:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error=f'Cannot read PID 1 state: {error}', started=started)
        if reply.exit_code != 0:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error=f'Cannot read PID 1 state: exit {reply.exit_code}', started=started)
        output = reply.output.decode('utf-8', errors='replace')
        state = next((line.split(':', 1)[1].strip() for line in output.splitlines()
                      if line.startswith('State:')), None)
        if state is None:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error='PID 1 status has no State line', started=started)
        after = _inspect(collector, context.containers[service])
        if (after.get('status') != 'completed' or after['data']['status'] != 'running'
                or after['data']['started_at'] != inspection['data']['started_at']):
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error='Worker changed or stopped during the process-state read', started=started)
        outcome = 'frozen' if state.startswith(('T', 't')) else 'running'
        return _completed(test_id, inspection, outcome, started, process_state=state)
    return run


def network_attachment(test_id, service):
    """attached, or which owned tier the service is detached from (survives container exit)."""
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        attrs = collector.client.containers.get(context.containers[service]).attrs or {}
        attached = {entry.get('NetworkID') for entry in
                    ((attrs.get('NetworkSettings') or {}).get('Networks') or {}).values() if isinstance(entry, dict)}
        expected = {role: context.networks.get(role) for role in ('redis-tier', 'db-tier')}
        if not all(expected.values()):
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error='Owned redis-tier and db-tier network IDs are required', started=started)
        if expected['redis-tier'] not in attached:
            outcome = 'redis_tier_detached'
        elif expected['db-tier'] not in attached:
            outcome = 'db_tier_detached'
        else:
            outcome = 'attached'
        return _completed(test_id, inspection, outcome, started)
    return run


def endpoint_resolution(test_id, service, name):
    """correct when ``name`` resolves inside ``service`` to the owned address, else incorrect.

    This reads configuration, not reachability: a running worker keeps its first
    connection, so a wrong hosts entry can leave it healthy while it would fail
    on the next reconnect.
    """
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        expected = context.endpoints.get(name)
        if expected is None:
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error=f'No owned {name} endpoint to compare against', started=started)
        container = collector.client.containers.get(context.containers[service])
        try:
            reply = container.exec_run(['getent', 'hosts', name])
        except Exception as error:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error=f'Cannot resolve {name}: {error}', started=started)
        if reply.exit_code != 0:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error=f'Cannot resolve {name}: exit {reply.exit_code}', started=started)
        addresses = {line.split()[0] for line in reply.output.decode('utf-8', errors='replace').splitlines()
                     if line.split()}
        outcome = 'correct' if expected[0] in addresses else 'incorrect'
        return _completed(test_id, inspection, outcome, started, expected=expected[0],
                          resolved=sorted(addresses))
    return run


def pg_ready(test_id, service):
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        if inspection['data']['status'] != 'running':
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error='Database container is not running', started=started)
        container = collector.client.containers.get(context.containers[service])
        reply = container.exec_run(PG_ISREADY, environment={'LC_ALL': 'C'})
        outcome = PG_OUTCOMES.get(reply.exit_code)
        after = _inspect(collector, context.containers[service])
        if (after.get('status') != 'completed' or after['data']['status'] != 'running'
                or after['data']['started_at'] != inspection['data']['started_at']):
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error='Database changed or stopped during pg_isready', started=started)
        if outcome is None:
            return _record(test_id, 'docker', 'failed', target=inspection['target'],
                           error=f'pg_isready returned unrecognized exit code {reply.exit_code}', started=started)
        output = reply.output.decode('utf-8', errors='replace').strip()[:200]
        return _completed(test_id, inspection, outcome, started, exit_code=reply.exit_code, output=output)
    return run


def tcp_between(test_id, source, destination):
    """One TCP connect from ``source``'s network namespace to ``destination``'s endpoint."""
    def run(collector, context, deadline_at):
        started = time.monotonic()
        endpoint = context.endpoints.get(destination)
        if endpoint is None or not context.helper_image:
            return _record(test_id, 'docker', 'unavailable',
                           error=f'{destination} endpoint or TCP helper image unavailable', started=started)
        host, port = endpoint
        config = dict(redis_host=host, redis_port=port, connection_timeout=context.connection_timeout,
                      execution_deadline=context.probe_deadline, helper_image=context.helper_image)
        result = run_worker_probe(collector, {'container_id': context.containers[source]}, config,
                                  deadline_at=deadline_at)
        target = result.get('target')
        if result.get('status') != 'completed' or not isinstance(result.get('data'), dict):
            return _record(test_id, 'docker', result.get('status') if result.get('status') in
                           ('failed', 'unavailable') else 'failed', target=target,
                           error=result.get('error') or 'TCP probe failed', started=started)
        outcome = result['data'].get('outcome')
        if outcome not in TCP_EXTENDED or target is None:
            return _record(test_id, 'docker', 'failed', target=target,
                           error='TCP probe returned no recognized outcome', started=started)
        return _record(test_id, 'docker', 'completed', target=target,
                       data={'outcome': outcome, 'endpoint': {'host': host, 'port': port}}, started=started)
    return run


def classify_log_lines(lines: list[str]) -> str:
    """Dominant error category in recent worker logs: none, redis_error, postgres_error or other_error."""
    counts = {'redis_error': 0, 'postgres_error': 0, 'other_error': 0}
    for line in lines:
        if not ERRORISH.search(line):
            continue
        if REDIS_WORDS.search(line):
            counts['redis_error'] += 1
        elif POSTGRES_WORDS.search(line):
            counts['postgres_error'] += 1
        else:
            counts['other_error'] += 1
    if not any(counts.values()):
        return 'none'
    return max(counts, key=lambda name: (counts[name], name != 'other_error'))


def log_signature(test_id, service):
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        container = collector.client.containers.get(context.containers[service])
        since = int(time.time()) - LOG_WINDOW_SECONDS
        raw = container.logs(stdout=True, stderr=True, tail=LOG_TAIL, since=since, timestamps=False, stream=False)
        lines = raw.decode('utf-8', errors='replace').splitlines() if isinstance(raw, bytes) else []
        outcome = classify_log_lines(lines)
        return _completed(test_id, inspection, outcome, started, lines_scanned=len(lines),
                          window_seconds=LOG_WINDOW_SECONDS)
    return run


def http_health(test_id, service):
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers[service])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        url = context.urls.get(service)
        if url is None:
            if inspection['data']['status'] != 'running':
                # A stopped frontend publishes no port: the endpoint is unreachable by definition.
                return _completed(test_id, inspection, 'unreachable', started, source='http', url=None)
            return _record(test_id, 'docker', 'unavailable', target=inspection['target'],
                           error=f'No loopback URL for {service}', started=started)
        timeout = max(.1, min(HTTP_TIMEOUT, deadline_at - time.monotonic()))
        try:
            response = httpx.get(url, timeout=timeout, follow_redirects=False)
        except (httpx.NetworkError, httpx.TimeoutException, httpx.RemoteProtocolError):
            # The endpoint did not serve a response: refused, reset mid-read, timed out or
            # malformed. Each is the service's observable state, not a failed acquisition.
            return _completed(test_id, inspection, 'unreachable', started, source='http', url=url)
        except httpx.HTTPError as error:
            return _record(test_id, 'http', 'failed', target=inspection['target'], error=str(error), started=started)
        outcome = 'healthy' if response.status_code < 400 else 'error'
        return _completed(test_id, inspection, outcome, started, source='http', url=url,
                          status_code=response.status_code)
    return run


def _level(value, high, critical, *, descending=False):
    if descending:
        return 'critical' if value < critical else 'high' if value < high else 'normal'
    return 'critical' if value >= critical else 'high' if value >= high else 'normal'


def host_metric(test_id, metric):
    """Host pressure from /proc and the filesystem; the target is the db container's host."""
    def run(collector, context, deadline_at):
        started = time.monotonic()
        inspection = _inspect(collector, context.containers['db'])
        if inspection.get('status') != 'completed':
            return _not_completed(test_id, inspection, started)
        try:
            if metric == 'cpu':
                load = os.getloadavg()[0] / (os.cpu_count() or 1)
                details = {'load_per_cpu': round(load, 3)}
                outcome = _level(load, *CPU_THRESHOLDS)
            elif metric == 'memory':
                fields = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines()
                              if ':' in line)
                total = int(fields['MemTotal'].split()[0])
                available = int(fields['MemAvailable'].split()[0])
                percent = 100.0 * available / total
                details = {'available_percent': round(percent, 2)}
                outcome = _level(percent, *MEMORY_THRESHOLDS, descending=True)
            else:
                root = (collector.client.info() or {}).get('DockerRootDir') or '/'
                try:
                    usage = shutil.disk_usage(root)
                except OSError:
                    root, usage = '/', shutil.disk_usage('/')
                percent = 100.0 * usage.used / usage.total
                details = {'used_percent': round(percent, 2), 'path': root}
                outcome = _level(percent, *DISK_THRESHOLDS)
        except (OSError, KeyError, ValueError, ZeroDivisionError) as error:
            return _record(test_id, 'host', 'failed', target=inspection['target'], error=str(error), started=started)
        return _completed(test_id, inspection, outcome, started, source='host', metric=metric, **details)
    return run


EXTENDED_PROBES: dict[str, ProbeSpec] = {
    'postgres_runtime_state': ProbeSpec('db', 'docker', 3.0, runtime_state('postgres_runtime_state', 'db')),
    'postgres_service_health': ProbeSpec('db', 'docker', 5.0, pg_ready('postgres_service_health', 'db')),
    'worker_postgres_connectivity': ProbeSpec('worker', 'tcp', 8.0,
                                              tcp_between('worker_postgres_connectivity', 'worker', 'db'), 'db'),
    'vote_to_redis_connectivity': ProbeSpec('vote', 'tcp', 8.0,
                                            tcp_between('vote_to_redis_connectivity', 'vote', 'redis'), 'redis'),
    'result_postgres_connectivity': ProbeSpec('result', 'tcp', 8.0,
                                              tcp_between('result_postgres_connectivity', 'result', 'db'), 'db'),
    'vote_http_check': ProbeSpec('vote', 'http', 3.0, http_health('vote_http_check', 'vote')),
    'result_http_check': ProbeSpec('result', 'http', 3.0, http_health('result_http_check', 'result')),
    'worker_process_state': ProbeSpec('worker', 'docker', 2.0,
                                      process_state('worker_process_state', 'worker')),
    'worker_redis_endpoint': ProbeSpec('worker', 'docker', 3.0,
                                       endpoint_resolution('worker_redis_endpoint', 'worker', 'redis')),
    'worker_error_signature': ProbeSpec('worker', 'docker', 3.0, log_signature('worker_error_signature', 'worker')),
    'worker_network_attachment': ProbeSpec('worker', 'docker', 3.0,
                                           network_attachment('worker_network_attachment', 'worker')),
    'worker_exit_reason': ProbeSpec('worker', 'docker', 3.0, exit_reason('worker_exit_reason', 'worker')),
    'host_cpu_pressure': ProbeSpec('db', 'host', 2.0, host_metric('host_cpu_pressure', 'cpu')),
    'host_memory_pressure': ProbeSpec('db', 'host', 2.0, host_metric('host_memory_pressure', 'memory')),
    'host_disk_pressure': ProbeSpec('db', 'host', 3.0, host_metric('host_disk_pressure', 'disk')),
}


# Probes the adapter binds outside ``EXTENDED_PROBES``.
LEGACY_PROBES: dict[str, str] = {
    'redis_runtime_state': 'redis',
    'worker_runtime_state': 'worker',
    'redis_service_health': 'redis',
    'worker_redis_connectivity': 'worker',
}
# The one live probe list the tool schemas and the adapter share.
LIVE_PROBES: dict[str, str] = {
    **LEGACY_PROBES,
    **{test_id: spec.service for test_id, spec in EXTENDED_PROBES.items()},
}


def execute_probe(test_id: str, collector: DockerCollector, context: ProbeContext,
                  deadline_at: float) -> dict[str, Any]:
    """Run one extended probe once; failures are returned as data, never raised."""
    started = time.monotonic()
    spec = EXTENDED_PROBES.get(test_id)
    if spec is None:
        return _record(test_id, 'docker', 'unavailable', error='Unsupported extended probe', started=started)
    if spec.service not in context.containers:
        return _record(test_id, 'docker', 'unavailable', error=f'No owned {spec.service} target', started=started)
    client = collector.client
    previous = client.api.timeout
    try:
        remaining = deadline_at - time.monotonic()
        if remaining <= 0:
            return _record(test_id, 'docker', 'unavailable', error='Deadline exhausted', started=started)
        client.api.timeout = remaining
        result = spec.run(collector, context, deadline_at)
    except Exception as error:  # noqa: BLE001 - provider errors are acquisition failures, not evidence
        return _record(test_id, 'docker', 'failed', error=f'{type(error).__name__}: {error}', started=started)
    finally:
        client.api.timeout = previous
    if time.monotonic() > deadline_at and result.get('status') == 'completed':
        return {**result, 'status': 'failed', 'data': None, 'observed_at': None,
                'error': 'Probe exceeded its execution deadline'}
    return result
