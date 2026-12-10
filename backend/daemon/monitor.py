"""Read-only watchdog for the manifest-owned Voting App lab.

The monitor only observes: it validates ownership, reads filtered Docker events
and container state, and calls the existing ``list_services`` and
``run_investigation`` tools. It never injects faults, restores, starts,
restarts or writes to lab services.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
import math
from pathlib import Path
import signal
import time
from typing import Any, Callable
import uuid

import docker

from backend.daemon.incidents import INCIDENTS_PATH, LOCK_PATH, SCHEMA_VERSION, append_incident

CONTAINER_ACTIONS = ('die', 'stop', 'kill', 'oom', 'restart', 'start', 'health_status')
NETWORK_ACTIONS = ('disconnect', 'connect')
# Ownership is enforced client-side against manifest IDs: network events do not
# carry the network's labels, so a server-side label filter would drop them.
EVENT_FILTERS = {'type': ['container', 'network'], 'event': [*CONTAINER_ACTIONS, *NETWORK_ACTIONS]}
POLICIES = ('ratio', 'information_gain', 'weighted', 'fixed')


class OwnershipError(RuntimeError):
    """The manifest-owned lab can no longer be verified; monitoring must stop."""


class AlreadyRunningError(RuntimeError):
    pass


@dataclass(frozen=True)
class MonitorConfig:
    interval: float = 5.0
    cooldown: float = 30.0
    once: bool = False
    max_cycles: int | None = None
    incidents_path: Path = INCIDENTS_PATH
    confidence_threshold: float = 0.80
    max_attempts: int = 8
    policy: str = 'ratio'
    # The application this watchdog serves; every incident carries it so apps never mix.
    application: str = 'voting-app'

    def __post_init__(self):
        for name in ('interval', 'cooldown', 'confidence_threshold'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f'{name} must be a finite number')
        if not .5 <= self.interval <= 300:
            raise ValueError('interval must be between 0.5 and 300 seconds')
        if self.cooldown < 0:
            raise ValueError('cooldown must be nonnegative')
        if not 0 < self.confidence_threshold <= 1:
            raise ValueError('confidence_threshold must be in (0, 1]')
        for name in ('max_attempts', 'max_cycles'):
            value = getattr(self, name)
            if value is None and name == 'max_cycles':
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < (0 if name == 'max_attempts' else 1):
                raise ValueError(f'{name} must be a {"nonnegative" if name == "max_attempts" else "positive"} integer')
        if self.policy not in POLICIES:
            raise ValueError('Unknown policy')


def is_owned_event(event: dict[str, Any], container_ids, network_ids) -> bool:
    """True for a normalized event about an owned container, or an owned network and owned container."""
    if event['type'] == 'container':
        return event['actor_id'] in container_ids
    if event['type'] == 'network':
        return event['actor_id'] in network_ids and event['attributes'].get('container') in container_ids
    return False


def normalize_event(event: dict[str, Any]) -> dict[str, Any]:
    actor = event.get('Actor') or {}
    return {'type': event.get('Type'), 'action': event.get('Action'), 'actor_id': actor.get('ID'),
            'attributes': dict(actor.get('Attributes') or {}), 'time': event.get('time'),
            'time_nano': event.get('timeNano')}


@contextmanager
def single_instance(path: str | Path = LOCK_PATH):
    """Hold an exclusive advisory lock for the lifetime of one watchdog."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a')
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise AlreadyRunningError(f'Another watchdog holds {path}') from error
        yield path
    finally:
        handle.close()


@dataclass
class _State:
    previous: dict[str, dict[str, Any]] | None = None
    expected_networks: dict[str, tuple[str, ...]] = field(default_factory=dict)
    cursor: float = 0.0
    last_key: tuple | None = None
    last_trigger: float = -math.inf
    suppressed: int = 0
    incidents: int = 0
    cycles: int = 0


