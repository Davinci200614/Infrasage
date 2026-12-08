#!/usr/bin/env python3
"""Research-only live investigation using the existing lifecycle and planner."""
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


def parse_args(argv=None):
    return investigation_service.parse_args(argv, description=__doc__)


def main(argv=None):
    args = parse_args(argv)
    try:
        payload = run_live_investigation_payload(args)
        print(json.dumps(payload, default=str, indent=2, allow_nan=False))
        # ABSTAIN is a valid lifecycle result; operational failures remain in trace.
        return 0
    except Exception as error:
        print(f'Investigation failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
