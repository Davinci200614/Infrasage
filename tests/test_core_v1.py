import pytest

from backend.core.models import (
    CandidateBinding, Capability, Decision, DiagnosticTest, Evidence, ExecutionStatus,
    InvestigationRequest, Observation,
)
from backend.core.orchestrator import StoppingConfig, run_investigation, run_live_investigation
from backend.optimization.planner import DiagnosticPolicy


def test_non_voting_adapter_and_replay_share_core_decisions():
    prior = {'sensor_fault': .5, 'unclassified': .5}
    target = 'greenhouse-7'
    first, alias, second = [
        DiagnosticTest(name, ('low', 'high'),
                       {'sensor_fault': {'low': .9, 'high': .1},
                        'unclassified': {'low': .1, 'high': .9}}, .1, .2)
        for name in ('leaf_probe', 'leaf_probe_alias', 'reference_probe')
    ]
    observations = {
        test.identifier: Observation(test.identifier, target, ExecutionStatus.COMPLETED, 'high')
        for test in (first, second)
    }

    class GreenhouseAdapter:
        def __init__(self):
            self.executed = []

        def check_capability(self, binding):
            return Capability(binding.target_reference == target, 'configured greenhouse sensor')

        def execute(self, binding, *, deadline_seconds):
            assert 0 < deadline_seconds <= binding.timeout_seconds
            test_id = binding.test.identifier
            self.executed.append(test_id)
            return Evidence(observations[test_id], {'source': 'greenhouse logger'},
                            measurement_id=('greenhouse logger', test_id))

    request = InvestigationRequest(prior, (
        CandidateBinding(first, target, 'leaf', 2.0),
        CandidateBinding(alias, target, 'leaf', 2.0),
        CandidateBinding(second, target, 'reference', 2.0),
    ))
    policy = DiagnosticPolicy('fixed', (first.identifier, alias.identifier, second.identifier))
    stopping = StoppingConfig(unknown_hypotheses=('unclassified',))
    adapter = GreenhouseAdapter()
    live = run_live_investigation(request, adapter, policy, stopping)
    replay = run_investigation(
        prior, [first, alias, second], policy, stopping=stopping, target_identifier=target,
        predefined_observations=observations,
        evidence_groups={binding.test.identifier: binding.evidence_group for binding in request.candidates},
    )

    assert adapter.executed == [first.identifier, second.identifier]
    assert live.result == replay
    assert live.result.decision == Decision.ABSTAIN
    assert live.result.reason == 'unclassified is most probable'
    assert live.result.total_estimated_energy_joules == .2
    assert all(record.metadata == {'source': 'greenhouse logger'} for record in live.evidence_records)
    assert any(event['event'] == 'eligibility' and
               event['excluded_tests'].get(alias.identifier) == 'missing or consumed evidence group'
               for event in live.trace)


def test_resumed_request_keeps_the_posterior_and_skips_consumed_work():
    leaf = DiagnosticTest('leaf_probe', ('low', 'high'),
                          {'sensor_fault': {'low': .9, 'high': .1},
                           'unclassified': {'low': .1, 'high': .9}}, .1, .2)
    reference = DiagnosticTest('reference_probe', ('low', 'high'),
                               {'sensor_fault': {'low': .8, 'high': .2},
                                'unclassified': {'low': .2, 'high': .8}}, .1, .2)
    executed = []

    class Adapter:
        def check_capability(self, binding):
            return Capability(True, 'configured greenhouse sensor')

        def execute(self, binding, *, deadline_seconds):
            executed.append(binding.test.identifier)
            return Evidence(Observation(binding.test.identifier, 'greenhouse-7',
                                        ExecutionStatus.COMPLETED, 'low'),
                            {'source': 'greenhouse logger'},
                            measurement_id=('greenhouse logger', binding.test.identifier))

    resumed = {'sensor_fault': .8, 'unclassified': .2}
    request = InvestigationRequest(resumed, (
        CandidateBinding(leaf, 'greenhouse-7', 'leaf', 2.0),
        CandidateBinding(reference, 'greenhouse-7', 'reference', 2.0),
    ), excluded_tests=('leaf_probe',), excluded_groups=('leaf',))
    live = run_live_investigation(request, Adapter(),
                                  DiagnosticPolicy('fixed', ('leaf_probe', 'reference_probe')),
                                  StoppingConfig(max_tests=1))

    assert executed == ['reference_probe']
    assert live.trace[0]['initial_probabilities'] == resumed
    assert live.result.final_beliefs['sensor_fault'] > resumed['sensor_fault']


