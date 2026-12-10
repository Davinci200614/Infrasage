"""Evidence-layer tools: bounded, redacted, read-only facts about the owned lab.

These results are for reasoning and display only. They are never admitted as
Bayesian evidence, so the catalogue likelihoods and live probes are unaffected.
"""
from datetime import datetime, timezone
import re
import time
from typing import Any

from backend.collectors.docker import DockerCollector
from backend.collectors.docker_logs import DockerLogsCollector
from backend.collectors.tcp_probe import run_worker_probe
from backend.daemon.monitor import EVENT_FILTERS, is_owned_event, normalize_event
from backend.tools.lab_access import (
    APP, attached_networks, exposed_tcp_ports, network_roles, owned_lab,
)
from backend.tools.redaction import redact
from backend.tools.schemas import (
    ConfigDiffArgs, ConnectivityArgs, ExplainPathArgs, GetLogsArgs, InspectServiceArgs, ListServicesArgs,
    RecentEventsArgs,
)
from lab.investigation_service import helper_image

UI_SERVICES = APP.descriptor.ui_services
COMPOSE_PATH = APP.compose_path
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
        containers = {s: lab.owned_container(s) for s in sorted(lab.manifest['services'])}
        container_services = {c.id: s for s, c in containers.items()}
        started = {s: _docker_epoch(((c.attrs or {}).get('State') or {}).get('StartedAt')) for s, c in containers.items()}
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
        timed = isinstance(stamp, (int, float))
        current_start = started.get(service)
        events.append({
            'time': datetime.fromtimestamp(stamp, timezone.utc).isoformat() if timed else None,
            'age_seconds': round(now - stamp) if timed else None,
            'service': service, 'kind': event['type'], 'action': event['action'],
            'network': roles.get(event['actor_id']) if event['type'] == 'network' else None,
            'exit_code': event['attributes'].get('exitCode'),
            # Older than the container's current run: it explains an earlier restart, not the present.
            'before_current_start': (stamp < current_start - 1) if timed and current_start else None,
        })
    newest = events[-args.limit:]
    warnings = [f'Showing the newest {len(newest)} of {len(events)} events.'] if len(newest) < len(events) else []
    return {'since_seconds': args.since_seconds, 'service': args.service, 'total': len(events),
            'events': newest, '_warnings': warnings,
            'note': ('before_current_start marks events older than that container\'s current run; '
                     'they do not describe its present state.')}


_RFC3339 = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|z|[+-]\d\d:\d\d)')


def _docker_epoch(value: Any) -> float | None:
    """Docker's RFC 3339 time (nanoseconds, Z) as epoch seconds; None for the zero time or junk."""
    match = _RFC3339.fullmatch(value) if isinstance(value, str) else None
    if match is None or value.startswith('0001-'):
        return None
    head, fraction, zone = match.groups()
    zone = '+00:00' if zone in ('Z', 'z') else zone
    return datetime.fromisoformat(f'{head}.{(fraction or "0")[:6]}{zone}').timestamp()


def explain_path(args: ExplainPathArgs) -> dict[str, Any]:
    """Static network path between two services. Reads metadata only and opens nothing."""
    with owned_lab() as (lab, _client):
        roles = network_roles(lab)
        source = lab.owned_container(args.from_service)
        destination = lab.owned_container(args.to_service)
        source_networks = attached_networks(source.attrs or {}, roles)
        destination_networks = attached_networks(destination.attrs or {}, roles)
        shared = sorted(set(source_networks) & set(destination_networks))
        ports = exposed_tcp_ports(destination.attrs or {})
        source_running = ((source.attrs or {}).get('State') or {}).get('Status') == 'running'
        destination_running = ((destination.attrs or {}).get('State') or {}).get('Status') == 'running'
        port_exposed = None if args.port is None else args.port in ports
        return {
            'from_service': args.from_service, 'to_service': args.to_service,
            'from_networks': source_networks, 'to_networks': destination_networks,
            'shared_networks': shared, 'to_exposed_ports': ports,
            'port': args.port, 'port_exposed': port_exposed,
            'from_running': source_running, 'to_running': destination_running,
            'reachable': bool(shared) and source_running and destination_running and port_exposed is not False,
            'note': 'Static path from Docker metadata. Use test_connectivity to open a TCP connection.',
        }


