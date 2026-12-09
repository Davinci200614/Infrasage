"""assess_investigation: a deterministic critique of a stored investigation, with no lab I/O."""
import pytest

from backend.tools import diagnosis, registry
from backend.tools.store import INVESTIGATIONS

LEADER, RUNNER_UP = 'worker_redis_network_failure', 'worker_process_stopped'


@pytest.fixture(autouse=True)
def empty_store():
    INVESTIGATIONS.clear()
    yield
    INVESTIGATIONS.clear()


def beliefs(**top):
    hypotheses = list(diagnosis._catalogue().initial_prior)
    rest = [h for h in hypotheses if h not in top]
    share = (1.0 - sum(top.values())) / len(rest)
    return {h: top.get(h, share) for h in hypotheses}


def supporting(hypothesis, test_id):
    """The outcome this hypothesis makes most likely, so the observation never contradicts it."""
    row = diagnosis._catalogue().tests[test_id].likelihoods[hypothesis]
    return max(row, key=row.get)


def store(decision, final, observed, failed=(), skipped=(), diagnosed=None):
    observations = [{'test_identifier': test_id, 'observed_outcome': outcome, 'execution_status': 'completed'}
                    for test_id, outcome in observed]
    return INVESTIGATIONS.put({
        'decision': decision, 'reason': 'scripted', 'diagnosed_hypothesis': diagnosed,
        'verified_observations': observations, 'failed_checks': list(failed), 'skipped_checks': list(skipped),
        'investigation': {'result': {'final_beliefs': final, 'observations': observations}},
    })


def assess(identifier=None):
    result = registry.dispatch('assess_investigation', {} if identifier is None else {'investigation_id': identifier})
    assert result.ok, result.error
    return result.data


def test_close_leaders_recommend_a_targeted_refine_without_consumed_probes():
    loaded = diagnosis._catalogue()
    consumed = 'redis_runtime_state'
    identifier = store('ABSTAIN', beliefs(**{LEADER: 0.45, RUNNER_UP: 0.40}),
                       [(consumed, supporting(LEADER, consumed))])
    data = assess(identifier)
    assert data['recommended_action'] == 'refine'
    assert data['leader']['hypothesis'] == LEADER and data['runner_up']['hypothesis'] == RUNNER_UP
    assert data['margin'] == pytest.approx(0.05)
    consumed_group = loaded.test_metadata[consumed]['evidence_group']
    probes = [row['test_id'] for row in data['next_probes']]
    assert probes and consumed not in probes
    assert all(loaded.test_metadata[p]['evidence_group'] != consumed_group for p in probes)
    assert data['suggested_call'] == {'tool': 'run_investigation',
                                      'arguments': {'resume_from': identifier, 'include_tests': probes}}
    # The suggested refine is a valid call for the resume path.
    assert registry.TOOL_REGISTRY['run_investigation'].args_model.model_validate(
        data['suggested_call']['arguments'])


def test_a_clean_healthy_result_is_accepted():
    probe = 'worker_runtime_state'
    identifier = store('HEALTHY', beliefs(no_fault=0.9), [(probe, supporting('no_fault', probe))],
                       diagnosed='no_fault')
    data = assess(identifier)
    assert data['recommended_action'] == 'accept'
    assert data['contradictions'] == [] and data['leader_is_open_world'] is False
    assert data['suggested_call'] is None


def test_an_open_world_leader_asks_to_broaden_the_evidence():
    data = assess(store('ABSTAIN', beliefs(other_unknown=0.9), []))
    assert data['recommended_action'] == 'broaden'
    assert data['leader_is_open_world'] is True
    assert set(data['suggested_call']['tools']) >= {'get_logs', 'get_config_diff'}


def test_an_observation_the_leader_cannot_explain_is_a_contradiction():
    loaded = diagnosis._catalogue()
    test_id, outcome = next(
        (t, o) for t in diagnosis.LIVE_PROBES for o, p in loaded.tests[t].likelihoods[LEADER].items()
        if p < diagnosis.CONTRADICTION_LIKELIHOOD)
    data = assess(store('DIAGNOSED', beliefs(**{LEADER: 0.85}), [(test_id, outcome)], diagnosed=LEADER))
    assert data['recommended_action'] == 'broaden'
    assert data['contradictions'][0]['test_id'] == test_id
    assert data['contradictions'][0]['likelihood_under_leader'] < diagnosis.CONTRADICTION_LIKELIHOOD


def test_nothing_left_to_separate_means_abstain():
    observed = [(probe, supporting(LEADER, probe)) for probe in diagnosis.LIVE_PROBES]
    data = assess(store('ABSTAIN', beliefs(**{LEADER: 0.45, RUNNER_UP: 0.40}), observed))
    assert data['next_probes'] == []
    assert data['recommended_action'] == 'abstain'


def test_collection_failures_are_named_as_not_faults_and_latest_is_default():
    failed = [{'test_id': 'vote_http_check', 'status': 'failed', 'reason': 'timeout'}]
    identifier = store('ABSTAIN', beliefs(**{LEADER: 0.45, RUNNER_UP: 0.40}), [], failed=failed)
    data = assess()
    assert data['investigation_id'] == identifier
    assert data['evidence']['failed'] == 1 and data['evidence']['collection_failures'] == failed
    assert any('not evidence of a fault' in reason for reason in data['reasons'])


def test_missing_or_unknown_investigation_is_reported_as_data():
    assert 'call run_investigation first' in registry.dispatch('assess_investigation', {}).error
    assert 'Unknown or expired' in registry.dispatch(
        'assess_investigation', {'investigation_id': 'a' * 12}).error
    assert not registry.dispatch('assess_investigation', {'investigation_id': 'bad'}).ok


def test_assessment_never_changes_the_stored_posterior():
    final = beliefs(**{LEADER: 0.45, RUNNER_UP: 0.40})
    identifier = store('ABSTAIN', dict(final), [])
    assess(identifier)
    assert INVESTIGATIONS.get(identifier)['investigation']['result']['final_beliefs'] == final
