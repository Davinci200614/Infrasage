"""The friendly launcher must preserve target ownership and fault visibility."""
import json
from unittest.mock import MagicMock

import pytest
from scripts import launch_voting_app as launcher


@pytest.fixture
def environment(tmp_path, monkeypatch):
    lab_dir = tmp_path / 'lab'
    lab_dir.mkdir()
    (lab_dir / 'voting-app-manifest.json').write_text(json.dumps({}))
    monkeypatch.setattr(launcher, 'ROOT', tmp_path)
    client = MagicMock()
    monkeypatch.setattr(launcher.docker, 'from_env', lambda **kwargs: client)
    lab = MagicMock()
    monkeypatch.setattr(launcher, 'VotingAppLab', lambda *args: lab)
    lab.owned_network.return_value.id = 'network-id'
    redis = MagicMock()
    redis.id = 'redis-id'
    redis.attrs = {'NetworkSettings': {'Networks': {
        'actual-network': {'NetworkID': 'network-id', 'IPAddress': '172.20.0.2'}}}}
    containers = {'redis': redis}
    for name in ('worker', 'db', 'vote', 'result'):
        containers[name] = MagicMock(id=f'{name}-id', attrs={'NetworkSettings': {'Networks': {}}})
    containers['db'].attrs = {'NetworkSettings': {'Networks': {
        'db-network': {'NetworkID': 'network-id', 'IPAddress': '172.18.0.2'}}}}
    lab.owned_container.side_effect = containers.__getitem__
    lab.service_url.side_effect = lambda name: f'http://127.0.0.1:{8080 if name == "vote" else 8081}'
    client.images.get.return_value.id = 'sha256:helper'
    client.images.get.return_value.attrs = {'Config': {'Labels': {
        'org.infrasage.tcp-probe': 'v1',
        'org.infrasage.tcp-probe.sha256': launcher.helper_source_sha()}}}
    execute = MagicMock(return_value=0)
    monkeypatch.setattr(launcher, 'investigate', execute)
    return client, lab, execute


EXTENDED = ['--db-id', 'db-id', '--vote-id', 'vote-id', '--result-id', 'result-id',
            '--redis-tier-id', 'network-id', '--db-tier-id', 'network-id', '--db-host', '172.18.0.2',
            '--vote-url', 'http://127.0.0.1:8080', '--result-url', 'http://127.0.0.1:8081']


def test_investigate_preserves_fault_and_resolves_owned_targets(environment):
    client, lab, execute = environment
    assert launcher.main(['investigate']) == 0
    lab.validate_resources.assert_called_once()
    lab.verify_baseline.assert_not_called()
    assert execute.call_args.args[0] == [
        '--redis-id', 'redis-id', '--worker-id', 'worker-id',
        '--redis-host', '172.20.0.2', '--redis-port', '6379',
        '--helper-image', 'sha256:helper', *EXTENDED]
    client.close.assert_called_once()


def test_stopped_frontend_and_db_omit_their_endpoints(environment):
    client, lab, execute = environment
    lab.service_url.side_effect = lambda name: (_ for _ in ()).throw(ValueError('not published'))
    lab.owned_container('db').attrs = {'NetworkSettings': {'Networks': {}}}
    assert launcher.main(['investigate']) == 0
    forwarded = execute.call_args.args[0]
    assert '--db-id' in forwarded
    assert not {'--db-host', '--vote-url', '--result-url'} & set(forwarded)


def test_start_requires_successful_baseline(environment):
    client, lab, execute = environment
    lab.verify_baseline.side_effect = TimeoutError('unhealthy')
    assert launcher.main(['start']) == 1
    execute.assert_not_called()
    client.close.assert_called_once()


def test_ownership_failure_prevents_diagnostics(environment):
    client, lab, execute = environment
    lab.validate_resources.side_effect = ValueError('ownership mismatch')
    assert launcher.main(['investigate']) == 1
    execute.assert_not_called()
    client.images.get.assert_not_called()
    client.close.assert_called_once()


def test_stale_helper_still_runs_runtime_diagnostic(environment, capsys):
    client, lab, execute = environment
    client.images.get.return_value.attrs = {'Config': {'Labels': {}}}
    assert launcher.main(['investigate']) == 0
    reason = 'TCP probe image is outdated. Run ./infrasage.sh setup to rebuild it.'
    execute.assert_called_once_with([
        '--redis-id', 'redis-id', '--worker-id', 'worker-id',
        '--runtime-only', '--tcp-skip-reason', reason, *EXTENDED])
    assert reason in capsys.readouterr().out


def test_start_verifies_vote_before_investigation(environment):
    client, lab, execute = environment
    execute.side_effect = lambda args: 0 if lab.verify_baseline.call_count == 1 else 1
    assert launcher.main(['start']) == 0
    lab.verify_baseline.assert_called_once()
    execute.assert_called_once()
    client.close.assert_called_once()


