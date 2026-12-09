"""Sequential runner independent of Docker. Each test is attempted at most once."""
from dataclasses import dataclass, replace
from datetime import datetime, timezone, timedelta
import random
import time
from collections.abc import Mapping, Sequence
from backend.core.models import (
    BeliefState, CandidateBinding, Decision, DiagnosticTest, Evidence, ExecutionStatus,
    InvestigationAdapter, InvestigationRequest, InvestigationResult, LiveInvestigationResult,
    Observation, validate_cost, validate_distribution,
)
from backend.diagnosis.bayesian import apply_observation, expected_information_gain
from backend.optimization.planner import DiagnosticPolicy


@dataclass(frozen=True)
class StoppingConfig:
    confidence_threshold: float = 0.95
    max_tests: int = 4
    max_energy_joules: float = 100.0
    minimum_information_gain_bits: float = 1e-12
    minimum_successful_observations: int = 1
    unknown_hypotheses: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if not 0 < self.confidence_threshold <= 1:
            raise ValueError('Confidence threshold must be in (0, 1]')
        if not isinstance(self.max_tests, int) or self.max_tests < 0:
            raise ValueError('max_tests must be a nonnegative integer')
        if not isinstance(self.minimum_successful_observations, int) or self.minimum_successful_observations < 0:
            raise ValueError('minimum_successful_observations must be a nonnegative integer')
        validate_cost(self.max_energy_joules, 'energy budget')
        validate_cost(self.minimum_information_gain_bits, 'minimum information gain')


def stopping_decision(beliefs: dict[str, float], remaining: Sequence[DiagnosticTest],
                      attempts: int, successes: int, energy: float,
                      config: StoppingConfig) -> tuple[Decision, str]:
    """Prototype confidence heuristic, separate from inference; confidence is not accuracy."""
    validate_distribution(beliefs)
    leader = _leader(beliefs)
    if successes >= config.minimum_successful_observations and beliefs[leader] >= config.confidence_threshold:
        if leader in (config.unknown_hypotheses or ()):
            return Decision.ABSTAIN, f'{leader} is most probable'
        return Decision.DIAGNOSED, 'posterior confidence threshold reached'
    if attempts >= config.max_tests:
        return Decision.ABSTAIN, 'maximum test count reached'
    if not remaining:
        return Decision.ABSTAIN, 'no remaining usable tests'
    affordable = _affordable(remaining, config.max_energy_joules - energy)
    if not affordable:
        return Decision.ABSTAIN, 'energy budget exhausted'
    if all(expected_information_gain(beliefs, t) <= config.minimum_information_gain_bits for t in affordable):
        return Decision.ABSTAIN, 'insufficient evidence: no informative affordable tests'
    return Decision.CONTINUE, 'more evidence needed'


def _leader(beliefs):
    return min(beliefs, key=lambda hypothesis: (-beliefs[hypothesis], hypothesis))


def _affordable(tests, remaining_energy):
    return [test for test in tests if test.expected_energy_joules <= remaining_energy]


