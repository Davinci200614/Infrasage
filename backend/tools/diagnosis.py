"""Inference-layer tools: Bayesian probes, investigations and catalogue explanations."""
from contextlib import contextmanager
from dataclasses import asdict, replace
from functools import lru_cache
from threading import Lock
from typing import Any

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from backend.tools.lab_access import json_safe, owned_lab, top_beliefs
from backend.tools.schemas import (
    PROBE_SERVICES, CompareHypothesesArgs, ExplainHypothesisArgs, GetInvestigationArgs, RunInvestigationArgs,
    RunProbeArgs,
)
from backend.tools.store import INVESTIGATIONS
from lab.investigation_service import (
    NULL_HYPOTHESES, parse_args, probe_context, resolve_investigation_args, run_live_investigation_payload,
)
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)

LIVE_PROBES = tuple(PROBE_SERVICES)
OBSERVABLE_LIKELIHOOD_RATIO = 2.0
COMPARE_PROBES = 6
# One live action at a time across every entry point (API, chat, chat runs, watchdog).
_LIVE_LOCK = Lock()
BUSY_MESSAGE = 'another live investigation or probe is running; retry when it finishes'


@contextmanager
def _exclusive_live_action():
    if not _LIVE_LOCK.acquire(blocking=False):
        raise RuntimeError(BUSY_MESSAGE)
    try:
        yield
    finally:
        _LIVE_LOCK.release()


def _resolve(lab_context):
    lab, client = lab_context
    return resolve_investigation_args(lab, client)


def run_probe(args: RunProbeArgs) -> dict[str, Any]:
    with _exclusive_live_action():
        return _run_probe(args)


def _run_probe(args: RunProbeArgs) -> dict[str, Any]:
    probe = args.probe_name
    with owned_lab() as lab_context:
        cli_args, skip_reason = _resolve(lab_context)
    options = parse_args(cli_args)
    if probe == 'worker_redis_connectivity' and options.runtime_only:
        raise RuntimeError(f'worker_redis_connectivity unavailable: {skip_reason}')
    loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    manager = CollectorManager(loaded)
    try:
        config = build_investigation_config(
            {'container_id': options.redis_id}, {'container_id': options.worker_id},
            redis_host=options.redis_host, redis_port=options.redis_port, helper_image=options.helper_image,
            runtime_only=options.runtime_only, probe_context=probe_context(options))
        if probe not in config.test_ids:
            raise RuntimeError(f'{probe} cannot be bound in the current lab state')
        config = replace(config, test_ids=(probe,))
        result = run_voting_app_investigation(
            loaded, manager, config, DiagnosticPolicy('fixed', (probe,)), StoppingConfig(max_tests=1))
    finally:
        manager.close()
    observation = asdict(result.result.observations[0]) if result.result.observations else None
    event = next((e for e in result.trace if e['event'] == 'observation'), {})
    return json_safe({
        'probe_name': probe, 'target_service': PROBE_SERVICES[probe],
        'observation': observation, 'admitted': event.get('admitted', False),
        'admission_reason': event.get('reason'),
        'top_beliefs': top_beliefs(result.result.final_beliefs),
        'posterior': result.result.final_beliefs,
        'note': 'Single-probe evidence; use run_investigation for a diagnosis decision.',
    })


def _resume_state(loaded, investigation_id: str) -> dict[str, Any]:
    """The posterior and the consumed tests and groups of a stored investigation."""
    payload = INVESTIGATIONS.get(investigation_id)
    if payload is None:
        raise LookupError(f'Unknown or expired investigation: {investigation_id}')
    result = payload['investigation']['result']
    attempted = list(dict.fromkeys(row['test_identifier'] for row in result['observations']))
    groups = sorted({group for test_id in attempted
                     for group in [loaded.test_metadata.get(test_id, {}).get('evidence_group')]
                     if isinstance(group, str)})
    return {'initial_beliefs': result['final_beliefs'],
            'excluded_tests': attempted, 'excluded_groups': groups}


def run_investigation(args: RunInvestigationArgs) -> dict[str, Any]:
    with _exclusive_live_action():
        return _run_investigation(args)