class Monitor:
    def __init__(self, client, lab, *, config: MonitorConfig | None = None,
                 dispatch: Callable | None = None, explain: Callable | None = None,
                 follow_up: Callable | None = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                 log: Callable[[str], None] = lambda message: None):
        self.client = client
        self.lab = lab
        self.config = config or MonitorConfig()
        self._dispatch = dispatch
        self._explain = explain
        # Optional agent follow-up (backend.daemon.agent_follow_up); None keeps the watchdog model-free.
        self.follow_up = follow_up
        self.clock = clock
        self.sleep = sleep
        self.log = log
        self.state = _State()
        self.stop_requested = False
        self.container_ids: dict[str, str] = {}
        self.network_ids: dict[str, str] = {}

    # Tool access is imported lazily: backend.tools imports this package's incident log.
    def dispatch(self, name, arguments=None):
        if self._dispatch is None:
            from backend.tools import dispatch
            self._dispatch = dispatch
        return self._dispatch(name, arguments)

    def explain(self):
        if self._explain is None:
            from backend.tools.registry import last_investigation_explanation
            self._explain = last_investigation_explanation
        return self._explain()

    def request_stop(self, *_):
        self.stop_requested = True

    def start(self) -> dict[str, dict[str, Any]]:
        try:
            self.lab.validate_resources()
            services = sorted(self.lab.manifest['services'])
            self.container_ids = {self.lab.owned_container(s).id: s for s in services}
            self.network_ids = {self.lab.owned_network(r).id: r for r in sorted(self.lab.manifest['networks'])}
        except (docker.errors.NotFound, ValueError, KeyError) as error:
            raise OwnershipError(f'Lab ownership check failed: {error}') from error
        fingerprint = self.fingerprint()
        self.state.previous = fingerprint
        self.state.expected_networks = {s: fp['networks'] for s, fp in fingerprint.items()}
        self.state.cursor = self.clock()
        return fingerprint

    def fingerprint(self) -> dict[str, dict[str, Any]]:
        snapshot = {}
        for container_id, service in self.container_ids.items():
            try:
                container = self.lab.owned_container(service)
            except (docker.errors.NotFound, ValueError) as error:
                raise OwnershipError(f'Owned {service} container is no longer verifiable: {error}') from error
            if container.id != container_id:
                raise OwnershipError(f'Owned {service} container identity changed')
            attrs = container.attrs or {}
            state = attrs.get('State') or {}
            attached = (attrs.get('NetworkSettings') or {}).get('Networks') or {}
            snapshot[service] = {
                'status': state.get('Status'),
                'health': (state.get('Health') or {}).get('Status'),
                'started_at': state.get('StartedAt'),
                'restart_count': attrs.get('RestartCount'),
                'networks': tuple(sorted(self.network_ids[n['NetworkID']] for n in attached.values()
                                         if isinstance(n, dict) and n.get('NetworkID') in self.network_ids)),
            }
        return snapshot

    def degraded(self, fingerprint) -> dict[str, list[str]]:
        problems = {}
        for service, fp in fingerprint.items():
            reasons = []
            if fp['status'] != 'running':
                reasons.append(f"status={fp['status']}")
            if fp['health'] == 'unhealthy':
                reasons.append('health=unhealthy')
            missing = sorted(set(self.state.expected_networks.get(service, ())) - set(fp['networks']))
            if missing:
                reasons.append('detached=' + ','.join(missing))
            if reasons:
                problems[service] = reasons
        return problems

    @staticmethod
    def restarted(before, after) -> list[str]:
        if before is None:
            return []
        return sorted(s for s, fp in after.items() if s in before and fp['status'] == 'running' and (
            fp['started_at'] != before[s]['started_at'] or fp['restart_count'] != before[s]['restart_count']))

    def _owned(self, event) -> bool:
        return is_owned_event(event, self.container_ids, self.network_ids)

    def read_events(self, since: float, until: float) -> list[dict[str, Any]]:
        stream = self.client.events(since=since, until=until, decode=True, filters=EVENT_FILTERS)
        try:
            events = [normalize_event(raw) for raw in stream]
        finally:
            close = getattr(stream, 'close', None)
            if close is not None:
                close()
        return [event for event in events if self._owned(event)]

    def cycle(self) -> dict[str, Any] | None:
        since = self.state.cursor
        until = since + self.config.interval
        events = self.read_events(since, until)
        self.state.cursor = until
        current = self.fingerprint()
        before = self.state.previous
        self.state.previous = current
        problems = self.degraded(current)
        restarts = self.restarted(before, current)
        if not problems and not restarts:
            if self.state.last_key is not None:
                self.log('Lab recovered; investigation guard reset.')
            self.state.last_key = None
            return None
        if not events and current == before:
            return None
        return self._guarded_trigger(events, before, current, problems, restarts,
                                     'docker_event' if events else 'state_poll')

    def _guarded_trigger(self, events, before, current, problems, restarts, reason):
        key = (tuple(sorted((s, tuple(r)) for s, r in problems.items())), tuple(restarts))
        now = self.clock()
        if key == self.state.last_key and now - self.state.last_trigger < self.config.cooldown:
            self.state.suppressed += 1
            return None
        return self.trigger(events, before, current, problems, restarts, reason, key, now)

    def trigger(self, events, before, current, problems, restarts, reason, key, now):
        lab_status = self.dispatch('list_services', {})
        investigation = self.dispatch('run_investigation', {
            'policy': self.config.policy, 'confidence_threshold': self.config.confidence_threshold,
            'max_attempts': self.config.max_attempts})
        trace = self.explain() if investigation.ok else None
        agent_run = (self.follow_up(investigation.data or {}, problems, restarts)
                     if self.follow_up is not None else None)
        record = {
            'schema_version': SCHEMA_VERSION,
            'incident_id': uuid.uuid4().hex,
            'application': self.config.application,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'trigger_event': {'reason': reason, 'events': events, 'degraded': problems, 'restarted': restarts,
                              'fingerprint_before': before, 'fingerprint_after': current,
                              'suppressed_repeats': self.state.suppressed},
            'lab_status': lab_status.model_dump(mode='json'),
            'investigation_result': investigation.model_dump(mode='json'),
            'trace': trace,
        }
        if agent_run is not None:
            record['agent_run'] = agent_run
        append_incident(record, self.config.incidents_path)
        self.state.last_key = key
        self.state.last_trigger = now
        self.state.suppressed = 0
        self.state.incidents += 1
        data = investigation.data or {}
        self.log(f"Incident ({reason}): degraded={problems or '-'} restarted={restarts or '-'} -> "
                 f"{data.get('decision', 'tool error')} {data.get('diagnosed_hypothesis') or ''}".rstrip())
        return record

    def run(self) -> dict[str, int]:
        initial = self.start()
        problems = self.degraded(initial)
        if problems:
            self._guarded_trigger([], None, initial, problems, [], 'degraded_at_startup')
        limit = 1 if self.config.once else self.config.max_cycles
        while not self.stop_requested and (limit is None or self.state.cycles < limit):
            try:
                self.cycle()
            except OwnershipError:
                raise
            except docker.errors.DockerException as error:
                self.log(f'Docker unavailable; retrying: {error}')
                self.sleep(min(self.config.interval, 5.0))
            self.state.cycles += 1
        return {'cycles': self.state.cycles, 'incidents': self.state.incidents,
                'suppressed': self.state.suppressed}


@contextmanager
def stop_on_signals(monitor: Monitor):
    """Route SIGINT/SIGTERM to a graceful stop; the current events window ends within one interval."""
    previous = {sig: signal.signal(sig, monitor.request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