class _InvestigationState:
    """Policy, admission bookkeeping and result state shared by both evidence sources."""

    def __init__(self, prior, tests, policy, config):
        validate_distribution(prior)
        self.tests = {test.identifier: test for test in tests}
        if len(self.tests) != len(tests):
            raise ValueError('Duplicate test identifiers')
        for test in tests:
            test.__post_init__()
            if set(test.likelihoods) != set(prior):
                raise ValueError('Each test must cover exactly the belief hypotheses')
        self.initial_beliefs = dict(prior)
        self.beliefs = dict(prior)
        self.history = [BeliefState(dict(prior))]
        self.policy = policy
        self.config = config
        self.observations = []
        self.selections = []
        self.consumed = set()
        self.groups = set()
        self.measurements = set()
        self.energy = self.latency = 0.0
        self.successes = 0

    @property
    def remaining_energy(self):
        return self.config.max_energy_joules - self.energy

    def exclusion(self, test_id, group):
        if test_id in self.consumed:
            return 'already attempted or consumed as initial evidence'
        if not group or group in self.groups:
            return 'missing or consumed evidence group'
        return None

    def decision(self, eligible):
        return stopping_decision(self.beliefs, eligible, len(self.observations), self.successes,
                                 self.energy, self.config)

    def select(self, eligible):
        selection = self.policy.select(self.beliefs, _affordable(eligible, self.remaining_energy))
        self.selections.append(selection)
        return selection

    def account(self, test, observation, group, *, posterior=None, measurement_id=None):
        self.consumed.add(test.identifier)
        self.energy += test.expected_energy_joules
        self.latency += test.expected_latency_seconds
        if posterior is not None:
            self.beliefs = posterior
            self.successes += 1
            self.groups.add(group)
            if measurement_id is not None:
                self.measurements.add(measurement_id)
        self.observations.append(observation)
        self.history.append(BeliefState(dict(self.beliefs)))

    def finish(self, decision, reason):
        leader = _leader(self.beliefs) if decision == Decision.DIAGNOSED else None
        return InvestigationResult(decision, reason, leader, self.beliefs, self.history,
                                   self.observations, self.selections, self.energy, self.latency)


def run_investigation(initial_beliefs: dict[str, float], tests: Sequence[DiagnosticTest],
                      policy: DiagnosticPolicy, ground_truth: str | None = None,
                      seed: int = 0, stopping: StoppingConfig | None = None,
                      predefined_observations: Mapping[str, Observation] | None = None,
                      target_identifier: str = 'simulation', *,
                      evidence_groups: Mapping[str, str] | None = None) -> InvestigationResult:
    """Sample conditional outcomes, or replay one supplied observation per selected test."""

    state = _InvestigationState(initial_beliefs, tests, policy, stopping or StoppingConfig())
    groups = {test.identifier: test.identifier for test in tests}
    if evidence_groups is not None:
        groups.update(evidence_groups)
    if predefined_observations is None and ground_truth not in initial_beliefs:
        raise ValueError('Simulation requires a ground-truth hypothesis in the model')
    rng = random.Random(seed)

    while True:
        eligible = [test for test in tests if not state.exclusion(test.identifier, groups[test.identifier])]
        decision, reason = state.decision(eligible)
        if decision != Decision.CONTINUE:
            return state.finish(decision, reason)
        test = state.select(eligible).test
        if predefined_observations is not None:
            if test.identifier not in predefined_observations:
                raise ValueError(f'Missing predefined observation for {test.identifier}')
            observation = predefined_observations[test.identifier]
            if observation.target_identifier != target_identifier:
                raise ValueError('Observation target identifier mismatch')
        else:
            outcome = rng.choices(test.outcomes, weights=[test.likelihoods[ground_truth][o] for o in test.outcomes])[0]
            observation = Observation(test.identifier, target_identifier, ExecutionStatus.COMPLETED,
                                      outcome, test.expected_latency_seconds,
                                      timestamp=datetime(2000, 1, 1, tzinfo=timezone.utc)
                                      + timedelta(seconds=state.latency))
        updated = apply_observation(state.beliefs, test, observation,
                                    open_world=state.config.unknown_hypotheses or (),
                                    open_world_prior=state.initial_beliefs)
        posterior = updated if observation.execution_status == ExecutionStatus.COMPLETED else None
        state.account(test, observation, groups[test.identifier], posterior=posterior)


def _evidence_rejection(binding: CandidateBinding, evidence: Evidence, state, deadline) -> str | None:
    observation = evidence.observation
    if observation.execution_status != ExecutionStatus.COMPLETED:
        return evidence.metadata.get('reason') or 'execution unsuccessful'
    observation.__post_init__()
    reference = evidence.target_reference if evidence.target_reference is not None else observation.target_identifier
    if (reference != binding.target_reference or observation.test_identifier != binding.test.identifier
            or observation.observed_outcome not in binding.test.outcomes):
        return 'evidence identity or vocabulary mismatch'
    stamp = observation.timestamp
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        return 'stale or invalid evidence timestamp'
    age = (datetime.now(timezone.utc) - stamp).total_seconds()
    if age < 0 or (binding.freshness_seconds is not None and age > binding.freshness_seconds):
        return 'stale or invalid evidence timestamp'
    if time.monotonic() > deadline:
        return 'investigation deadline exceeded before evidence admission'
    key = evidence.measurement_id
    if not isinstance(key, tuple) or not key or any(not isinstance(part, str) or not part for part in key):
        return 'completed evidence requires an underlying measurement ID'
    if key in state.measurements:
        return 'duplicate underlying measurement'
    return state.exclusion(binding.test.identifier, binding.evidence_group)


