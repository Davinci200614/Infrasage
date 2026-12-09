"""Ownership-checked target resolution and live investigation runs for the Voting App lab.

Shared by the CLI launcher, the demo CLI and the LLM tool registry so that no
backend module imports from ``scripts/``.
"""
import argparse
from dataclasses import asdict, replace

import docker

from backend.collectors.tcp_probe import helper_source_sha
from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)
from lab.voting_app_probes import ProbeContext

DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_CONFIDENCE = 0.80
DEFAULT_DEADLINE = 45.0
DEFAULT_MAX_ENERGY = 5.0
HEALTHY = 'HEALTHY'
NULL_HYPOTHESES = ('no_fault',)
POLICIES = ('ratio', 'information_gain', 'weighted', 'fixed')
HELPER_IMAGE_TAG = 'infrasage-tcp-probe:phase2b1'


def helper_image(client):
    """Return ``(image_id, None)`` for the verified local TCP helper, or ``(None, reason)``."""
    try:
        helper = client.images.get(HELPER_IMAGE_TAG)
    except docker.errors.ImageNotFound:
        return None, 'TCP probe image is missing. Run ./infrasage.sh setup to build it.'
    labels = helper.attrs.get('Config', {}).get('Labels') or {}
    if (labels.get('org.infrasage.tcp-probe') != 'v1'
            or labels.get('org.infrasage.tcp-probe.sha256') != helper_source_sha()):
        return None, 'TCP probe image is outdated. Run ./infrasage.sh setup to rebuild it.'
    return helper.id, None


def _owned_ip(container, network) -> str | None:
    attachments = (container.attrs.get('NetworkSettings') or {}).get('Networks') or {}
    endpoints = [value for value in attachments.values() if value.get('NetworkID') == network.id]
    if len(endpoints) > 1:
        raise RuntimeError(f'Ambiguous owned {network.name} endpoint.')
    return (endpoints[0].get('IPAddress') or None) if endpoints else None


def _service_url(lab, service):
    try:
        return lab.service_url(service)
    except Exception:  # noqa: BLE001 - a stopped frontend publishes no port
        return None


def lab_probe_context(lab, helper_image_id, *, redis_host=None, connection_timeout=1.0,
                      probe_deadline=8.0) -> ProbeContext:
    """Bind every extended probe to the owned lab as it is now (same resolution as the launcher).

    ``redis_host`` overrides the current Redis IP, for harnesses that keep the pre-fault endpoint.
    """
    containers = {service: lab.owned_container(service).id for service in ('redis', 'worker', 'db', 'vote', 'result')}
    redis_tier, db_tier = lab.owned_network('redis-tier'), lab.owned_network('db-tier')
    endpoints = {}
    redis_host = redis_host or _owned_ip(lab.owned_container('redis'), redis_tier)
    if redis_host:
        endpoints['redis'] = (redis_host, 6379)
    db_host = _owned_ip(lab.owned_container('db'), db_tier)
    if db_host:
        endpoints['db'] = (db_host, 5432)
    urls = {service: url for service in ('vote', 'result') if (url := _service_url(lab, service))}
    return ProbeContext(containers, {'redis-tier': redis_tier.id, 'db-tier': db_tier.id}, endpoints, urls,
                        helper_image_id, connection_timeout, probe_deadline)


def resolve_investigation_args(lab, client):
    """Return ownership-checked investigation CLI args and the TCP skip reason, if any.

    Resolves all five owned containers, the owned network IDs, the Redis and db
    endpoints and the loopback UI URLs, so every live probe can be bound.
    """
    redis = lab.owned_container('redis')
    redis_tier, db_tier = lab.owned_network('redis-tier'), lab.owned_network('db-tier')
    endpoint = _owned_ip(redis, redis_tier)
    image_id, image_reason = helper_image(client)
    probe_args = []
    skip_reason = None
    if not endpoint:
        skip_reason = 'Redis has no current IP on its owned network.'
    elif image_id is None:
        skip_reason = image_reason
    else:
        probe_args = ['--redis-host', endpoint, '--redis-port', '6379']
    if skip_reason:
        probe_args = ['--runtime-only', '--tcp-skip-reason', skip_reason]
    if image_id is not None:
        probe_args += ['--helper-image', image_id]
    db = lab.owned_container('db')
    extended = ['--db-id', db.id, '--vote-id', lab.owned_container('vote').id,
                '--result-id', lab.owned_container('result').id,
                '--redis-tier-id', redis_tier.id, '--db-tier-id', db_tier.id]
    db_host = _owned_ip(db, db_tier)
    if db_host:
        extended += ['--db-host', db_host]
    for service in ('vote', 'result'):
        url = _service_url(lab, service)
        if url:
            extended += [f'--{service}-url', url]
    return ['--redis-id', redis.id, '--worker-id', lab.owned_container('worker').id,
            *probe_args, *extended], skip_reason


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


