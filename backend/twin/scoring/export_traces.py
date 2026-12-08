"""Export verified twin runs as labelled traces for the one likelihood estimator.

The twin writes a strict run record (``experiments/runs/<run_id>.json``) and, beside
it, the engine's full payload (``experiments/runs/investigations/<run_id>.json``).
This module joins the two into the trace format that
``backend.diagnosis.probability_estimator`` reads, so twin data is fitted and scored
by the same code as every other calibration set. It converts data only; the
diagnostic packages never import the twin.

    python3 -m backend.twin.scoring.export_traces
    python3 -m backend.diagnosis.probability_estimator --input experiments/data/twin \\
        --baseline-probabilities backend/diagnosis/catalogues/probabilities.prior.json \\
        --alpha 0.1 --prior-strength 5 --output <separate path>

The twin lab has one ``back-tier`` network where the calibrated lab has two, so fit
and evaluate twin traces on their own first; mixing them into the bundled model is
a separate decision.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.twin import ROOT
from backend.twin.runner.splits import CALIBRATION

RUNS_DIR = ROOT / "experiments" / "runs"
OUTPUT_DIR = ROOT / "experiments" / "data" / "twin"
TRACE_SCHEMA_VERSION = 1


def _references(record: dict) -> set[str]:
    return {test.get("raw_reference") for test in record.get("diagnosis", {}).get("tests", [])} - {None}


def to_trace(record: dict, payload: dict) -> dict:
    """Return one estimator trace for a verified, restored twin run."""
    return {
        "schema_version": TRACE_SCHEMA_VERSION,
        "run_id": f"twin-{record['run_id']}",
        "scenario": record["scenario"],
        "source": "digital_twin",
        "split": record["split"],
        "seed": record["seed"],
        "successful_experiment": True,
        "fault_injection_verified": True,
        # lab_status stays 'valid' only when the revert verified and teardown left no residue.
        "restoration": {"success": True},
        "ground_truth": {"catalogue_hypothesis": record["ground_truth_label"]},
        "model": payload["model"],
        "stopping": payload.get("stopping"),
        "investigation": payload["investigation"],
    }


def exportable(record: dict) -> bool:
    return (record.get("lab_status") == "valid"
            and record.get("injection", {}).get("status") == "verified"
            and bool(record.get("ground_truth_label"))
            and len(_references(record)) == 1)


def export(runs_dir: Path = RUNS_DIR, output_dir: Path = OUTPUT_DIR, *,
           split: str | None = CALIBRATION) -> list[Path]:
    """Write one trace per exportable run; returns the written paths."""
    written = []
    for path in sorted(runs_dir.glob("*.json")):
        record = json.loads(path.read_text())
        if "validation" in record.get("run_id", "") or not exportable(record):
            continue
        if split is not None and record.get("split") != split:
            continue
        (reference,) = _references(record)
        sidecar = runs_dir / reference
        if not sidecar.is_file():
            continue  # A run without its engine payload cannot be verified as evidence.
        payload = json.loads(sidecar.read_text())
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"twin-{record['run_id']}.json"
        target.write_text(json.dumps(to_trace(record, payload), indent=2) + "\n")
        written.append(target)
    return written


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=Path, default=RUNS_DIR)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--split", choices=("calibration", "evaluation", "all"), default="calibration")
    args = parser.parse_args(argv)
    written = export(args.runs, args.output, split=None if args.split == "all" else args.split)
    print(f"exported {len(written)} twin trace(s) to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
