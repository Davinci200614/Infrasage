"""Infrastructure-independent contracts. All model costs are estimates."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
import math
from typing import Any, Mapping, Protocol

PROBABILITY_TOLERANCE = 1e-9


def validate_distribution(values: Mapping[str, float], name: str = 'distribution') -> None:
    if not values or any(not isinstance(k, str) or not k for k in values):
        raise ValueError(f'{name} must have nonempty symbolic keys')
    if any(not math.isfinite(v) or v < 0 for v in values.values()):
        raise ValueError(f'{name} probabilities must be finite and nonnegative')
    if abs(math.fsum(values.values()) - 1) > PROBABILITY_TOLERANCE:
        raise ValueError(f'{name} probabilities must sum to one within {PROBABILITY_TOLERANCE}')


def validate_cost(value: float, name: str) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f'{name} must be finite and nonnegative')


@dataclass(frozen=True)
class Hypothesis:
    identifier: str
    description: str = ''


@dataclass(frozen=True)
class DiagnosticTest:
    identifier: str
    outcomes: tuple[str, ...]
    # hypothesis -> outcome -> probability
    likelihoods: dict[str, dict[str, float]]
    expected_energy_joules: float
    expected_latency_seconds: float
    description: str = ''

    def __post_init__(self) -> None:
        if not self.identifier or len(self.outcomes) < 2 or len(set(self.outcomes)) != len(self.outcomes):
            raise ValueError('Test requires an identifier and at least two unique outcomes')
        if any(not isinstance(o, str) or not o for o in self.outcomes) or not self.likelihoods:
            raise ValueError('Test requires symbolic outcomes and hypothesis likelihoods')
        for hypothesis, row in self.likelihoods.items():
            if not hypothesis or set(row) != set(self.outcomes):
                raise ValueError('Every hypothesis must define every supported outcome')
            validate_distribution(row, f'likelihood for {hypothesis}')
        validate_cost(self.expected_energy_joules, 'energy')
        validate_cost(self.expected_latency_seconds, 'latency')


class ExecutionStatus(StrEnum):
    COMPLETED = 'completed'
    FAILED = 'failed'
    UNAVAILABLE = 'unavailable'


@dataclass(frozen=True)
class Observation:
    test_identifier: str
    target_identifier: str
    execution_status: ExecutionStatus
    observed_outcome: str | None = None
    duration_seconds: float = 0.0
    measured_energy_joules: float | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if self.execution_status not in tuple(ExecutionStatus):
            raise ValueError('Invalid execution status')
        if (self.execution_status == ExecutionStatus.COMPLETED) != (self.observed_outcome is not None):
            raise ValueError('Only completed observations must contain an outcome')
        validate_cost(self.duration_seconds, 'duration')
        if self.measured_energy_joules is not None:
            validate_cost(self.measured_energy_joules, 'measured energy')


@dataclass(frozen=True)
class BeliefState:
    probabilities: dict[str, float]
    def __post_init__(self) -> None:
        validate_distribution(self.probabilities)


@dataclass(frozen=True)
class TestSelection:
    test: DiagnosticTest
    score: float | None
    information_gain_bits: float
    expected_energy_joules: float
    expected_latency_seconds: float
    policy: str
    # IG/joule is undefined at zero energy. Use explicit priority, not infinity.
    zero_cost_priority: bool = False


class Decision(StrEnum):
    CONTINUE = 'CONTINUE'
    DIAGNOSED = 'DIAGNOSED'
    ABSTAIN = 'ABSTAIN'


@dataclass
class InvestigationResult:
    decision: Decision
    reason: str
    diagnosed_hypothesis: str | None
    final_beliefs: dict[str, float]
    belief_history: list[BeliefState]
    observations: list[Observation]
    selections: list[TestSelection]
    total_estimated_energy_joules: float
    total_estimated_latency_seconds: float


@dataclass(frozen=True)
class CandidateBinding:
    """A model test bound to an opaque adapter target and an evidence group."""

    test: DiagnosticTest
    target_reference: str
    evidence_group: str | None
    timeout_seconds: float
    freshness_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target_reference, str) or not self.target_reference:
            raise ValueError('A binding requires a target reference')
        durations = [('timeout', self.timeout_seconds)]
        if self.freshness_seconds is not None:
            durations.append(('freshness', self.freshness_seconds))
        for name, value in durations:
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value <= 0):
                raise ValueError(f'Binding {name} must be positive and finite')


@dataclass(frozen=True)
class Capability:
    eligible: bool
    reason: str


@dataclass(frozen=True)
class Evidence:
    """Normalized observation and provenance from a trusted adapter or replay source.

    A measurement ID identifies the underlying sample across aliases. An adapter
    may resolve the requested target reference to a different canonical identity
    in the observation, provided it verifies that resolution first.
    """

    observation: Observation
    metadata: dict[str, Any]
    measurement_id: tuple[str, ...] | None = None
    target_reference: str | None = None


@dataclass(frozen=True)
class InvestigationRequest:
    initial_beliefs: Mapping[str, float]
    candidates: tuple[CandidateBinding, ...]
    maximum_duration_seconds: float = 30.0
    initial_evidence: tuple[Evidence, ...] = ()
    # A resumed round continues from a stored posterior without re-running the
    # tests and evidence groups that already reported.
    excluded_tests: tuple[str, ...] = ()
    excluded_groups: tuple[str, ...] = ()
    # The prior an open-world cause re-opens at. A resumed round passes the first
    # round's prior, so splitting evidence across rounds never changes the posterior.
    open_world_prior: Mapping[str, float] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.maximum_duration_seconds, bool):
            raise ValueError('Investigation deadline must be numeric')
        validate_cost(self.maximum_duration_seconds, 'investigation deadline')
        for name in ('excluded_tests', 'excluded_groups'):
            values = getattr(self, name)
            if not isinstance(values, tuple) or any(not isinstance(v, str) or not v for v in values):
                raise ValueError(f'{name} must be a tuple of non-empty strings')
        if self.open_world_prior is not None:
            validate_distribution(self.open_world_prior, 'open-world prior')
            if set(self.open_world_prior) != set(self.initial_beliefs):
                raise ValueError('open-world prior must cover exactly the belief hypotheses')


class InvestigationAdapter(Protocol):
    def check_capability(self, binding: CandidateBinding) -> Capability:
        """Check configuration without provider I/O."""
        ...

    def execute(self, binding: CandidateBinding, *, deadline_seconds: float) -> Evidence:
        """Execute one selected action and report verified evidence or acquisition failure."""
        ...


@dataclass
class LiveInvestigationResult:
    result: InvestigationResult
    trace: list[dict[str, Any]]
    evidence_records: list[Evidence]
    rejected_evidence: list[dict[str, Any]]
    elapsed_seconds: float
