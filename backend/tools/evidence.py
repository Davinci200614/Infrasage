"""Evidence-layer tools: bounded, redacted, read-only facts about the owned lab.

These results are for reasoning and display only. They are never admitted as
Bayesian evidence, so the catalogue likelihoods and live probes are unaffected.
"""
from datetime import datetime, timezone
import time
from typing import Any

from backend.collectors.docker import DockerCollector
from backend.collectors.docker_logs import DockerLogsCollector
from backend.collectors.tcp_probe import run_worker_probe
from backend.daemon.monitor import EVENT_FILTERS, is_owned_event, normalize_event
from backend.tools.lab_access import attached_networks, exposed_tcp_ports, network_roles, owned_lab
from backend.tools.redaction import redact
from backend.tools.schemas import (
    ConnectivityArgs, GetLogsArgs, InspectServiceArgs, ListServicesArgs, RecentEventsArgs,
)
from lab.investigation_service import helper_image

UI_SERVICES = ('vote', 'result')
MAX_LINE_CHARS = 1_000
MAX_LOG_CHARS = 8_000
MAX_FILTER_SCAN = 2_000
MAX_HEALTH_OUTPUT = 300
MAX_COMMAND_CHARS = 500
HEALTH_LOG_ENTRIES = 3
PROBE_CONNECTION_TIMEOUT = 1.0
PROBE_DEADLINE = 8.0


def _with_client(collector_class, client):
    """Bind a collector to the ownership-checked client instead of a fresh ``docker.from_env()``."""
    collector = collector_class.__new__(collector_class)
    collector.client = client
    return collector


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _redacted(text: str, counter: list[int]) -> str:
    masked, count = redact(text)
    counter[0] += count
    return masked


def _redaction_warning(counter: list[int]) -> list[str]:
    return [f'{counter[0]} credential-like value(s) redacted.'] if counter[0] else []


def _url(lab, service: str, status: str | None) -> str | None:
    if service not in UI_SERVICES or status != 'running':
        return None
    try:
        return lab.service_url(service)
    except ValueError:
        return None


def list_services(args: ListServicesArgs) -> dict[str, Any]:
    with owned_lab() as (lab, _client):
        roles = network_roles(lab)
        services = {}
        for service in sorted(lab.manifest['services']):
            container = lab.owned_container(service)
            attrs = container.attrs or {}
            state = attrs.get('State') or {}
            status = state.get('Status') or container.status
            services[service] = {
                'status': status,
                'health': (state.get('Health') or {}).get('Status'),
                'restart_count': attrs.get('RestartCount'),
                'image': (attrs.get('Config') or {}).get('Image'),
                'networks': attached_networks(attrs, roles),
                'exposed_ports': exposed_tcp_ports(attrs),
                'url': _url(lab, service, status),
            }
        return {'services': services, 'networks': sorted(roles.values()),
                'note': 'Services on a shared network can reach each other; ports are container TCP ports.'}


def inspect_service(args: InspectServiceArgs) -> dict[str, Any]:
    counter = [0]
    with owned_lab() as (lab, _client):
        roles = network_roles(lab)
        container = lab.owned_container(args.service)
        attrs = container.attrs or {}
        state = attrs.get('State') or {}
        config = attrs.get('Config') or {}
        health = state.get('Health') or {}
        command = ' '.join(str(part) for part in [*(config.get('Entrypoint') or []), *(config.get('Cmd') or [])])
        health_log = [{
            'start': entry.get('Start'), 'exit_code': entry.get('ExitCode'),
            'output': _redacted(_clip(str(entry.get('Output') or '').strip(), MAX_HEALTH_OUTPUT), counter),
        } for entry in (health.get('Log') or [])[-HEALTH_LOG_ENTRIES:] if isinstance(entry, dict)]
        # Config.Env is deliberately never returned: it holds credentials in this lab.
        return {
            'service': args.service, 'container_name': container.name,
            'status': state.get('Status') or container.status, 'running': state.get('Running'),
            'exit_code': state.get('ExitCode'), 'oom_killed': state.get('OOMKilled'),
            'error': state.get('Error') or None,
            'started_at': state.get('StartedAt'), 'finished_at': state.get('FinishedAt'),
            'restart_count': attrs.get('RestartCount'),
            'health': health.get('Status'), 'failing_streak': health.get('FailingStreak'),
            'health_log': health_log,
            'image': config.get('Image'),
            'command': _redacted(_clip(command, MAX_COMMAND_CHARS), counter) or None,
            'networks': attached_networks(attrs, roles),
            'exposed_ports': exposed_tcp_ports(attrs),
            '_warnings': _redaction_warning(counter),
        }


def _log_lines(raw: dict[str, Any], stream: str) -> list[tuple[str, str, str]]:
    lines = []
    for name in (('stdout', 'stderr') if stream == 'both' else (stream,)):
        for line in (raw.get('logs') or {}).get(name, '').splitlines():
            stamp, _, text = line.partition(' ')
            lines.append((stamp, name, text))
    return sorted(lines, key=lambda line: line[0])


