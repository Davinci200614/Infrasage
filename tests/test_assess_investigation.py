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


def healthy_beliefs():
    return beliefs(no_fault=0.85)


def test_healthy_with_unused_refuting_probes_is_refined_with_all_of_them():
    probe = 'worker_runtime_state'
    identifier = store('HEALTHY', healthy_beliefs(), [(probe, supporting('no_fault', probe))],
                       skipped=[{'test_id': 'worker_redis_connectivity', 'reason': 'Redis has no current IP'},
                                {'test_id': 'worker_process_state', 'reason': 'scripted'}],
                       failed=[{'test_id': 'host_disk_pressure', 'status': 'failed', 'reason': 'x'}],
                       diagnosed='no_fault')
    data = assess(identifier)
    assert data['recommended_action'] == 'refine'
    unchecked = [row['test_id'] for row in data['healthy_unchecked_probes']]
    # The frozen-worker probe is reachable only through the open-world row.
    assert 'worker_process_state' in unchecked
    assert next(r for r in data['healthy_unchecked_probes']
                if r['test_id'] == 'worker_process_state')['could_reveal'] == 'other_unknown'
    assert 'worker_redis_endpoint' in unchecked
    # Consumed, unbindable and failed probes are not asked for again.
    assert probe not in unchecked and 'worker_redis_connectivity' not in unchecked
    assert 'host_disk_pressure' not in unchecked
    arguments = data['suggested_call']['arguments']
    assert arguments == {'resume_from': identifier, 'include_tests': unchecked,
                         'run_all_included': True, 'max_attempts': len(unchecked)}
    assert registry.TOOL_REGISTRY['run_investigation'].args_model.model_validate(arguments)


def test_healthy_after_every_refuting_probe_ran_is_accepted():
    loaded = diagnosis._catalogue()
    observed = [(probe, loaded.test_metadata[probe]['normal_outcome']) for probe in diagnosis.LIVE_PROBES]
    data = assess(store('HEALTHY', healthy_beliefs(), observed, diagnosed='no_fault'))
    assert data['recommended_action'] == 'accept' and data['healthy_unchecked_probes'] == []
    assert data['contradictions'] == [] and data['leader_is_open_world'] is False
    assert data['suggested_call'] is None


def test_a_resumed_chain_never_offers_a_probe_from_an_earlier_round():
    first = store('HEALTHY', healthy_beliefs(), [('worker_runtime_state', 'running')], diagnosed='no_fault')
    second = store('HEALTHY', healthy_beliefs(), [('redis_runtime_state', 'running')], diagnosed='no_fault')
    earlier = diagnosis._resume_state(diagnosis._catalogue(), first)
    INVESTIGATIONS.get(second)['resumed_consumed'] = {'tests': earlier['excluded_tests'],
                                                      'groups': earlier['excluded_groups']}
    state = diagnosis._resume_state(diagnosis._catalogue(), second)
    assert {'worker_runtime_state', 'redis_runtime_state'} <= set(state['excluded_tests'])
    assert 'worker_state' in state['excluded_groups']
    unchecked = [row['test_id'] for row in assess(second)['healthy_unchecked_probes']]
    assert 'worker_runtime_state' not in unchecked and 'redis_runtime_state' not in unchecked


def test_run_all_included_needs_included_probes_within_max_attempts():
    model = registry.TOOL_REGISTRY['run_investigation'].args_model
    with pytest.raises(ValueError):
        model.model_validate({'run_all_included': True})
    with pytest.raises(ValueError):
        model.model_validate({'run_all_included': True, 'include_tests': list(diagnosis.LIVE_PROBES)[:9],
                              'max_attempts': 8})
    assert model.model_validate({'run_all_included': True, 'include_tests': ['worker_process_state']})
