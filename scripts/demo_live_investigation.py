#!/usr/bin/env python3
"""Research-only live investigation using the existing lifecycle and planner."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config,
    run_voting_app_investigation,
)

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_CONFIDENCE = 0.80
POLICIES = ('ratio', 'information_gain', 'weighted', 'fixed')


def _summarize_checks(investigation, tcp_skip_reason):
    result = investigation['result']
    final_eligibility = next(event for event in reversed(investigation['trace'])
                             if event['event'] == 'eligibility')
    exclusions = final_eligibility['excluded_tests']
    attempted = {observation['test_identifier'] for observation in result['observations']}
    skipped = [
        {'test_id': test_id, 'reason': exclusions.get(test_id, result['reason'])}
        for test_id in (*final_eligibility['eligible_tests'], *exclusions)
        if test_id not in attempted
    ]
    for check in skipped:
        if tcp_skip_reason and check['test_id'] == 'worker_redis_connectivity':
            check['reason'] = tcp_skip_reason
    failed = []
    for event in investigation['trace']:
        if event['event'] != 'observation' or event['admitted']:
            continue
        check = {
            'test_id': event['test_id'],
            'status': event['observation']['execution_status'],
            'reason': event['reason'],
        }
        raw = event['provenance'].get('execution_result')
        if isinstance(raw, dict) and raw.get('error'):
            check['error'] = raw['error']
        failed.append(check)
    return {
        'decision': result['decision'],
        'reason': result['reason'],
        'diagnosed_hypothesis': result['diagnosed_hypothesis'],
        'verified_observations': [evidence['observation'] for evidence in investigation['evidence_records']],
        'skipped_checks': skipped,
        'failed_checks': failed,
    }


def confidence_value(value):
    number = float(value)
    if not 0 < number <= 1:
        raise argparse.ArgumentTypeError('must be in (0, 1]')
    return number


def attempts_value(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError('must be a nonnegative integer')
    return number


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    redis = parser.add_mutually_exclusive_group(required=True)
    redis.add_argument('--redis-name');redis.add_argument('--redis-id')
    worker = parser.add_mutually_exclusive_group(required=True)
    worker.add_argument('--worker-name');worker.add_argument('--worker-id')
    parser.add_argument('--redis-host')
    parser.add_argument('--redis-port', type=int)
    parser.add_argument('--helper-image')
    parser.add_argument('--runtime-only', action='store_true',
                        help='Inspect Redis state without a worker TCP probe')
    parser.add_argument('--tcp-skip-reason', help='Explain why TCP was skipped in runtime-only mode')
    parser.add_argument('--connection-timeout', type=float, default=1.0)
    parser.add_argument('--probe-deadline', type=float, default=8.0)
    parser.add_argument('--runtime-deadline', type=float, default=3.0)
    parser.add_argument('--deadline', type=float, default=30.0)
    parser.add_argument('--max-attempts', '--max-tests', dest='max_tests', type=attempts_value,
                        default=DEFAULT_MAX_ATTEMPTS,
                        help=f'Maximum diagnostic attempts (default {DEFAULT_MAX_ATTEMPTS})')
    parser.add_argument('--max-energy', type=float, default=1.0)
    parser.add_argument('--confidence-threshold', '--confidence', dest='confidence', type=confidence_value,
                        default=DEFAULT_CONFIDENCE,
                        help=f'Posterior required to diagnose (default {DEFAULT_CONFIDENCE})')
    parser.add_argument('--policy', choices=POLICIES, default='ratio')
    args = parser.parse_args(argv)
    if args.tcp_skip_reason is not None and not args.runtime_only:
        parser.error('--tcp-skip-reason requires --runtime-only')
    if not args.runtime_only and not all((args.redis_host, args.redis_port, args.helper_image)):
        parser.error('--redis-host, --redis-port and --helper-image are required unless --runtime-only is set')
    return args


def run_live_investigation_payload(args):
    """Run one bound investigation and return the JSON-serializable launcher payload."""
    manager = None
    try:
        loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
        manager = CollectorManager(loaded)
        config = build_investigation_config(
            redis_target={'container_id': args.redis_id} if args.redis_id else {'container_name': args.redis_name},
            worker_target={'container_id': args.worker_id} if args.worker_id else {'container_name': args.worker_name},
            redis_host=args.redis_host, redis_port=args.redis_port, helper_image=args.helper_image,
            runtime_only=args.runtime_only, connection_timeout=args.connection_timeout, probe_deadline=args.probe_deadline,
            maximum_duration_seconds=args.deadline, runtime_deadline_seconds=args.runtime_deadline)
        policy = DiagnosticPolicy(args.policy, config.test_ids, .02, .01)
        result = run_voting_app_investigation(
            loaded, manager, config, policy,
            StoppingConfig(confidence_threshold=args.confidence, max_tests=args.max_tests,
                           max_energy_joules=args.max_energy),
        )
        investigation = asdict(result)
        tcp_skip_reason = (args.tcp_skip_reason or 'Worker TCP probe disabled by runtime-only mode.'
                           if args.runtime_only else None)
        return {'mode': 'research/bootstrap; uncalibrated probabilities and illustrative estimated costs',
                'model': {k: loaded.metadata['model'][k] for k in ('model_id', 'version', 'status')},
                'stopping': {'max_attempts': args.max_tests, 'confidence_threshold': args.confidence,
                             'policy': args.policy},
                **_summarize_checks(investigation, tcp_skip_reason),
                'investigation': investigation}
    finally:
        if manager is not None:
            manager.close()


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
