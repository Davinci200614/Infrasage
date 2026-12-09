"""Confirm suspects by reproducing them in a T1 sandbox (roadmap T2).

The report is labelled sandbox evidence. It never updates the posterior and
never changes the real lab. One fresh sandbox serves one suspect, so a fault
from the previous candidate cannot leak into the next pattern.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, sleep
from typing import Any, Callable

from backend.api.investigate import InvestigationResult, LabTarget, investigate
from backend.twin import catalogues, parity
from backend.twin.injector import injector as faults

FLOOR = 0.10
LIMIT = 3
MAX_SECONDS = 600.0
SETTLE_SECONDS = 2.0


def fault_for(hypothesis: str) -> str | None:
    """The catalogued fault that produces this cause, or ``None`` if none exists."""
    for name, entry in catalogues.load("faults")["faults"].items():
        if entry.get("label_cause") == hypothesis:
            return name
    return None


def suspects(result: InvestigationResult, limit: int = LIMIT, floor: float = FLOOR) -> list[str]:
    """The strongest causes after an abstention, strongest first."""
    ranked = sorted(result.posterior.items(), key=lambda item: (-item[1], item[0]))
    return [name for name, posterior in ranked if name != "no_fault" and posterior >= floor][:limit]


@dataclass(frozen=True)
class Candidate:
    hypothesis: str
    fault: str | None
    status: str          # reproduced, different, no_fault, skipped, error
    differences: tuple[parity.Difference, ...] = ()
    compared: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class Report:
    candidates: tuple[Candidate, ...]
    reproduced: tuple[str, ...]
    conclusive: bool
    elapsed_seconds: float

    @property
    def statement(self) -> str:
        if not self.conclusive:
            return "The sandbox did not confirm a single cause."
        return f"Only {self.reproduced[0]} reproduces the observed pattern."


def confirm(observed: InvestigationResult, sandbox_factory: Callable[[], Any], *,
            limit: int = LIMIT, floor: float = FLOOR, max_seconds: float = MAX_SECONDS,
            settle_seconds: float = SETTLE_SECONDS,
            investigate_fn: Callable[..., InvestigationResult] = investigate,
            hypotheses: list[str] | None = None) -> Report:
    """Inject each suspect in its own sandbox and compare the pattern with the real one.

    ``hypotheses`` names the causes to test (for example a diagnosed leader the agent
    wants validated); by default the strongest suspects of an abstention are tested.
    """
    started = monotonic()
    candidates: list[Candidate] = []
    chosen = list(dict.fromkeys(hypotheses))[:limit] if hypotheses is not None else suspects(observed, limit, floor)
    for hypothesis in chosen:
        fault = fault_for(hypothesis)
        if fault is None:
            candidates.append(Candidate(hypothesis, None, "no_fault",
                                        reason="no catalogued sandbox fault"))
            continue
        if monotonic() - started > max_seconds:
            candidates.append(Candidate(hypothesis, fault, "skipped", reason="time cap"))
            continue
        box = sandbox_factory()
        box.up()
        try:
            if not box.warm_up():
                candidates.append(Candidate(hypothesis, fault, "error",
                                            reason="warm-up failed"))
                continue
            redis_host = faults.lab_network_ip("redis", box.project)
            faults.apply(fault, box.project)
            try:
                sleep(settle_seconds)
                result = investigate_fn(
                    LabTarget(compose_project=box.project, redis_host=redis_host),
                    exhaustive=True)
            finally:
                faults.revert(fault, box.project)
            report = parity.compare(observed, result, common_only=True)
            candidates.append(Candidate(
                hypothesis, fault, "reproduced" if report.equal else "different",
                report.differences, report.compared))
        finally:
            box.down()
    reproduced = tuple(candidate.hypothesis for candidate in candidates
                       if candidate.status == "reproduced")
    tested = any(candidate.status in ("reproduced", "different") for candidate in candidates)
    return Report(tuple(candidates), reproduced, tested and len(reproduced) == 1,
                  monotonic() - started)