def _run_investigation(args: RunInvestigationArgs) -> dict[str, Any]:
    with owned_lab() as lab_context:
        cli_args, skip_reason = _resolve(lab_context)
    options = parse_args([*cli_args, '--max-attempts', str(args.max_attempts),
                          '--confidence-threshold', str(args.confidence_threshold), '--policy', args.policy])
    resume = _resume_state(_catalogue(), args.resume_from) if args.resume_from else None
    if resume is not None and args.include_tests:
        repeated = sorted(set(args.include_tests) & set(resume['excluded_tests']))
        if repeated:
            raise ValueError(f'probes already ran in {args.resume_from}: {repeated}')
    payload = json_safe(run_live_investigation_payload(
        options, resume=resume, include_tests=args.include_tests))
    investigation_id = INVESTIGATIONS.put(payload)
    result = payload['investigation']['result']
    excluded = set(resume['excluded_tests']) if resume else set()
    summary = {
        'investigation_id': investigation_id,
        'resumed_from': args.resume_from,
        'decision': payload['decision'], 'reason': payload['reason'],
        'diagnosed_hypothesis': payload['diagnosed_hypothesis'],
        'top_beliefs': top_beliefs(result['final_beliefs']),
        'posterior': result['final_beliefs'],
        'stopping': payload['stopping'], 'model': payload['model'],
        'tcp_skip_reason': skip_reason,
        'verified_observations': [
            {'test_id': o['test_identifier'], 'outcome': o['observed_outcome']}
            for o in payload['verified_observations']],
        # Probes that ran in an earlier round are not "still to do" in this one.
        'skipped_checks': [check for check in payload['skipped_checks']
                           if check['test_id'] not in excluded],
        'failed_checks': payload['failed_checks'],
    }
    if skip_reason:
        summary['_warnings'] = [f'worker_redis_connectivity skipped: {skip_reason}']
    return summary


def explain_trace(payload: dict[str, Any], investigation_id: str | None = None) -> dict[str, Any]:
    """Step-by-step summary of a stored investigation payload."""
    result = payload['investigation']['result']
    history = result['belief_history']
    steps = []
    for index, observation in enumerate(result['observations']):
        beliefs = (history[index + 1]['probabilities'] if index + 1 < len(history)
                   else result['final_beliefs'])
        steps.append({'test_id': observation['test_identifier'],
                      'status': observation['execution_status'],
                      'outcome': observation['observed_outcome'],
                      'leader_after': top_beliefs(beliefs, 1)[0]})
    return {'source': 'investigation', 'investigation_id': investigation_id,
            'decision': payload['decision'], 'reason': payload['reason'],
            'diagnosed_hypothesis': payload['diagnosed_hypothesis'], 'stopping': payload['stopping'],
            'posterior': result['final_beliefs'],
            'steps': steps, 'skipped_checks': payload['skipped_checks'],
            'failed_checks': payload['failed_checks']}


def last_investigation_explanation() -> dict[str, Any] | None:
    """Trace summary of this process's most recent run_investigation call, if any."""
    latest = INVESTIGATIONS.latest()
    return explain_trace(latest[1], latest[0]) if latest is not None else None


def get_investigation(args: GetInvestigationArgs) -> dict[str, Any]:
    if args.investigation_id is None:
        explanation = last_investigation_explanation()
        if explanation is None:
            raise LookupError('No investigation has run in this process; call run_investigation first.')
        return explanation
    payload = INVESTIGATIONS.get(args.investigation_id)
    if payload is None:
        raise LookupError(f'Unknown or expired investigation: {args.investigation_id}')
    return explain_trace(payload, args.investigation_id)


@lru_cache(maxsize=1)
def _catalogue():
    return load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)


def _marginals(loaded, probe):
    test = loaded.tests[probe]
    return {outcome: sum(loaded.initial_prior[h] * test.likelihoods[h][outcome] for h in loaded.initial_prior)
            for outcome in test.outcomes}


