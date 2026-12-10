#!/usr/bin/env python3
"""Run the second application, the vendored nginx-flask-mysql lab (lab/apps/flask_mysql).

  start | stop | status          own the lab's lifecycle (project infrasage-app2)
  investigate [--exhaustive]     one read-only investigation with the unchanged Core engine
  inject SCENARIO --allow-fault-injection, restore
  calibrate --runs N --allow-fault-injection     N labelled exhaustive runs per scenario, written as
                                                 estimator traces (even runs calibration, odd held out)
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

DEFAULT_OUTPUT = ROOT / 'experiments/data/apps/flask_mysql'
# scenario -> the catalogue hypothesis it injects (ground truth, written only after verification)
LABELS = {'healthy': 'no_fault', 'db_stopped': 'db_service_stopped', 'backend_stopped': 'backend_service_stopped',
          'proxy_stopped': 'proxy_service_stopped', 'db_frozen': 'db_process_frozen',
          'backend_db_network_failure': 'backend_db_network_failure'}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['start', 'stop', 'status', 'investigate', 'inject', 'restore', 'calibrate'])
    parser.add_argument('scenario', nargs='?', choices=sorted(SCENARIOS))
    parser.add_argument('--max-attempts', type=int, default=8)
    parser.add_argument('--confidence-threshold', type=float, default=0.80)
    parser.add_argument('--deadline', type=float, default=45.0)
    parser.add_argument('--exhaustive', action='store_true', help='run every probe (calibration style)')
    parser.add_argument('--agent-check', action='store_true',
                        help="after a HEALTHY round, run the agent's check: every unused probe that could refute it")
    parser.add_argument('--full', action='store_true', help='print the whole engine trace, not the summary')
    parser.add_argument('--allow-fault-injection', action='store_true')
    parser.add_argument('--runs', type=int, default=4, help='calibrate: runs per scenario (default 4)')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT, help='calibrate: trace directory')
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
        elif args.action == 'calibrate':
            if not args.allow_fault_injection:
                raise PermissionError('calibrate injects every fault: pass --allow-fault-injection')
            calibrate(lab, args)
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


def calibrate(lab, args) -> None:
    """Inject, verify, diagnose exhaustively, freeze the diagnosis, then label and restore.

    The label reaches the record only after the diagnosis is frozen; a run whose fault did
    not verify or whose restore failed is recorded as unsuccessful and the estimator skips it.
    """
    import time
    import uuid
    for index in range(args.runs):
        split = 'calibration' if index % 2 == 0 else 'evaluation'
        folder = args.output / split
        folder.mkdir(parents=True, exist_ok=True)
        for scenario in LABELS:
            run_id = f'{scenario}-{time.strftime("%Y%m%d%H%M%S")}-{uuid.uuid4().hex[:6]}'
            record = {'schema_version': 1, 'run_id': run_id.replace('-', '_'), 'scenario': scenario,
                      'split': split, 'successful_experiment': False, 'fault_injection_verified': False,
                      'restoration': {'success': False}}
            try:
                injected = lab.inject(scenario, allow_fault_injection=True)
                record['fault_injection_verified'] = bool(injected.get('verified'))
                time.sleep(3)  # let dependents notice, as an operator's first look would
                payload = run_app_investigation(lab.targets(), exhaustive=True,
                                                confidence_threshold=args.confidence_threshold,
                                                deadline_seconds=args.deadline)
                record.update(model=payload['model'], investigation=payload['investigation'],
                              diagnosis={'decision': payload['decision'],
                                         'diagnosed_hypothesis': payload['diagnosed_hypothesis']})
                record['ground_truth'] = {'catalogue_hypothesis': LABELS[scenario]}  # after the diagnosis
            except Exception as error:  # noqa: BLE001 - the record says what failed
                record['error'] = f'{type(error).__name__}: {error}'
            finally:
                try:
                    if scenario != 'healthy':
                        lab.restore()
                    record['restoration'] = {'success': all(s == 'running' for s in lab.status().values())}
                except Exception as error:  # noqa: BLE001
                    record['restoration'] = {'success': False, 'error': str(error)}
            record['successful_experiment'] = (record['fault_injection_verified'] and 'investigation' in record
                                               and record['restoration']['success'])
            (folder / f'{record["run_id"]}.json').write_text(json.dumps(record, indent=2, default=str))
            verdict = record.get('diagnosis', {}).get('diagnosed_hypothesis')
            print(f'{split:11s} {scenario:27s} ok={record["successful_experiment"]} diagnosed={verdict}', flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
