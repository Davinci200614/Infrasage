#!/usr/bin/env python3
"""Run calibration experiments on the matched T1 sandbox.

One fresh sandbox per run. Even seeds are calibration runs. Faults come from
the twin catalogue, and every run writes a record to experiments/runs/.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from backend.twin import catalogues  # noqa: E402
from backend.twin.runner import experiment  # noqa: E402
from backend.twin.runner.sandbox import SandboxLifecycle  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--faults", nargs="*", help="Faults to run (default: all).")
    parser.add_argument("--start-seed", type=int, default=100)
    parser.add_argument("--count", type=int, default=5, help="Runs per fault.")
    parser.add_argument("--agent-check", action="store_true",
                        help="after a HEALTHY evaluation verdict, run the agent's check (every unused probe "
                             "that could refute no_fault) and score both verdicts")
    parser.add_argument("--allow-fault-injection", action="store_true",
                        help="required: the sandbox injects catalogued faults")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if not args.allow_fault_injection:
        print("calibration injects faults; pass --allow-fault-injection", file=sys.stderr)
        return 2
    faults = args.faults or list(catalogues.load("faults")["faults"])
    records = []
    for fault in faults:
        for index in range(args.count):
            seed = args.start_seed + index * 2  # even seeds are calibration runs
            lifecycle = SandboxLifecycle()
            try:
                record = experiment.run(fault, seed=seed, lifecycle=lifecycle,
                                        project=lifecycle.project, target=lifecycle.target,
                                        agent_check=args.agent_check)
            except Exception as error:
                print(f"{fault} seed={seed}: {type(error).__name__}: {error}", file=sys.stderr)
                continue
            records.append(record)
            check = (record.get("scored") or {}).get("agent_check")
            print(f"{record['run_id']:34} seed={seed} status={record['lab_status']:16} "
                  f"split={record['split']:11} tests={len(record.get('diagnosis', {}).get('tests', []))}"
                  + (f" engine={record['diagnosis']['decision']} agent_check={check['decision']}" if check else ""))
    valid = sum(record["lab_status"] == "valid" for record in records)
    print(f"done: {valid}/{len(records)} valid runs")
    return 0 if valid == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
