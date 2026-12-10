"""Offline watchdog checks: mocked Docker events, lab state and tool dispatch."""
import json
import os
import signal
from unittest.mock import MagicMock, Mock

import docker
import pytest

from backend.daemon import incidents
from backend.daemon.monitor import (
    CONTAINER_ACTIONS, EVENT_FILTERS, AlreadyRunningError, Monitor, MonitorConfig, OwnershipError,
    single_instance, stop_on_signals,
)
from backend.tools.schemas import ToolResult
from lab.apps import voting_app as voting_app_module
from scripts import watch_voting_app

SERVICES = ('db', 'redis', 'result', 'vote', 'worker')
ATTACHMENTS = {'db': ('db-tier',), 'redis': ('redis-tier',), 'result': ('db-tier', 'ui-tier'),
               'vote': ('redis-tier', 'ui-tier'), 'worker': ('db-tier', 'redis-tier')}
HEALTHCHECKED = ('db', 'redis')
FORBIDDEN_LAB_CALLS = ('inject', 'restore', 'verify_baseline', 'run_scenario', 'redis_command')
FORBIDDEN_CONTAINER_CALLS = ('start', 'stop', 'restart', 'kill', 'remove', 'exec_run', 'pause')
TRACE = {'source': 'last_investigation', 'decision': 'ABSTAIN', 'steps': []}


def cid(service):
    return f'c-{service}'


def nid(role):
    return f'n-{role}'


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class FakeClient:
    """Replays one scripted list of raw events per events() window."""

    def __init__(self, windows=()):
        self.windows = list(windows)
        self.calls = []

    def events(self, **kwargs):
        self.calls.append(kwargs)
        window = self.windows.pop(0) if self.windows else []
        if isinstance(window, Exception):
            raise window
        if callable(window):
            window = window()
        return iter(window)


def event(service, action, *, kind='container', network=None):
    if kind == 'network':
        return {'Type': 'network', 'Action': action, 'time': 1,
                'Actor': {'ID': nid(network), 'Attributes': {'container': cid(service), 'name': network}}}
    return {'Type': 'container', 'Action': action, 'time': 1, 'timeNano': 1,
            'Actor': {'ID': cid(service), 'Attributes': {'name': service}}}


@pytest.fixture
def lab():
    lab = MagicMock()
    lab.manifest = {'services': {s: cid(s) for s in SERVICES},
                    'networks': {r: nid(r) for r in ('db-tier', 'redis-tier', 'ui-tier')}, 'token': 'tok'}
    containers = {}
    for service in SERVICES:
        state = {'Status': 'running', 'StartedAt': 't0'}
        if service in HEALTHCHECKED:
            state['Health'] = {'Status': 'healthy'}
        container = MagicMock()
        container.id = cid(service)
        container.attrs = {'State': state, 'RestartCount': 0, 'NetworkSettings': {'Networks': {
            f'proj_{role}': {'NetworkID': nid(role)} for role in ATTACHMENTS[service]}}}
        containers[service] = container
    lab.containers = containers
    lab.owned_container.side_effect = lambda service: containers[service]
    lab.owned_network.side_effect = lambda role: MagicMock(id=nid(role))
    return lab


@pytest.fixture
def dispatch():
    def call(name, arguments=None):
        if name == 'list_services':
            return ToolResult(ok=True, tool=name, data={'services': {}})
        return ToolResult(ok=True, tool=name, data={'decision': 'ABSTAIN', 'diagnosed_hypothesis': None,
                                                    'arguments': arguments})
    return Mock(side_effect=call)


@pytest.fixture
def make_monitor(lab, dispatch, tmp_path):
    def build(windows=(), clock=None, **config):
        config.setdefault('incidents_path', tmp_path / 'incidents.jsonl')
        client = FakeClient(windows)
        monitor = Monitor(client, lab, config=MonitorConfig(**config), dispatch=dispatch,
                          explain=lambda: dict(TRACE), clock=clock or FakeClock(), sleep=Mock())
        return monitor, client
    return build