def _observability(loaded, hypothesis):
    """Per live probe, the abnormal outcome this hypothesis makes most likely relative to the prior mix.

    A hypothesis counts as observable when some abnormal live outcome is at least
    ``OBSERVABLE_LIKELIHOOD_RATIO`` times more likely under it than on average.
    """
    signature, strongest = {}, 0.0
    if hypothesis in NULL_HYPOTHESES:
        # The healthy baseline is supported by every probe returning its normal outcome.
        for probe in LIVE_PROBES:
            normal = loaded.test_metadata[probe].get('normal_outcome')
            row, marginal = loaded.tests[probe].likelihoods[hypothesis], _marginals(loaded, probe)
            signature[probe] = {'outcome': normal, 'likelihood': row[normal],
                                'likelihood_ratio': round(row[normal] / marginal[normal], 3)}
        return signature, True
    for probe in LIVE_PROBES:
        row = loaded.tests[probe].likelihoods[hypothesis]
        marginal = _marginals(loaded, probe)
        normal = loaded.test_metadata[probe].get('normal_outcome')
        ratios = {o: row[o] / marginal[o] for o in row if o != normal and marginal[o] > 0}
        if not ratios:
            continue
        outcome = max(ratios, key=lambda o: (ratios[o], o))
        signature[probe] = {'outcome': outcome, 'likelihood': row[outcome],
                            'likelihood_ratio': round(ratios[outcome], 3)}
        strongest = max(strongest, ratios[outcome])
    return signature, strongest >= OBSERVABLE_LIKELIHOOD_RATIO


def compare_hypotheses(args: CompareHypothesesArgs) -> dict[str, Any]:
    """Catalogue-only: the live probes that separate two hypotheses, and the expected outcome."""
    loaded = _catalogue()
    left_id, right_id = args.hypothesis_a, args.hypothesis_b
    for identifier in (left_id, right_id):
        if identifier not in loaded.initial_prior:
            raise KeyError(f'Unknown hypothesis: {identifier}')
    if left_id == right_id:
        raise ValueError('Choose two different hypotheses')
    rows = []
    for probe in LIVE_PROBES:
        left = loaded.tests[probe].likelihoods[left_id]
        right = loaded.tests[probe].likelihoods[right_id]
        separation = 0.5 * sum(abs(left[outcome] - right[outcome]) for outcome in left)
        if separation <= 0:
            continue
        outcome = max(left, key=lambda name: (abs(left[name] - right[name]), name))
        rows.append({
            'test_id': probe,
            'target_service': PROBE_SERVICES[probe],
            'separation': round(separation, 3),
            'most_different_outcome': outcome,
            'likelihood_a': round(left[outcome], 4),
            'likelihood_b': round(right[outcome], 4),
        })
    rows.sort(key=lambda row: (-row['separation'], row['test_id']))
    return json_safe({
        'source': 'catalogue', 'hypothesis_a': left_id, 'hypothesis_b': right_id,
        'observable_live': {left_id: _observability(loaded, left_id)[1],
                            right_id: _observability(loaded, right_id)[1]},
        'separating_probes': rows[:COMPARE_PROBES],
        'note': ('Catalogue likelihoods only, no posterior. Separation is the total variation between '
                 'the two rows: 0 means the probe cannot tell them apart, 1 is decisive. Run one with '
                 'run_investigation(resume_from=<id>, include_tests=[...]).'),
    })


def explain_hypothesis(args: ExplainHypothesisArgs) -> dict[str, Any]:
    loaded = _catalogue()
    knowledge = loaded.metadata['knowledge']
    entries = knowledge.get('hypotheses') or {}
    if args.hypothesis_id is None:
        return json_safe({
            'source': 'catalogue', 'model_status': loaded.metadata['model'].get('status'),
            'live_probes': list(LIVE_PROBES),
            'hypotheses': [{'id': h.identifier, 'description': h.description,
                            'component': (entries.get(h.identifier) or {}).get('component'),
                            'prior': loaded.initial_prior[h.identifier],
                            'observable_live': _observability(loaded, h.identifier)[1]}
                           for h in loaded.hypotheses],
        })
    identifier = args.hypothesis_id
    if identifier not in loaded.initial_prior:
        raise KeyError(f'Unknown hypothesis: {identifier}')
    signature, observable = _observability(loaded, identifier)
    relationships = [
        {'test_id': rel['test_id'], 'live': rel['test_id'] in LIVE_PROBES, **rel['hypothesis_outcomes'][identifier]}
        for rel in knowledge.get('relationships') or []
        if identifier in (rel.get('hypothesis_outcomes') or {})
    ]
    return json_safe({
        'source': 'catalogue', 'hypothesis_id': identifier,
        'knowledge': entries.get(identifier),
        'prior': loaded.initial_prior[identifier],
        'likelihoods': {probe: dict(loaded.tests[probe].likelihoods[identifier]) for probe in LIVE_PROBES},
        'expected_live_signature': signature,
        'observable_live': observable,
        'relationships': relationships,
        'model_status': loaded.metadata['model'].get('status'),
    })
