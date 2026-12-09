"""Compare probe outcomes between the real lab and its sandbox (roadmap T1 step 10).

The success measure is behavioural: a healthy sandbox must give the same probe
outcomes as the healthy real system. This module compares the results of two
investigations. It reads no ground truth and injects nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.api.investigate import InvestigationResult, LabTarget, investigate


@dataclass(frozen=True)
class Difference:
    test_id: str
    real: tuple[str, str] | None
    sandbox: tuple[str, str] | None


@dataclass(frozen=True)
class ParityReport:
    real_decision: str
    sandbox_decision: str
    compared: int
    differences: tuple[Difference, ...]

    @property
    def equal(self) -> bool:
        return not self.differences


def _outcomes(result: InvestigationResult) -> dict[str, tuple[str, str]]:
    """``test_id -> (execution_status, outcome)`` for one investigation."""
    return {test.test_id: (test.execution_status, test.outcome) for test in result.tests}


def compare(real: InvestigationResult, sandbox: InvestigationResult,
            *, common_only: bool = False) -> ParityReport:
    real_outcomes = _outcomes(real)
    sandbox_outcomes = _outcomes(sandbox)
    test_ids = sorted(set(real_outcomes) & set(sandbox_outcomes) if common_only
                      else set(real_outcomes) | set(sandbox_outcomes))
    differences = tuple(
        Difference(test_id, real_outcomes.get(test_id), sandbox_outcomes.get(test_id))
        for test_id in test_ids
        if real_outcomes.get(test_id) != sandbox_outcomes.get(test_id)
    )
    return ParityReport(real.decision, sandbox.decision, len(test_ids), differences)


def probe(real_target: LabTarget, sandbox_target: LabTarget, **kwargs: Any) -> ParityReport:
    """Run the same investigation on both targets and compare every probe outcome."""
    return compare(investigate(real_target, **kwargs), investigate(sandbox_target, **kwargs))
