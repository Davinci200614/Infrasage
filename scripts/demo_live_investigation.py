#!/usr/bin/env python3
"""Research-only live investigation using the existing lifecycle and planner."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import investigation_service
from lab.investigation_service import (  # noqa: F401 - stable CLI-facing names
    DEFAULT_CONFIDENCE, DEFAULT_MAX_ATTEMPTS, POLICIES, attempts_value, confidence_value,
    run_live_investigation_payload,
)

# Conventional location for saved reports; experiments/data/ is git-ignored.
DEFAULT_REPORT_DIR = Path(__file__).resolve().parents[1] / 'experiments' / 'data' / 'phase2c'


def _split_report_dir(argv):
    report = argparse.ArgumentParser(add_help=False)
    report.add_argument('--report-dir', type=Path, default=None,
                        help=f'Also save the printed report as JSON here (e.g. {DEFAULT_REPORT_DIR}).')
    return report.parse_known_args(argv)


def parse_args(argv=None):
    _, rest = _split_report_dir(sys.argv[1:] if argv is None else argv)
    return investigation_service.parse_args(rest, description=__doc__)


def _save(payload, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"investigation-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    payload['artifact_path'] = str(path)
    path.write_text(json.dumps(payload, default=str, indent=2, allow_nan=False) + '\n')


def main(argv=None):
    options, _ = _split_report_dir(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    try:
        payload = run_live_investigation_payload(args)
        if options.report_dir is not None:
            _save(payload, options.report_dir)
        print(json.dumps(payload, default=str, indent=2, allow_nan=False))
        # ABSTAIN is a valid lifecycle result; operational failures remain in trace.
        return 0
    except Exception as error:
        print(f'Investigation failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
