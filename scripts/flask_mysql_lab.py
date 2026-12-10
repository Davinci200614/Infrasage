#!/usr/bin/env python3
"""Run the second application, the vendored nginx-flask-mysql lab (lab/apps/flask_mysql).

  start | stop | status          own the lab's lifecycle (project infrasage-app2)
  investigate [--exhaustive]     one read-only investigation with the unchanged Core engine
  inject SCENARIO --allow-fault-injection, restore
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

import docker  # noqa: E402

from lab.apps.flask_mysql.investigation import run_app_investigation  # noqa: E402
from lab.apps.flask_mysql.lab import SCENARIOS, FlaskMysqlLab  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['start', 'stop', 'status', 'investigate', 'inject', 'restore'])
    parser.add_argument('scenario', nargs='?', choices=sorted(SCENARIOS))
    parser.add_argument('--max-attempts', type=int, default=8)
    parser.add_argument('--confidence-threshold', type=float, default=0.80)
    parser.add_argument('--deadline', type=float, default=45.0)
    parser.add_argument('--exhaustive', action='store_true', help='run every probe (calibration style)')
    parser.add_argument('--agent-check', action='store_true',
                        help="after a HEALTHY round, run the agent's check: every unused probe that could refute it")
    parser.add_argument('--full', action='store_true', help='print the whole engine trace, not the summary')
    parser.add_argument('--allow-fault-injection', action='store_true')
    args = parser.parse_args(argv)
    if (args.action == 'inject') != (args.scenario is not None):
        parser.error('inject needs a scenario, and only inject takes one')
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    client = docker.from_env(timeout=30)
    lab = FlaskMysqlLab(client)
    try:
        if args.action == 'start':
            print(json.dumps(lab.start(), indent=2))
        elif args.action == 'stop':
            lab.stop()
            print('flask-mysql lab removed')
        elif args.action == 'status':
            print(json.dumps(lab.status(), indent=2))
        elif args.action == 'inject':
            print(json.dumps(lab.inject(args.scenario, allow_fault_injection=args.allow_fault_injection)))
        elif args.action == 'restore':
            print(json.dumps(lab.restore(), indent=2))
        else:
            payload = run_app_investigation(lab.targets(), max_attempts=args.max_attempts,
                                            confidence_threshold=args.confidence_threshold,
                                            deadline_seconds=args.deadline, exhaustive=args.exhaustive,
                                            agent_check=args.agent_check)
            if not args.full:
                payload.pop('investigation')
            print(json.dumps(payload, indent=2))
        return 0
    except (FileNotFoundError, PermissionError, ValueError, RuntimeError) as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