def records(monitor):
    path = monitor.config.incidents_path
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def investigations(dispatch):
    return [c for c in dispatch.call_args_list if c.args[0] == 'run_investigation']


def assert_read_only(lab):
    for name in FORBIDDEN_LAB_CALLS:
        getattr(lab, name).assert_not_called()
    for container in lab.containers.values():
        for name in FORBIDDEN_CONTAINER_CALLS:
            getattr(container, name).assert_not_called()


def test_event_filters_cover_lifecycle_health_and_network_detach(make_monitor):
    monitor, client = make_monitor(once=True, interval=2)
    monitor.run()
    call = client.calls[0]
    assert call['filters'] == EVENT_FILTERS
    assert set(call['filters']['type']) == {'container', 'network'}
    assert {'die', 'restart', 'health_status', 'disconnect'} <= set(call['filters']['event'])
    assert not any(action.startswith('exec') for action in call['filters']['event'])
    assert call['decode'] is True and call['until'] - call['since'] == 2


def test_healthy_lab_once_writes_nothing(make_monitor, dispatch, lab):
    monitor, _ = make_monitor(once=True)
    assert monitor.run() == {'cycles': 1, 'incidents': 0, 'suppressed': 0}
    dispatch.assert_not_called()
    assert records(monitor) == []
    assert_read_only(lab)


def test_foreign_and_noise_events_do_not_trigger(make_monitor, dispatch):
    foreign = event('redis', 'die')
    foreign['Actor']['ID'] = 'not-owned'
    foreign_net = event('worker', 'disconnect', kind='network', network='redis-tier')
    foreign_net['Actor']['ID'] = 'n-foreign'
    noise = [foreign, foreign_net, event('redis', 'health_status: healthy'), event('redis', 'start')]
    monitor, _ = make_monitor([noise], once=True)
    monitor.run()
    dispatch.assert_not_called()


def test_container_exit_triggers_one_investigation_and_record(make_monitor, dispatch, lab):
    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, _ = make_monitor([die], once=True)
    assert monitor.run()['incidents'] == 1
    runs = investigations(dispatch)
    assert len(runs) == 1
    assert runs[0].args[1] == {'policy': 'ratio', 'confidence_threshold': 0.8, 'max_attempts': 8}
    [record] = records(monitor)
    assert {'timestamp', 'trigger_event', 'lab_status', 'investigation_result'} <= set(record)
    assert record['schema_version'] == incidents.SCHEMA_VERSION
    assert record['trigger_event']['reason'] == 'docker_event'
    assert record['trigger_event']['degraded'] == {'redis': ['status=exited']}
    assert record['trigger_event']['events'][0]['action'] == 'die'
    assert record['lab_status']['ok'] and record['investigation_result']['data']['decision'] == 'ABSTAIN'
    assert record['trace'] == TRACE
    assert_read_only(lab)


def test_network_disconnect_triggers_before_worker_exits(make_monitor, dispatch, lab):
    def detach():
        del lab.containers['worker'].attrs['NetworkSettings']['Networks']['proj_redis-tier']
        return [event('worker', 'disconnect', kind='network', network='redis-tier')]
    monitor, _ = make_monitor([detach], once=True)
    monitor.run()
    assert len(investigations(dispatch)) == 1
    assert records(monitor)[0]['trigger_event']['degraded'] == {'worker': ['detached=redis-tier']}
    assert lab.containers['worker'].attrs['State']['Status'] == 'running'


def test_unhealthy_transition_triggers(make_monitor, dispatch, lab):
    def unhealthy():
        lab.containers['db'].attrs['State']['Health']['Status'] = 'unhealthy'
        return [event('db', 'health_status: unhealthy')]
    monitor, _ = make_monitor([unhealthy], once=True)
    monitor.run()
    assert records(monitor)[0]['trigger_event']['degraded'] == {'db': ['health=unhealthy']}


