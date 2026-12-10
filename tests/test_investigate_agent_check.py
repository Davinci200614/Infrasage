"""The twin bridge's agent check: the assess_investigation HEALTHY rule, without a model."""
from types import SimpleNamespace

from backend.api import investigate as bridge
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.tools.diagnosis import healthy_refuters
from lab.voting_app_diagnostics import VOTING_APP_CATALOGUE_DIR
from lab.voting_app_probes import LIVE_PROBES


def _observation(test_id, outcome, status='completed'):
    return SimpleNamespace(test_identifier=test_id, observed_outcome=outcome, execution_status=status)


def _live(observations, beliefs, diagnosed):
    return SimpleNamespace(result=SimpleNamespace(observations=observations, final_beliefs=beliefs,
                                                  diagnosed_hypothesis=diagnosed))


def test_a_healthy_round_runs_every_unused_refuter_from_its_posterior(monkeypatch):
    loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    first = _live([_observation('redis_runtime_state', 'running'),
                   _observation('worker_runtime_state', 'running'),
                   _observation('vote_http_check', 'error', status='failed')],
                  {'no_fault': .85, 'other_unknown': .15}, 'no_fault')
    config = SimpleNamespace(test_ids=tuple(LIVE_PROBES))
    calls = {}

    def fake_run(catalogues, manager, configuration, policy, stopping, **kwargs):
        calls.update(test_ids=configuration.test_ids, stopping=stopping, **kwargs)
        return _live([_observation('worker_redis_endpoint', 'incorrect')],
                     {'worker_redis_endpoint_wrong': .9, 'no_fault': .1}, 'worker_redis_endpoint_wrong')

    monkeypatch.setattr(bridge, 'run_voting_app_investigation', fake_run)
    monkeypatch.setattr(bridge, 'replace', lambda cfg, **changes: SimpleNamespace(**{**vars(cfg), **changes}))
    check = bridge._agent_check(loaded, object(), config, first, None)

    groups = sorted({loaded.test_metadata[t]['evidence_group'] for t in ('redis_runtime_state', 'worker_runtime_state', 'vote_http_check')})
    expected = [row['test_id'] for row in healthy_refuters(
        loaded, {'excluded_tests': ['redis_runtime_state', 'worker_runtime_state', 'vote_http_check'], 'excluded_groups': groups},
        {'vote_http_check'})]
    assert check['ran'] and check['probes'] == expected and calls['test_ids'] == tuple(expected)
    assert 'worker_redis_endpoint' in expected and 'redis_runtime_state' not in expected
    assert calls['initial_beliefs'] == {'no_fault': .85, 'other_unknown': .15}
    assert calls['excluded_tests'] == ['redis_runtime_state', 'worker_runtime_state', 'vote_http_check']
    assert calls['excluded_groups'] == groups
    # The round may not stop at the threshold before every refuter has reported.
    assert calls['stopping'].minimum_successful_observations == len(expected) == calls['stopping'].max_tests
    assert check['decision'] == 'worker_redis_endpoint_wrong'
    assert check['tests'] == [{'test_id': 'worker_redis_endpoint', 'outcome': 'incorrect', 'execution_status': 'completed'}]


def test_no_unused_refuter_means_no_second_round(monkeypatch):
    loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    every = [_observation(test_id, 'x') for test_id in LIVE_PROBES]
    monkeypatch.setattr(bridge, 'run_voting_app_investigation', lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    check = bridge._agent_check(loaded, object(), SimpleNamespace(test_ids=tuple(LIVE_PROBES)),
                                _live(every, {'no_fault': .99}, 'no_fault'), None)
    assert check == {'ran': False, 'reason': 'no unused bound probe could refute no_fault'}