def _env_map(values: Any) -> dict[str, str]:
    pairs = {}
    for entry in values or ():
        key, _, value = str(entry).partition('=')
        if key:
            pairs[key] = value
    return pairs


def _command(config: dict[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return (tuple(config.get('Entrypoint') or ()), tuple(config.get('Cmd') or ()))


def _declared_services() -> dict[str, Any]:
    """The active app's declared service configuration, or an empty map if it is unavailable."""
    try:
        import yaml
    except ImportError:
        return {}
    try:
        data = yaml.safe_load(COMPOSE_PATH.read_text(encoding='utf-8')) or {}
    except (OSError, yaml.YAMLError):
        return {}
    services = data.get('services') if isinstance(data, dict) else None
    return services if isinstance(services, dict) else {}


def _declared_env_keys(entry: dict[str, Any]) -> set[str]:
    environment = entry.get('environment')
    if isinstance(environment, dict):
        return set(environment)
    if isinstance(environment, list):
        return {str(item).partition('=')[0] for item in environment}
    return set()


def get_config_diff(args: ConfigDiffArgs) -> dict[str, Any]:
    """Running configuration against the image defaults, the manifest and the declared compose."""
    with owned_lab() as (lab, client):
        roles = network_roles(lab)
        declared_services = _declared_services()
        services = [args.service] if args.service else sorted(lab.manifest['services'])
        records, drift = {}, False
        for service in services:
            container = lab.owned_container(service)
            attrs = container.attrs or {}
            config = attrs.get('Config') or {}
            image_id = attrs.get('Image')
            manifest_image = (lab.manifest.get('images') or {}).get(service) or {}
            declared = declared_services.get(service) if isinstance(declared_services.get(service), dict) else {}
            declared_networks = declared.get('networks') if isinstance(declared.get('networks'), list) else []
            record: dict[str, Any] = {
                'image_id': image_id,
                'declared_image': manifest_image.get('reference'),
                # None means the manifest has no entry, so identity is not judged.
                'image_matches_manifest': (image_id == manifest_image.get('id')) if manifest_image else None,
                'networks': attached_networks(attrs, roles),
                'networks_match': (set(attached_networks(attrs, roles)) == set(declared_networks)
                                   if declared_networks else None),
            }
            try:
                image_config = client.images.get(image_id).attrs.get('Config') or {}
            except Exception:
                record.update(image_available=False, command_overridden=None, command_drift=None,
                              env_added=[], env_removed=[], env_overridden=[], env_unexpected=[])
            else:
                running_env, image_env = _env_map(config.get('Env')), _env_map(image_config.get('Env'))
                added = sorted(set(running_env) - set(image_env))
                overridden = sorted(key for key in set(running_env) & set(image_env)
                                    if running_env[key] != image_env[key])
                declared_env = _declared_env_keys(declared)
                command_overridden = _command(config) != _command(image_config)
                declared_command = declared.get('command')
                declared_command = tuple(declared_command) if isinstance(declared_command, list) else ()
                record.update(
                    image_available=True,
                    command_overridden=command_overridden,
                    # A command or key the compose also declares is configuration, not drift.
                    command_drift=command_overridden and tuple(config.get('Cmd') or ()) != declared_command,
                    env_added=added,
                    env_removed=sorted(set(image_env) - set(running_env)),
                    env_overridden=overridden,
                    env_unexpected=[key for key in added + overridden if key not in declared_env],
                )
            records[service] = record
            drift = drift or record['image_matches_manifest'] is False or record['networks_match'] is False or any(
                record.get(key) for key in ('command_drift', 'env_unexpected'))
        return {'services': records, 'drift': drift,
                'note': ('Compared with the image defaults, the manifest and the declared compose. '
                         'Environment key names only; values are never returned.')}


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