def test_identical_failure_is_suppressed_within_cooldown_then_retriggers(make_monitor, dispatch, lab):
    clock = FakeClock()

    def flap(advance):
        def window():
            clock.now += advance
            lab.containers['redis'].attrs['State'].update(Status='exited')
            return [event('redis', 'die')]
        return window
    monitor, _ = make_monitor([flap(0), flap(5), flap(5), flap(30)], clock=clock, max_cycles=4, cooldown=30)
    summary = monitor.run()
    assert summary['incidents'] == 2
    assert len(investigations(dispatch)) == 2
    assert [r['trigger_event']['suppressed_repeats'] for r in records(monitor)] == [0, 2]


def test_different_failure_triggers_immediately(make_monitor, dispatch, lab):
    def redis_down():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]

    def worker_down():
        lab.containers['worker'].attrs['State'].update(Status='exited')
        return [event('worker', 'die')]
    monitor, _ = make_monitor([redis_down, worker_down], max_cycles=2, cooldown=300)
    monitor.run()
    assert len(investigations(dispatch)) == 2


def test_persisting_failure_without_new_signal_does_not_retrigger(make_monitor, dispatch, lab):
    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, _ = make_monitor([die, [], []], max_cycles=3, cooldown=0)
    monitor.run()
    assert len(investigations(dispatch)) == 1


def test_restart_detected_by_poll_without_event(make_monitor, dispatch, lab):
    def silent_restart():
        lab.containers['worker'].attrs['State']['StartedAt'] = 't1'
        return []
    monitor, _ = make_monitor([silent_restart], once=True)
    monitor.run()
    [record] = records(monitor)
    assert record['trigger_event']['reason'] == 'state_poll'
    assert record['trigger_event']['restarted'] == ['worker']
    assert record['trigger_event']['degraded'] == {}


def test_recovery_does_not_investigate_and_resets_guard(make_monitor, dispatch, lab):
    clock = FakeClock()

    def down():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]

    def up():
        lab.containers['redis'].attrs['State'].update(Status='running')
        return [event('redis', 'start')]
    monitor, _ = make_monitor([down, up, down], clock=clock, max_cycles=3, cooldown=300)
    monitor.run()
    assert len(investigations(dispatch)) == 2


def test_degraded_at_startup_triggers_once(make_monitor, dispatch, lab):
    lab.containers['worker'].attrs['State'].update(Status='exited')
    monitor, _ = make_monitor([[]], once=True)
    monitor.run()
    assert len(investigations(dispatch)) == 1
    assert records(monitor)[0]['trigger_event']['reason'] == 'degraded_at_startup'


def test_startup_ownership_failure_dispatches_nothing(make_monitor, dispatch, lab):
    lab.validate_resources.side_effect = ValueError('Resource ownership labels do not match this lab')
    monitor, client = make_monitor(once=True)
    with pytest.raises(OwnershipError):
        monitor.run()
    dispatch.assert_not_called()
    assert client.calls == []


def test_recreated_container_mid_run_stops_monitoring(make_monitor, dispatch, lab):
    def recreate():
        lab.containers['worker'].id = 'c-recreated'
        return []
    monitor, _ = make_monitor([recreate], max_cycles=3)
    with pytest.raises(OwnershipError):
        monitor.run()
    dispatch.assert_not_called()


def test_docker_error_backs_off_and_retries(make_monitor, dispatch, lab):
    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, client = make_monitor([docker.errors.APIError('daemon restarting'), die], max_cycles=2, interval=2)
    summary = monitor.run()
    monitor.sleep.assert_called_once_with(2)
    assert summary == {'cycles': 2, 'incidents': 1, 'suppressed': 0}
    assert client.calls[0]['since'] == client.calls[1]['since']


def test_tool_failure_is_recorded_without_trace(make_monitor, dispatch, lab):
    dispatch.side_effect = lambda name, arguments=None: ToolResult(ok=False, tool=name, error='Docker unavailable')

    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, _ = make_monitor([die], once=True)
    monitor.run()
    [record] = records(monitor)
    assert record['investigation_result'] == {'ok': False, 'tool': 'run_investigation', 'data': None,
                                              'error': 'Docker unavailable', 'warnings': []}
    assert record['trace'] is None
    assert len(record['incident_id']) == 32