def test_status_does_not_require_helper_or_run_investigation(environment):
    client, lab, execute = environment
    lab.manifest = {'services': {'redis': 'redis-id', 'worker': 'worker-id'}}
    assert launcher.main(['status']) == 0
    client.images.get.assert_not_called()
    lab.verify_baseline.assert_not_called()
    execute.assert_not_called()
    client.close.assert_called_once()


def test_docker_connection_failure_is_readable(environment, monkeypatch, capsys):
    def unavailable(**kwargs):
        raise launcher.docker.errors.DockerException('Docker unavailable')

    monkeypatch.setattr(launcher.docker, 'from_env', unavailable)
    assert launcher.main(['investigate']) == 1
    assert 'Launcher failed: Docker unavailable' in capsys.readouterr().err


def test_missing_redis_endpoint_still_runs_runtime_diagnostic(environment, capsys):
    client, lab, execute = environment
    lab.owned_container('redis').attrs['NetworkSettings']['Networks'] = {}
    assert launcher.main(['investigate']) == 0
    reason = 'Redis has no current IP on its owned network.'
    # The helper is still resolved: the extended TCP probes to db can run without Redis.
    execute.assert_called_once_with([
        '--redis-id', 'redis-id', '--worker-id', 'worker-id',
        '--runtime-only', '--tcp-skip-reason', reason, '--helper-image', 'sha256:helper', *EXTENDED])
    assert reason in capsys.readouterr().out
    lab.verify_baseline.assert_not_called()
    client.close.assert_called_once()


def test_missing_helper_still_runs_runtime_diagnostic(environment, capsys):
    client, lab, execute = environment
    client.images.get.side_effect = launcher.docker.errors.ImageNotFound('missing')
    assert launcher.main(['investigate']) == 0
    reason = 'TCP probe image is missing. Run ./infrasage.sh setup to build it.'
    execute.assert_called_once_with([
        '--redis-id', 'redis-id', '--worker-id', 'worker-id',
        '--runtime-only', '--tcp-skip-reason', reason, *EXTENDED])
    assert reason in capsys.readouterr().out
    client.images.get.assert_called_once_with('infrasage-tcp-probe:phase2b1')
    client.close.assert_called_once()


def test_ambiguous_network_identity_is_rejected(environment):
    client, lab, execute = environment
    lab.owned_container('redis').attrs['NetworkSettings']['Networks'] = {
        name: {'NetworkID': 'network-id', 'IPAddress': ip}
        for name, ip in [('first', '172.20.0.2'), ('second', '172.20.0.3')]}
    assert launcher.main(['investigate']) == 1
    execute.assert_not_called()
    client.images.get.assert_not_called()


def test_investigate_forwards_only_validated_stopping_overrides(environment):
    client, lab, execute = environment
    assert launcher.main(['investigate', '--confidence-threshold', '0.95', '--max-attempts', '4',
                          '--policy', 'information_gain']) == 0
    assert execute.call_args.args[0][-6:] == [
        '--max-attempts', '4', '--confidence-threshold', '0.95', '--policy', 'information_gain']


def test_legacy_option_spellings_are_normalized(environment):
    client, lab, execute = environment
    assert launcher.main(['investigate', '--confidence', '0.9', '--max-tests', '3']) == 0
    assert execute.call_args.args[0][-4:] == ['--max-attempts', '3', '--confidence-threshold', '0.9']


@pytest.mark.parametrize('extra', [
    ['--confidence-threshold', '0'], ['--confidence-threshold', '1.5'], ['--max-attempts', '-1'],
    ['--max-attempts', 'many'], ['--policy', 'random'], ['--redis-id', 'foreign-container'],
])
def test_invalid_or_target_overrides_are_rejected_before_docker(environment, extra):
    client, lab, execute = environment
    with pytest.raises(SystemExit) as raised:
        launcher.main(['investigate', *extra])
    assert raised.value.code == 2
    lab.validate_resources.assert_not_called()
    execute.assert_not_called()


def test_status_rejects_investigation_options(environment):
    client, lab, execute = environment
    with pytest.raises(SystemExit):
        launcher.main(['status', '--max-attempts', '3'])
    execute.assert_not_called()


def test_stop_removes_the_owned_lab_and_manifest(environment, monkeypatch):
    client, lab, execute = environment
    manifest_path = launcher.ROOT / 'lab' / 'voting-app-manifest.json'
    manifest_path.write_text(json.dumps({'project': 'p', 'token': 't', 'images': {}}))
    calls = []
    monkeypatch.setattr(launcher.subprocess, 'run',
                        lambda command, **kwargs: calls.append(command))
    assert launcher.main(['stop']) == 0
    lab.validate_resources.assert_called_once()
    assert calls[0][-3:] == ['down', '-v', '--remove-orphans']
    assert not manifest_path.exists()
    client.images.get.assert_not_called()
    execute.assert_not_called()
    client.close.assert_called_once()


def test_stop_rejects_investigation_options(environment):
    client, lab, execute = environment
    with pytest.raises(SystemExit):
        launcher.main(['stop', '--max-attempts', '3'])
    execute.assert_not_called()
