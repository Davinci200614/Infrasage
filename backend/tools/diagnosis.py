"""Inference-layer tools: Bayesian probes, investigations and catalogue explanations."""
from contextlib import contextmanager
from dataclasses import asdict, replace
from functools import lru_cache
from threading import Lock
from typing import Any

from backend.core.orchestrator import StoppingConfig
from backend.diagnosis.bayesian import entropy
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from backend.tools.lab_access import json_safe, owned_lab, top_beliefs
from backend.tools.schemas import (
    PROBE_SERVICES, AssessInvestigationArgs, CompareHypothesesArgs, ExplainHypothesisArgs, GetInvestigationArgs, RunInvestigationArgs,
    RunProbeArgs,
)
from backend.tools.store import INVESTIGATIONS
from lab.investigation_service import (
    NULL_HYPOTHESES, parse_args, probe_context, resolve_investigation_args, run_live_investigation_payload,
)
from lab.voting_app_descriptor import VOTING_APP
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
def exclusive_live_action():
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
    with exclusive_live_action():
        return _run_probe(args)


def _run_probe(args: RunProbeArgs) -> dict[str, Any]:
    probe = args.probe_name
    with owned_lab() as lab_context:
        cli_args, skip_reason = _resolve(lab_context)
    options = parse_args(cli_args)
    if probe == VOTING_APP.tcp_probe and options.runtime_only:
        raise RuntimeError(f'{probe} unavailable: {skip_reason}')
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
    # A resumed round's result lists only its own observations; the chain's earlier
    # rounds are carried in 'resumed_consumed' so no probe or group reports twice.
    earlier = payload.get('resumed_consumed') or {}
    attempted = list(dict.fromkeys([*(earlier.get('tests') or ()),
                                    *(row['test_identifier'] for row in result['observations'])]))
    groups = sorted({*(earlier.get('groups') or ()),
                     *(group for test_id in attempted
                       for group in [loaded.test_metadata.get(test_id, {}).get('evidence_group')]
                       if isinstance(group, str))})
    return {'initial_beliefs': result['final_beliefs'],
            'excluded_tests': attempted, 'excluded_groups': groups}


def run_investigation(args: RunInvestigationArgs) -> dict[str, Any]:
    with exclusive_live_action():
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
        options, resume=resume, include_tests=args.include_tests, run_all_included=args.run_all_included))
    if resume is not None:
        payload['resumed_consumed'] = {'tests': list(resume['excluded_tests']),
                                       'groups': list(resume['excluded_groups'])}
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
        summary['_warnings'] = [f'{VOTING_APP.tcp_probe} skipped: {skip_reason}']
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


def catalogue_counts() -> dict[str, int]:
    """Hypothesis and probe counts for tool descriptions and the prompt, so no text goes stale."""
    hypotheses = len(_catalogue().initial_prior)
    return {'hypotheses': hypotheses, 'faults': hypotheses - len(NULL_HYPOTHESES), 'probes': len(LIVE_PROBES)}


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


def _separating(loaded, left_id, right_id, consumed_tests=(), consumed_groups=()):
    """Live probes ranked by how well they separate two hypotheses (total variation of the rows)."""
    rows = []
    for probe in LIVE_PROBES:
        if probe in consumed_tests or loaded.test_metadata.get(probe, {}).get('evidence_group') in consumed_groups:
            continue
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
    return rows


def compare_hypotheses(args: CompareHypothesesArgs) -> dict[str, Any]:
    """Catalogue-only: the live probes that separate two hypotheses, and the expected outcome."""
    loaded = _catalogue()
    left_id, right_id = args.hypothesis_a, args.hypothesis_b
    for identifier in (left_id, right_id):
        if identifier not in loaded.initial_prior:
            raise KeyError(f'Unknown hypothesis: {identifier}')
    if left_id == right_id:
        raise ValueError('Choose two different hypotheses')
    rows = _separating(loaded, left_id, right_id)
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


CONTRADICTION_LIKELIHOOD = 0.05
CLOSE_MARGIN = 0.2
ASSESS_PROBES = 3
# A HEALTHY verdict is checked against every unused live probe whose catalogue row
# under some other hypothesis differs from the no_fault row by at least this much.
REFUTE_SEPARATION = 0.5
BROADEN_TOOLS = ('get_logs', 'get_config_diff', 'explain_path', 'get_recent_events')


def _unbindable(payload) -> set[str]:
    """Skipped probes the lab could not bind (a reason other than the round's stopping reason)."""
    stopped = payload['investigation']['result'].get('reason', payload.get('reason'))
    return {check['test_id'] for check in payload['skipped_checks'] if check.get('reason') != stopped}


def healthy_refuters(loaded, consumed, unavailable, probes=None) -> list[dict[str, Any]]:
    """Unused live probes that could refute no_fault: some hypothesis predicts another outcome.

    ``probes`` maps probe IDs to their services; it defaults to this adapter's live probes,
    and another application passes its own. The rule reads only the catalogue.
    """
    probes = PROBE_SERVICES if probes is None else probes
    null = NULL_HYPOTHESES[0]
    others = [h for h in loaded.initial_prior if h not in NULL_HYPOTHESES]
    rows = []
    for probe in probes:
        group = loaded.test_metadata.get(probe, {}).get('evidence_group')
        if probe in consumed['excluded_tests'] or group in consumed['excluded_groups'] or probe in unavailable:
            continue
        healthy = loaded.tests[probe].likelihoods[null]
        best, against = 0.0, None
        for hypothesis in others:
            row = loaded.tests[probe].likelihoods[hypothesis]
            separation = 0.5 * sum(abs(healthy[o] - row[o]) for o in healthy)
            if (separation, hypothesis) > (best, against or ''):
                best, against = separation, hypothesis
        if best >= REFUTE_SEPARATION:
            rows.append({'test_id': probe, 'target_service': probes[probe],
                         'separation': round(best, 3), 'could_reveal': against})
    rows.sort(key=lambda row: (-row['separation'], row['test_id']))
    return rows  # All of them: ranking would drop the probes only an open-world cause explains.


