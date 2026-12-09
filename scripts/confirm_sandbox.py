#!/usr/bin/env python3
"""Confirm an abstained diagnosis by reproducing each suspect in a sandbox (T2).

The real lab is read only. The sandbox injects one catalogued fault at a time
and is torn down after each candidate. No result enters the likelihood update.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.api.investigate import LabTarget, investigate  # noqa: E402
from backend.twin import confirmation, sandbox, topology  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-fault-injection", action="store_true",
                        help="required: the sandbox injects catalogued faults")
    parser.add_argument("--limit", type=int, default=confirmation.LIMIT,
                        help=f"suspects to test (default {confirmation.LIMIT})")
    parser.add_argument("--max-seconds", type=float, default=confirmation.MAX_SECONDS,
                        help=f"wall-clock cap (default {confirmation.MAX_SECONDS:g})")
    args = parser.parse_args()
    if not args.allow_fault_injection:
        parser.error("confirmation injects faults; pass --allow-fault-injection")

    project = topology.target_project()
    first = investigate(LabTarget(compose_project=project))
    print(f"real decision: {first.decision} (abstained={first.abstained})")
    if not first.abstained:
        print("No confirmation needed: the engine did not abstain.")
        return 0

    observed = investigate(LabTarget(compose_project=project), exhaustive=True)
    report = confirmation.confirm(
        observed,
        lambda: sandbox.Sandbox.create(topology.read_target_topology()),
        limit=args.limit, max_seconds=args.max_seconds)
    print(report.statement)
    for candidate in report.candidates:
        print(f"  {candidate.hypothesis:34} {candidate.status:10} "
              f"fault={candidate.fault or '-'} compared={candidate.compared}")
    print(f"elapsed: {report.elapsed_seconds:.1f}s")
    return 0 if report.conclusive else 1


if __name__ == "__main__":
    raise SystemExit(main())