def get_logs(args: GetLogsArgs) -> dict[str, Any]:
    with owned_lab() as (lab, client):
        container = lab.owned_container(args.service)
        since = int(time.time()) - args.since_seconds
        # Filter over the widest allowed window so `contains` is not limited to the last `tail` lines.
        fetch = MAX_FILTER_SCAN if args.contains is not None else args.tail
        raw = _with_client(DockerLogsCollector, client).collect(container.id, tail=fetch, since=since)
    if not raw.get('success'):
        raise RuntimeError(raw.get('error') or 'Docker logs unavailable')
    lines = _log_lines(raw, args.stream)
    if args.contains is not None:
        needle = args.contains.casefold()
        lines = [line for line in lines if needle in line[2].casefold()]
    lines = lines[-args.tail:]
    counter, kept, used = [0], [], 0
    for stamp, stream, text in reversed(lines):
        text = _redacted(_clip(text, MAX_LINE_CHARS), counter)
        cost = len(text) + len(stamp) + 16
        if kept and used + cost > MAX_LOG_CHARS:
            break
        kept.append({'ts': stamp, 'stream': stream, 'text': text})
        used += cost
    kept.reverse()
    truncated = len(kept) < len(lines)
    warnings = _redaction_warning(counter)
    if truncated:
        warnings.append(f'Output limited to the newest {len(kept)} of {len(lines)} matching lines.')
    return {'service': args.service, 'stream': args.stream, 'since_seconds': args.since_seconds,
            'contains': args.contains, 'matched_lines': len(lines), 'returned_lines': len(kept),
            'truncated': truncated, 'lines': kept, '_warnings': warnings}


def _event_service(event, container_services):
    if event['type'] == 'container':
        return container_services.get(event['actor_id'])
    return container_services.get(event['attributes'].get('container'))


def get_recent_events(args: RecentEventsArgs) -> dict[str, Any]:
    with owned_lab() as (lab, client):
        container_services = {lab.owned_container(s).id: s for s in sorted(lab.manifest['services'])}
        roles = network_roles(lab)
        now = time.time()
        stream = client.events(since=now - args.since_seconds, until=now, decode=True, filters=EVENT_FILTERS)
        try:
            raw_events = list(stream)
        finally:
            close = getattr(stream, 'close', None)
            if close is not None:
                close()
    events = []
    for event in map(normalize_event, raw_events):
        if not is_owned_event(event, container_services, roles):
            continue
        service = _event_service(event, container_services)
        if args.service is not None and service != args.service:
            continue
        stamp = event.get('time')
        events.append({
            'time': datetime.fromtimestamp(stamp, timezone.utc).isoformat() if isinstance(stamp, (int, float)) else None,
            'service': service, 'kind': event['type'], 'action': event['action'],
            'network': roles.get(event['actor_id']) if event['type'] == 'network' else None,
            'exit_code': event['attributes'].get('exitCode'),
        })
    newest = events[-args.limit:]
    warnings = [f'Showing the newest {len(newest)} of {len(events)} events.'] if len(newest) < len(events) else []
    return {'since_seconds': args.since_seconds, 'service': args.service, 'total': len(events),
            'events': newest, '_warnings': warnings}


def check_connectivity(args: ConnectivityArgs) -> dict[str, Any]:
    """Handler for the ``test_connectivity`` tool."""
    base = {'from_service': args.from_service, 'to_service': args.to_service, 'port': args.port,
            'evidence_only': True,
            'note': 'Fact check only; never admitted as Bayesian evidence. Use run_probe for catalogued probes.'}
    with owned_lab() as (lab, client):
        roles = network_roles(lab)
        source = lab.owned_container(args.from_service)
        destination = lab.owned_container(args.to_service)
        exposed = exposed_tcp_ports(destination.attrs or {})
        if args.port not in exposed:
            raise ValueError(f'{args.to_service} does not expose TCP port {args.port}; exposed: {exposed or "none"}')
        source_networks = attached_networks(source.attrs or {}, roles)
        destination_networks = attached_networks(destination.attrs or {}, roles)
        shared = sorted(set(source_networks) & set(destination_networks))
        base['shared_networks'] = shared
        if not shared:
            return {**base, 'probed': False, 'outcome': 'no_shared_network'}
        if ((source.attrs or {}).get('State') or {}).get('Status') != 'running':
            return {**base, 'probed': False, 'outcome': 'source_not_running'}
        host = next((destination_networks[role] for role in shared if destination_networks[role]), None)
        if host is None:
            return {**base, 'probed': False, 'outcome': 'destination_has_no_ip'}
        image_id, reason = helper_image(client)
        if image_id is None:
            raise RuntimeError(reason)
        config = dict(redis_host=host, redis_port=args.port, connection_timeout=PROBE_CONNECTION_TIMEOUT,
                      execution_deadline=PROBE_DEADLINE, helper_image=image_id)
        result = run_worker_probe(_with_client(DockerCollector, client), {'container_id': source.id}, config)
    if result.get('status') != 'completed':
        return {**base, 'probed': True, 'outcome': None, 'status': result.get('status'),
                'error': result.get('error'), 'destination_ip': host}
    return {**base, 'probed': True, 'status': 'completed', 'outcome': result['data']['outcome'],
            'destination_ip': host, 'observed_at': result.get('observed_at')}