def assess_investigation(args: AssessInvestigationArgs) -> dict[str, Any]:
    """Deterministic critique of a stored investigation: what is resolved, what is not, what next.

    It reads the stored payload and the catalogue only. It runs no probe, updates no
    posterior and computes no new probability; the margin is the difference of two
    posteriors the engine already returned.
    """
    if args.investigation_id is None:
        latest = INVESTIGATIONS.latest()
        if latest is None:
            raise LookupError('No investigation has run in this process; call run_investigation first.')
        investigation_id, payload = latest
    else:
        investigation_id, payload = args.investigation_id, INVESTIGATIONS.get(args.investigation_id)
        if payload is None:
            raise LookupError(f'Unknown or expired investigation: {investigation_id}')
    loaded = _catalogue()
    result = payload['investigation']['result']
    beliefs = result['final_beliefs']
    leader, runner_up = top_beliefs(beliefs, 2)
    margin = round(leader['posterior'] - runner_up['posterior'], 4)
    consumed = _resume_state(loaded, investigation_id)
    open_world = leader['hypothesis'] in VOTING_APP.unknown_hypotheses
    contradictions = []
    for observation in payload['verified_observations']:
        test_id, outcome = observation['test_identifier'], observation['observed_outcome']
        test = loaded.tests.get(test_id)
        if test is None or outcome not in test.outcomes:
            continue
        likelihood = test.likelihoods[leader['hypothesis']][outcome]
        if likelihood < CONTRADICTION_LIKELIHOOD:
            contradictions.append({'test_id': test_id, 'outcome': outcome,
                                   'likelihood_under_leader': round(likelihood, 4)})
    next_probes = _separating(loaded, leader['hypothesis'], runner_up['hypothesis'],
                              consumed['excluded_tests'], consumed['excluded_groups'])[:ASSESS_PROBES]
    decision = payload['decision']
    unchecked = (healthy_refuters(loaded, consumed, _unbindable(payload) | {
                     check['test_id'] for check in payload['failed_checks'] if 'test_id' in check})
                 if decision == 'HEALTHY' and leader['hypothesis'] in NULL_HYPOTHESES else [])
    reasons = []
    if open_world:
        action = 'broaden'
        reasons.append(f"The leader {leader['hypothesis']} is the open-world cause: no catalogued fault "
                       'explains the evidence.')
    elif contradictions:
        action = 'broaden'
        reasons.append(f"{len(contradictions)} observation(s) are unlikely under the leader "
                       f"{leader['hypothesis']}; gather facts before trusting it.")
    elif unchecked:
        action = 'refine'
        reasons.append(f"HEALTHY at {leader['posterior']}, but {len(unchecked)} unused probe(s) could still "
                       'refute it (a silent fault shows only there); run them all before accepting.')
    elif decision in ('DIAGNOSED', 'HEALTHY'):
        action = 'accept'
        reasons.append(f"{decision} with {leader['hypothesis']} at {leader['posterior']} and no "
                       'contradicting observation.')
    elif next_probes:
        action = 'refine'
        reasons.append(f"{leader['hypothesis']} and {runner_up['hypothesis']} are not separated "
                       f"(margin {margin}); unused probes can separate them.")
    else:
        action = 'abstain'
        reasons.append('No unused live probe separates the two leaders.')
    if payload['failed_checks']:
        reasons.append(f"{len(payload['failed_checks'])} check(s) failed to collect; they are "
                       'collection problems, not evidence of a fault.')
    if margin < CLOSE_MARGIN and action == 'accept':
        reasons.append(f'The margin to the runner-up is narrow ({margin}).')
    _, observable_live = _observability(loaded, leader['hypothesis'])
    return json_safe({
        'source': 'stored_investigation', 'investigation_id': investigation_id,
        'decision': decision, 'leader': leader, 'runner_up': runner_up, 'margin': margin,
        'entropy_bits': round(entropy(beliefs), 4),
        'leader_observable_live': observable_live,
        'leader_is_open_world': open_world,
        'evidence': {'completed': len(payload['verified_observations']),
                     'failed': len(payload['failed_checks']),
                     'skipped': len(payload['skipped_checks']),
                     'collection_failures': payload['failed_checks']},
        'contradictions': contradictions,
        'next_probes': next_probes,
        'healthy_unchecked_probes': unchecked,
        'recommended_action': action,
        'suggested_call': ({'tool': 'run_investigation', 'arguments': {
            'resume_from': investigation_id, 'include_tests': [row['test_id'] for row in unchecked],
            'run_all_included': True, 'max_attempts': len(unchecked)}}
            if unchecked and action == 'refine' else
            {'tool': 'run_investigation', 'arguments': {
            'resume_from': investigation_id, 'include_tests': [row['test_id'] for row in next_probes]}}
            if action == 'refine' else {'tools': list(BROADEN_TOOLS)} if action == 'broaden' else None),
        'reasons': reasons,
        'note': ('Deterministic reading of the stored result. The engine computed every probability; '
                 'this tool only compares them and lists unused separating probes.'),
    })