def test_request_rejects_malformed_exclusions():
    for field in ('excluded_tests', 'excluded_groups'):
        with pytest.raises(ValueError, match=field):
            InvestigationRequest({'sensor_fault': 1.0}, (), **{field: ('',)})
        with pytest.raises(ValueError, match=field):
            InvestigationRequest({'sensor_fault': 1.0}, (), **{field: ['leaf_probe']})


def _three_tests():
    rows = {
        'A': {'a': {'ok': .2, 'bad': .79, 'weird': .01}, 'b': {'ok': .7, 'bad': .29, 'weird': .01}},
        'B': {'a': {'ok': .6, 'bad': .39, 'weird': .01}, 'b': {'ok': .3, 'bad': .69, 'weird': .01}},
        'C': {'a': {'ok': .5, 'bad': .4999, 'weird': .0001}, 'b': {'ok': .5, 'bad': .4999, 'weird': .0001}},
    }
    other = {'ok': .3, 'bad': .3, 'weird': .4}
    return [DiagnosticTest(name, ('ok', 'bad', 'weird'), {**row, 'other': other}, .1, .1)
            for name, row in rows.items()]


def _round(beliefs, outcomes, max_tests, *, excluded=(), open_world=(), open_world_prior=None):
    tests = _three_tests()
    executed = []

    class Adapter:
        def check_capability(self, binding):
            return Capability(True, 'scripted')

        def execute(self, binding, *, deadline_seconds):
            test_id = binding.test.identifier
            executed.append(test_id)
            return Evidence(Observation(test_id, 'target', ExecutionStatus.COMPLETED, outcomes[test_id]),
                            {'source': 'script'}, measurement_id=('script', test_id))

    request = InvestigationRequest(
        beliefs, tuple(CandidateBinding(test, 'target', test.identifier, 2.0) for test in tests),
        excluded_tests=excluded, excluded_groups=excluded, open_world_prior=open_world_prior)
    live = run_live_investigation(
        request, Adapter(), DiagnosticPolicy('fixed', ('A', 'B', 'C')),
        StoppingConfig(max_tests=max_tests, confidence_threshold=1.0, unknown_hypotheses=open_world or None))
    return live.result.final_beliefs, executed


@pytest.mark.parametrize('open_world, outcomes', [
    ((), {'A': 'bad', 'B': 'ok', 'C': 'ok'}),
    (('other',), {'A': 'bad', 'B': 'ok', 'C': 'weird'}),  # C re-opens the open world
])
def test_resuming_gives_the_same_posterior_as_one_run(open_world, outcomes):
    prior = {'a': .45, 'b': .45, 'other': .1}
    single, _ = _round(prior, outcomes, 3, open_world=open_world)
    first, ran_first = _round(prior, outcomes, 1, open_world=open_world)
    resumed, ran_second = _round(first, outcomes, 2, excluded=tuple(ran_first), open_world=open_world,
                                 open_world_prior=prior)
    assert ran_first == ['A'] and ran_second == ['B', 'C']
    assert resumed == pytest.approx(single, rel=1e-12, abs=1e-15)


def test_open_world_prior_must_be_a_distribution_over_the_same_hypotheses():
    with pytest.raises(ValueError, match='open-world prior'):
        InvestigationRequest({'a': .5, 'b': .5}, (), open_world_prior={'a': 1.0})
    with pytest.raises(ValueError):
        InvestigationRequest({'a': .5, 'b': .5}, (), open_world_prior={'a': .7, 'b': .7})
