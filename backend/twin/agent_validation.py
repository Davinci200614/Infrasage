"""Validate hypotheses the agent names, in matched T1 sandboxes (roadmap T2 on request).

The diagnostic packages may not import ``backend.twin`` (guide section 9), so the
agent's ``validate_in_twin`` tool runs this module as a separate process and reads
one JSON report from stdout. The report holds only the hypotheses the caller named
and probe outcomes: no ground-truth label, run record or scoring data. The real lab
is only probed (read-only); faults are injected into disposable sandboxes, each torn
down before the next. Nothing here enters a likelihood update.
"""

from __future__ import annotations

import argparse
import json
import sys
from time import monotonic
from typing import Any, Callable

from backend.api.investigate import LabTarget, investigate
from backend.twin import confirmation, sandbox, topology

MAX_HYPOTHESES = 2
MAX_SECONDS = 540.0


def _candidate(candidate: confirmation.Candidate) -> dict[str, Any]:
    return {
        "hypothesis": candidate.hypothesis,
        "fault": candidate.fault,
        "status": candidate.status,
        "compared": candidate.compared,
        "reason": candidate.reason,
        "differences": [{"test_id": d.test_id,
                         "real": list(d.real) if d.real else None,
                         "sandbox": list(d.sandbox) if d.sandbox else None}
                        for d in candidate.differences],
    }


def run(hypotheses: list[str], *, max_seconds: float = MAX_SECONDS,
        investigate_fn: Callable[..., Any] = investigate,
        sandbox_factory: Callable[[], Any] | None = None,
        project_fn: Callable[[], str] = topology.target_project,
        residue_fn: Callable[[], set[str]] = sandbox.existing_projects) -> dict[str, Any]:
    """Observe the real lab, then reproduce each named hypothesis in its own sandbox."""
    hypotheses = list(dict.fromkeys(hypotheses))
    if not hypotheses or len(hypotheses) > MAX_HYPOTHESES:
        raise ValueError(f"name 1 to {MAX_HYPOTHESES} hypotheses")
    started = monotonic()
    report: dict[str, Any] = {"evidence_kind": "sandbox_validation", "hypotheses": hypotheses}
    try:
        project = project_fn()
        observed = investigate_fn(LabTarget(compose_project=project), exhaustive=True)
        factory = sandbox_factory or (lambda: sandbox.Sandbox.create(topology.read_target_topology()))
        result = confirmation.confirm(observed, factory, hypotheses=hypotheses,
                                      limit=MAX_HYPOTHESES, max_seconds=max_seconds,
                                      investigate_fn=investigate_fn)
        report.update({
            "ok": True,
            "observed_decision": observed.decision,
            "observed_probes": len(observed.tests),
            "candidates": [_candidate(candidate) for candidate in result.candidates],
            "reproduced": list(result.reproduced),
            "conclusive": result.conclusive,
            "statement": result.statement,
        })
    except Exception as error:  # reported as data; the caller decides what it means
        report.update({"ok": False, "error": f"{type(error).__name__}: {error}"})
    report["elapsed_seconds"] = round(monotonic() - started, 1)
    try:
        left = sorted(residue_fn())
    except Exception as error:
        left = [f"unknown: {error}"]
    report["sandbox_residue"] = left
    if left:
        report["ok"] = False
        report.setdefault("error", f"sandbox residue after validation: {left}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-fault-injection", action="store_true",
                        help="required: each sandbox has a catalogued fault injected")
    parser.add_argument("--hypothesis", action="append", default=[], help="catalogue cause to validate")
    parser.add_argument("--max-seconds", type=float, default=MAX_SECONDS)
    parser.add_argument("--json", action="store_true", help="print one JSON object (for the agent tool)")
    args = parser.parse_args(argv)
    if not args.allow_fault_injection:
        parser.error("validation injects faults into sandboxes; pass --allow-fault-injection")
    if not args.hypothesis or len(set(args.hypothesis)) > MAX_HYPOTHESES:
        parser.error(f"pass 1 to {MAX_HYPOTHESES} --hypothesis values")
    report = run(args.hypothesis, max_seconds=args.max_seconds)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