def parse_args(argv=None, description=None):
    parser = argparse.ArgumentParser(description=description)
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
    parser.add_argument('--deadline', type=float, default=DEFAULT_DEADLINE)
    parser.add_argument('--max-attempts', '--max-tests', dest='max_tests', type=attempts_value,
                        default=DEFAULT_MAX_ATTEMPTS,
                        help=f'Maximum diagnostic attempts (default {DEFAULT_MAX_ATTEMPTS})')
    parser.add_argument('--max-energy', type=float, default=DEFAULT_MAX_ENERGY)
    parser.add_argument('--confidence-threshold', '--confidence', dest='confidence', type=confidence_value,
                        default=DEFAULT_CONFIDENCE,
                        help=f'Posterior required to diagnose (default {DEFAULT_CONFIDENCE})')
    parser.add_argument('--policy', choices=POLICIES, default='ratio')
    extended = parser.add_argument_group('extended probes (all optional; each enables the probes it serves)')
    for flag in ('--db-id', '--vote-id', '--result-id', '--redis-tier-id', '--db-tier-id',
                 '--db-host', '--vote-url', '--result-url'):
        extended.add_argument(flag)
    args = parser.parse_args(argv)
    if args.tcp_skip_reason is not None and not args.runtime_only:
        parser.error('--tcp-skip-reason requires --runtime-only')
    if not args.runtime_only and not all((args.redis_host, args.redis_port, args.helper_image)):
        parser.error('--redis-host, --redis-port and --helper-image are required unless --runtime-only is set')
    return args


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


def probe_context(args) -> ProbeContext | None:
    """Extended-probe context from CLI args; None unless full container IDs are given."""
    containers = {service: getattr(args, f'{service}_id', None)
                  for service in ('redis', 'worker', 'db', 'vote', 'result')}
    if not containers['db'] or not containers['redis'] or not containers['worker']:
        return None
    containers = {service: identifier for service, identifier in containers.items() if identifier}
    networks = {role: value for role, value in (('redis-tier', args.redis_tier_id), ('db-tier', args.db_tier_id))
                if value}
    endpoints = {}
    if args.redis_host:
        endpoints['redis'] = (args.redis_host, args.redis_port or 6379)
    if args.db_host:
        endpoints['db'] = (args.db_host, 5432)
    urls = {service: url for service, url in (('vote', args.vote_url), ('result', args.result_url)) if url}
    return ProbeContext(containers, networks, endpoints, urls, args.helper_image,
                        args.connection_timeout, args.probe_deadline)


def verdict(decision, diagnosed_hypothesis):
    """Report a confident null hypothesis as HEALTHY; Core's decision values are unchanged."""
    if decision == 'DIAGNOSED' and diagnosed_hypothesis in NULL_HYPOTHESES:
        return HEALTHY
    return decision


def run_live_investigation_payload(args, resume=None, include_tests=None, run_all_included=False):
    """Run one bound investigation and return the JSON-serializable launcher payload.

    ``resume`` continues a stored run: it carries the posterior to start from and
    the tests and evidence groups that already reported. ``include_tests`` binds
    only those probes for this round. ``run_all_included`` keeps the confidence
    threshold from stopping the round before each included probe has reported
    (``StoppingConfig.minimum_successful_observations``); the posterior is unchanged.
    """
    resume = resume or {}
    manager = None
    try:
        loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
        manager = CollectorManager(loaded)
        config = build_investigation_config(
            redis_target={'container_id': args.redis_id} if args.redis_id else {'container_name': args.redis_name},
            worker_target={'container_id': args.worker_id} if args.worker_id else {'container_name': args.worker_name},
            redis_host=args.redis_host, redis_port=args.redis_port, helper_image=args.helper_image,
            runtime_only=args.runtime_only, connection_timeout=args.connection_timeout, probe_deadline=args.probe_deadline,
            maximum_duration_seconds=args.deadline, runtime_deadline_seconds=args.runtime_deadline,
            probe_context=probe_context(args))
        if include_tests:
            requested = list(dict.fromkeys(include_tests))
            unbound = [test_id for test_id in requested if test_id not in config.test_ids]
            if unbound:
                raise ValueError(f'probes cannot be bound in this lab: {unbound}')
            config = replace(config, test_ids=tuple(requested))
        policy = DiagnosticPolicy(args.policy, config.test_ids, .02, .01)
        result = run_voting_app_investigation(
            loaded, manager, config, policy,
            StoppingConfig(confidence_threshold=args.confidence, max_tests=args.max_tests,
                           max_energy_joules=args.max_energy,
                           minimum_successful_observations=(
                               len(config.test_ids) if include_tests and run_all_included else 1)),
            initial_beliefs=resume.get('initial_beliefs'),
            excluded_tests=tuple(resume.get('excluded_tests') or ()),
            excluded_groups=tuple(resume.get('excluded_groups') or ()),
        )
        investigation = asdict(result)
        tcp_skip_reason = (args.tcp_skip_reason or 'Worker TCP probe disabled by runtime-only mode.'
                           if args.runtime_only else None)
        summary = _summarize_checks(investigation, tcp_skip_reason)
        summary['decision'] = verdict(summary['decision'], summary['diagnosed_hypothesis'])
        return {'mode': ('research prototype; likelihoods calibrated on the Voting App lab (see model.status), '
                         'illustrative estimated costs'),
                'model': {k: loaded.metadata['model'][k] for k in ('model_id', 'version', 'status')},
                'stopping': {'max_attempts': args.max_tests, 'confidence_threshold': args.confidence,
                             'policy': args.policy},
                **summary,
                'investigation': investigation}
    finally:
        if manager is not None:
            manager.close()