def test_max_cycles_bounds_the_loop(make_monitor):
    monitor, client = make_monitor(max_cycles=3)
    assert monitor.run()['cycles'] == 3
    assert len(client.calls) == 3
    assert [c['since'] for c in client.calls] == [1000.0, 1005.0, 1010.0]


def test_sigterm_stops_after_current_cycle(make_monitor):
    def terminate():
        os.kill(os.getpid(), signal.SIGTERM)
        return []
    monitor, client = make_monitor([terminate, [], []])
    previous = signal.getsignal(signal.SIGTERM)
    with stop_on_signals(monitor):
        summary = monitor.run()
    assert summary['cycles'] == 1 and len(client.calls) == 1
    assert signal.getsignal(signal.SIGTERM) is previous


def test_single_instance_lock_blocks_second_watchdog(tmp_path):
    lock = tmp_path / 'daemon.lock'
    with single_instance(lock):
        with pytest.raises(AlreadyRunningError):
            with single_instance(lock):
                pass
    with single_instance(lock):
        pass


@pytest.mark.parametrize('kwargs', [
    {'interval': .1}, {'interval': 301}, {'cooldown': -1}, {'interval': float('nan')},
    {'confidence_threshold': 0}, {'max_attempts': -1}, {'max_attempts': True}, {'max_cycles': 0},
    {'policy': 'random'},
])
def test_config_rejects_invalid_values(kwargs):
    with pytest.raises(ValueError):
        MonitorConfig(**kwargs)


def test_latest_incident_skips_truncated_line_and_handles_missing(tmp_path):
    path = tmp_path / 'nested' / 'incidents.jsonl'
    assert incidents.latest_incident(path) is None
    incidents.append_incident({'timestamp': 'a'}, path)
    incidents.append_incident({'timestamp': 'b', 'value': 1}, path)
    with path.open('a') as handle:
        handle.write('\n{"timestamp": "c", "trunc')
    assert incidents.latest_incident(path) == {'timestamp': 'b', 'value': 1, 'incident_id': 'line-2'}
    incidents.append_incident({'timestamp': 'd', 'incident_id': 'ab' * 16}, path)
    assert [r['incident_id'] for r in incidents.read_incidents(path)] == ['line-1', 'line-2', 'ab' * 16]
    with pytest.raises(ValueError):
        incidents.append_incident({'bad': float('nan')}, path)


def test_container_actions_exclude_exec_noise():
    assert not any(action.startswith('exec') for action in CONTAINER_ACTIONS)


# --- scripts/watch_voting_app.py ---

def test_watch_cli_defaults():
    args = watch_voting_app.parse_args([])
    assert (args.interval, args.cooldown, args.once, args.max_cycles) == (5.0, 30.0, False, None)
    assert (args.confidence_threshold, args.max_attempts, args.policy) == (0.80, 8, 'ratio')


@pytest.mark.parametrize('argv', [
    ['--interval', '0.1'], ['--interval', 'fast'], ['--cooldown', '-5'], ['--max-cycles', '0'],
    ['--once', '--max-cycles', '2'], ['--confidence-threshold', '1.5'], ['--max-attempts', '-1'],
    ['--policy', 'random'], ['--allow-fault-injection'],
])
def test_watch_cli_rejects_invalid_arguments(argv):
    with pytest.raises(SystemExit) as raised:
        watch_voting_app.parse_args(argv)
    assert raised.value.code == 2