def run_live_investigation(request: InvestigationRequest, adapter: InvestigationAdapter,
                           policy: DiagnosticPolicy | None = None,
                           stopping: StoppingConfig | None = None) -> LiveInvestigationResult:
    """Run the selected-action loop against a provider-independent adapter."""

    config = stopping or StoppingConfig()
    state = _InvestigationState(request.initial_beliefs, [b.test for b in request.candidates],
                                policy or DiagnosticPolicy('ratio'), config)
    if request.open_world_prior is not None:
        state.initial_beliefs = dict(request.open_world_prior)
    # Consumed by an earlier round: continue the diagnosis without repeating work.
    state.consumed.update(request.excluded_tests)
    state.groups.update(request.excluded_groups)
    bindings = {binding.test.identifier: binding for binding in request.candidates}
    started = time.monotonic()
    deadline = started + request.maximum_duration_seconds
    trace, admitted, rejected = [], [], []

    def event(kind, **details):
        trace.append({'event': kind, 'timestamp': datetime.now(timezone.utc).isoformat(),
                      'elapsed_seconds': time.monotonic() - started, **details})

    def reject_initial(test_id, reason, **details):
        rejected.append({'test_id': test_id, 'reason': reason, **details})
        event('initial_evidence_rejected', test_id=test_id, reason=reason)

    def account(binding, evidence, *, selected):
        test = binding.test
        observation = evidence.observation
        posterior = None
        try:
            reason = _evidence_rejection(binding, evidence, state, deadline)
        except (AttributeError, TypeError, ValueError, ArithmeticError) as error:
            reason = f'malformed observation or provenance: {error}'
        if reason is None:
            try:
                posterior = apply_observation(state.beliefs, test, observation,
                                              open_world=state.config.unknown_hypotheses or (),
                                              open_world_prior=state.initial_beliefs)
                validate_distribution(posterior)
            except (ValueError, ArithmeticError) as error:
                posterior = None
                reason = f'evidence rejected by Bayesian engine: {error}'
        if reason is not None:
            if not selected:
                reject_initial(test.identifier, reason, evidence=evidence)
                return
            if observation.execution_status == ExecutionStatus.COMPLETED:
                observation = replace(observation, execution_status=ExecutionStatus.FAILED, observed_outcome=None)
            if observation.test_identifier != test.identifier:
                observation = replace(observation, test_identifier=test.identifier)
            rejected.append({'test_id': test.identifier, 'reason': reason, 'evidence': evidence})
        else:
            admitted.append(evidence)
        state.account(test, observation, binding.evidence_group, posterior=posterior,
                      measurement_id=evidence.measurement_id)
        event('observation', test_id=test.identifier, observation=observation, admitted=reason is None,
              reason=reason or 'validated unique evidence', provenance=evidence.metadata)
        event('posterior', probabilities=dict(state.beliefs),
              attempted_tests=[o.test_identifier for o in state.observations],
              completed_tests=[e.observation.test_identifier for e in admitted],
              remaining_candidates=[tid for tid in bindings if tid not in state.consumed],
              total_estimated_energy_joules=state.energy, total_estimated_latency_seconds=state.latency)

    event('started', initial_probabilities=dict(state.beliefs),
          conditional_independence_assumption='Distinct admitted evidence groups are still assumed conditionally independent given cause')
    for evidence in request.initial_evidence:
        if (not isinstance(evidence, Evidence) or not isinstance(evidence.observation, Observation)
                or not isinstance(evidence.observation.test_identifier, str)
                or not isinstance(evidence.metadata, dict)):
            reject_initial(None, 'initial evidence requires a normalized observation with provenance')
            continue
        tid = evidence.observation.test_identifier
        binding = bindings.get(tid)
        if binding is None:
            reject_initial(tid, 'initial test is not supported by this live investigation')
        elif tid in state.consumed:
            reject_initial(tid, 'duplicate initial test already consumed')
        elif not adapter.check_capability(binding).eligible:
            reject_initial(tid, 'initial evidence has no explicit supported target/configuration')
        elif (len(state.observations) >= config.max_tests
              or binding.test.expected_energy_joules > state.remaining_energy):
            reject_initial(tid, 'initial evidence exceeds investigation attempt/energy budget')
        else:
            account(binding, evidence, selected=False)

    while True:
        eligible, excluded = [], {}
        remaining_seconds = deadline - time.monotonic()
        for tid, binding in bindings.items():
            reason = state.exclusion(tid, binding.evidence_group)
            if reason is None:
                capability = adapter.check_capability(binding)
                if not capability.eligible:
                    reason = capability.reason or 'adapter reported capability unavailable'
                elif remaining_seconds < binding.timeout_seconds:
                    reason = 'insufficient remaining investigation deadline'
            if reason is None:
                eligible.append(binding.test)
            else:
                excluded[tid] = reason

        event('eligibility', eligible_tests=[t.identifier for t in eligible], excluded_tests=excluded,
              affordable_tests=[t.identifier for t in _affordable(eligible, state.remaining_energy)],
              remaining_estimated_energy_joules=max(0, state.remaining_energy),
              remaining_seconds=max(0, remaining_seconds))
        decision, reason = state.decision(eligible)
        if decision == Decision.CONTINUE and remaining_seconds <= 0:
            decision, reason = Decision.ABSTAIN, 'overall investigation execution deadline exhausted'
        elif decision == Decision.ABSTAIN and reason == 'no remaining usable tests' and any(
                'deadline' in exclusion for exclusion in excluded.values()):
            reason = 'no eligible tests fit the remaining investigation deadline'
        if decision != Decision.CONTINUE:
            break

        selection = state.select(eligible)
        tid = selection.test.identifier
        binding = bindings[tid]
        event('selected', test_id=tid, information_gain_bits=selection.information_gain_bits,
              policy=selection.policy, policy_score=selection.score,
              expected_energy_joules=selection.expected_energy_joules,
              expected_latency_seconds=selection.expected_latency_seconds, target=binding.target_reference)
        try:
            seconds = min(binding.timeout_seconds, deadline - time.monotonic())
            if seconds <= 0:
                raise TimeoutError('Investigation deadline exhausted before execution')
            evidence = adapter.execute(binding, deadline_seconds=seconds)
            if (not isinstance(evidence, Evidence) or not isinstance(evidence.observation, Observation)
                    or not isinstance(evidence.metadata, dict)):
                raise TypeError('Adapter did not return normalized evidence with provenance')
        except Exception as error:
            evidence = Evidence(Observation(tid, binding.target_reference, ExecutionStatus.FAILED),
                                {'reason': str(error), 'execution_result': {'error': str(error)}})
        event('action', test_id=tid, execution_status=evidence.metadata.get(
            'action_status', evidence.observation.execution_status),
              phase=evidence.metadata.get('action_phase'),
              accounting='one charged attempt; evidence consumed without another execution')
        account(binding, evidence, selected=True)

    result = state.finish(decision, reason)
    event('stopped', decision=decision, reason=reason, diagnosed_hypothesis=result.diagnosed_hypothesis,
          final_probabilities=dict(state.beliefs), selected_tests=[s.test.identifier for s in state.selections],
          attempted_tests=[o.test_identifier for o in state.observations],
          completed_tests=[e.observation.test_identifier for e in admitted])
    return LiveInvestigationResult(result, trace, admitted, rejected, time.monotonic() - started)
