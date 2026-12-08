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