def test_watch_cli_requires_manifest(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(voting_app_module, 'MANIFEST_PATH', tmp_path / 'absent.json')
    monkeypatch.setattr(voting_app_module.docker, 'from_env', Mock(side_effect=AssertionError('no docker')))
    assert watch_voting_app.main(['--once']) == 1
    assert 'No Voting App manifest' in capsys.readouterr().err


def test_watch_cli_runs_monitor_and_reports_ownership_failure(tmp_path, monkeypatch, capsys):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{}')
    monkeypatch.setattr(voting_app_module, 'MANIFEST_PATH', manifest)
    monkeypatch.setattr(watch_voting_app, 'LOCK_PATH', tmp_path / 'daemon.lock')
    client = MagicMock()
    monkeypatch.setattr(voting_app_module.docker, 'from_env', lambda **kwargs: client)
    lab = MagicMock()
    lab.validate_resources.side_effect = ValueError('ownership mismatch')
    monkeypatch.setattr(voting_app_module, 'VotingAppLab', lambda *args: lab)
    assert watch_voting_app.main(['--once', '--incidents', str(tmp_path / 'i.jsonl')]) == 1
    assert 'ownership mismatch' in capsys.readouterr().err
    client.close.assert_called_once()
    assert not (tmp_path / 'i.jsonl').exists()


def test_agent_follow_up_is_stored_on_the_incident_and_changes_nothing_else(make_monitor, dispatch, lab):
    from backend.daemon.agent_follow_up import incident_question, make_follow_up
    from backend.tools.incident_tools import _agent_summary

    agent = Mock()
    agent.health.return_value = {'mode': 'llm'}
    agent.chat.return_value = {'mode': 'llm', 'reply': '**Verdict:** redis is stopped.\n\n### Evidence\n- x',
                               'rounds': [{'decision': 'DIAGNOSED'}],
                               'tool_calls': [{'name': 'run_investigation', 'label': 'Run investigation', 'summary': 's',
                                               'layer': 'inference', 'ok': True, 'duration_ms': 9,
                                               'result': {'data': 'not stored'}}]}

    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, _ = make_monitor([die], once=True)
    monitor.follow_up = make_follow_up(agent)
    assert monitor.run()['incidents'] == 1
    [record] = records(monitor)
    run = record['agent_run']
    question = incident_question({'redis': ['status=exited']}, [], {'decision': 'ABSTAIN', 'diagnosed_hypothesis': None})
    agent.chat.assert_called_once_with(question, include_context=True)
    assert 'redis status exited' in question and 'ABSTAIN' in question
    assert run['reply'].startswith('**Verdict:**') and run['rounds'] == [{'decision': 'DIAGNOSED'}]
    assert run['steps'] == [{'name': 'run_investigation', 'label': 'Run investigation', 'summary': 's',
                             'layer': 'inference', 'ok': True, 'duration_ms': 9}]
    # The watchdog's own verdict is untouched, and it still ran exactly one investigation itself.
    assert record['investigation_result']['data']['decision'] == 'ABSTAIN' and len(investigations(dispatch)) == 1
    assert _agent_summary(run) == {'status': 'answered', 'run_id': run['run_id'], 'verdict': 'Verdict: redis is stopped.',
                                   'rounds': 1, 'steps': 1}
    assert_read_only(lab)


@pytest.mark.parametrize('health, chat, expected', [
    ({'mode': 'offline_fallback'}, None, {'skipped': 'no LLM provider is configured, so no agent run'}),
    ({'mode': 'llm'}, RuntimeError('provider down'), {'error': 'RuntimeError: provider down'}),
])
def test_agent_follow_up_never_blocks_the_incident(health, chat, expected):
    from backend.daemon.agent_follow_up import make_follow_up
    from backend.tools.incident_tools import _agent_summary

    agent = Mock()
    agent.health.return_value = health
    agent.chat.side_effect = chat
    result = make_follow_up(agent)({}, {'worker': ['status=exited']}, [])
    assert result == expected
    if chat is None:
        agent.chat.assert_not_called()
    assert _agent_summary(result)['status'] == ('skipped' if 'skipped' in expected else 'failed')


def test_without_a_follow_up_the_record_has_no_agent_run(make_monitor, lab):
    def die():
        lab.containers['redis'].attrs['State'].update(Status='exited')
        return [event('redis', 'die')]
    monitor, _ = make_monitor([die], once=True)
    monitor.run()
    assert 'agent_run' not in records(monitor)[0]
