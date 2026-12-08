"""Tool registry wrapping the Voting App lab and Core V1 for LLM function calling.

Handlers only compose existing launcher, adapter and catalogue functions. No tool
injects faults, restores the lab, or reads experiment data.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
from typing import Any, Callable

import docker
from pydantic import BaseModel, ValidationError

from backend.core.orchestrator import StoppingConfig
from backend.daemon.incidents import INCIDENTS_PATH, latest_incident
from backend.diagnosis.catalogue_loader import load_catalogues
from backend.optimization.planner import DiagnosticPolicy
from backend.tools.schemas import (
    ExplainArgs, GetLabStatusArgs, RunInvestigationArgs, RunProbeArgs, ToolResult, to_openai_tool,
)
from lab.voting_app import VotingAppLab
from lab.voting_app_diagnostics import (
    CollectorManager, VOTING_APP_CATALOGUE_DIR, build_investigation_config, run_voting_app_investigation,
)
from scripts.demo_live_investigation import parse_args, run_live_investigation_payload
from scripts.launch_voting_app import resolve_investigation_args

ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = ROOT / 'lab/voting-app-manifest.json'
TOP_BELIEFS = 3

_last_investigation: dict[str, Any] | None = None


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def _top(beliefs: dict[str, float], count: int = TOP_BELIEFS) -> list[dict[str, Any]]:
    ranked = sorted(beliefs.items(), key=lambda item: (-item[1], item[0]))[:count]
    return [{'hypothesis': name, 'posterior': probability} for name, probability in ranked]


@contextmanager
def _owned_lab():
    """Yield an ownership-validated lab and its Docker client, always closing the client."""
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError('No Voting App manifest. Run ./infrasage.sh start first.')
    client = docker.from_env(timeout=10)
    try:
        lab = VotingAppLab(client, json.loads(MANIFEST_PATH.read_text()), '',
                           ROOT / 'experiments/data/phase2c')
        lab.validate_resources()
        yield lab, client
    finally:
        client.close()


def get_lab_status(args: GetLabStatusArgs) -> dict[str, Any]:
    with _owned_lab() as (lab, _client):
        services = {service: lab.owned_container(service).status for service in sorted(lab.manifest['services'])}
        urls = {}
        for service in ('vote', 'result'):
            if services.get(service) != 'running':
                urls[service] = None
                continue
            try:
                urls[service] = lab.service_url(service)
            except ValueError as error:
                urls[service] = f'unavailable: {error}'
        return {'services': services, 'urls': urls}


def run_probe(args: RunProbeArgs) -> dict[str, Any]:
    probe = args.probe_name
    with _owned_lab() as (lab, client):
        cli_args, skip_reason = resolve_investigation_args(lab, client)
    options = parse_args(cli_args)
    if probe == 'worker_redis_connectivity' and options.runtime_only:
        raise RuntimeError(f'worker_redis_connectivity unavailable: {skip_reason}')
    loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    manager = CollectorManager(loaded)
    try:
        config = build_investigation_config(
            {'container_id': options.redis_id}, {'container_id': options.worker_id},
            redis_host=options.redis_host, redis_port=options.redis_port, helper_image=options.helper_image,
            runtime_only=options.runtime_only)
        config = replace(config, test_ids=(probe,))
        result = run_voting_app_investigation(
            loaded, manager, config, DiagnosticPolicy('fixed', (probe,)), StoppingConfig(max_tests=1))
    finally:
        manager.close()
    observation = asdict(result.result.observations[0]) if result.result.observations else None
    event = next((e for e in result.trace if e['event'] == 'observation'), {})
    return _json_safe({
        'probe_name': probe, 'target_service': args.target_service,
        'observation': observation, 'admitted': event.get('admitted', False),
        'admission_reason': event.get('reason'),
        'top_beliefs': _top(result.result.final_beliefs),
        'posterior': result.result.final_beliefs,
        'note': 'Single-probe evidence; use run_investigation for a diagnosis decision.',
    })


def run_investigation(args: RunInvestigationArgs) -> dict[str, Any]:
    global _last_investigation
    with _owned_lab() as (lab, client):
        cli_args, skip_reason = resolve_investigation_args(lab, client)
    options = parse_args([*cli_args, '--max-attempts', str(args.max_attempts),
                          '--confidence-threshold', str(args.confidence_threshold), '--policy', args.policy])
    payload = _json_safe(run_live_investigation_payload(options))
    _last_investigation = payload
    result = payload['investigation']['result']
    return {
        'decision': payload['decision'], 'reason': payload['reason'],
        'diagnosed_hypothesis': payload['diagnosed_hypothesis'],
        'top_beliefs': _top(result['final_beliefs']),
        'posterior': result['final_beliefs'],
        'stopping': payload['stopping'], 'model': payload['model'],
        'tcp_skip_reason': skip_reason,
        'verified_observations': [
            {'test_id': o['test_identifier'], 'outcome': o['observed_outcome']}
            for o in payload['verified_observations']],
        'skipped_checks': payload['skipped_checks'], 'failed_checks': payload['failed_checks'],
    }


def _explain_trace(payload: dict[str, Any]) -> dict[str, Any]:
    result = payload['investigation']['result']
    history = result['belief_history']
    steps = []
    for index, observation in enumerate(result['observations']):
        beliefs = (history[index + 1]['probabilities'] if index + 1 < len(history)
                   else result['final_beliefs'])
        steps.append({'test_id': observation['test_identifier'],
                      'status': observation['execution_status'],
                      'outcome': observation['observed_outcome'],
                      'leader_after': _top(beliefs, 1)[0]})
    return {'source': 'last_investigation', 'decision': payload['decision'], 'reason': payload['reason'],
            'diagnosed_hypothesis': payload['diagnosed_hypothesis'], 'stopping': payload['stopping'],
            'posterior': result['final_beliefs'],
            'steps': steps, 'skipped_checks': payload['skipped_checks'],
            'failed_checks': payload['failed_checks']}


def last_investigation_explanation() -> dict[str, Any] | None:
    """Trace summary of this process's most recent run_investigation call, if any."""
    return _explain_trace(_last_investigation) if _last_investigation is not None else None


def _latest_daemon_explanation() -> dict[str, Any] | None:
    incident = latest_incident(INCIDENTS_PATH)
    if not incident or not isinstance(incident.get('trace'), dict):
        return None
    return {**incident['trace'], 'source': 'daemon_incident', 'incident_at': incident.get('timestamp'),
            'trigger_reason': (incident.get('trigger_event') or {}).get('reason'),
            'degraded': (incident.get('trigger_event') or {}).get('degraded')}


def explain_trace_or_catalogue(args: ExplainArgs) -> dict[str, Any]:
    loaded = load_catalogues(VOTING_APP_CATALOGUE_DIR, research_mode=True)
    if args.hypothesis_id is None:
        if _last_investigation is not None:
            return _explain_trace(_last_investigation)
        daemon_trace = _latest_daemon_explanation()
        if daemon_trace is not None:
            return daemon_trace
        return {'source': 'catalogue', 'note': 'No investigation has run in this session or daemon log.',
                'hypotheses': [{'id': h.identifier, 'description': h.description,
                                'prior': loaded.initial_prior[h.identifier]} for h in loaded.hypotheses]}
    identifier = args.hypothesis_id
    if identifier not in loaded.initial_prior:
        raise KeyError(f'Unknown hypothesis: {identifier}')
    probes = ('redis_runtime_state', 'worker_runtime_state', 'redis_service_health', 'worker_redis_connectivity')
    return _json_safe({
        'source': 'catalogue', 'hypothesis_id': identifier,
        'knowledge': loaded.metadata['knowledge']['hypotheses'].get(identifier),
        'prior': loaded.initial_prior[identifier],
        'likelihoods': {probe: dict(loaded.tests[probe].likelihoods[identifier]) for probe in probes},
        'model_status': loaded.metadata['model'].get('status'),
    })


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Any], dict[str, Any]]

    def openai(self) -> dict[str, Any]:
        return to_openai_tool(self.name, self.description, self.args_model)


TOOL_REGISTRY: dict[str, ToolSpec] = {spec.name: spec for spec in (
    ToolSpec('get_lab_status', 'Report owned Voting App container states and UI URLs.',
             GetLabStatusArgs, get_lab_status),
    ToolSpec('run_probe', 'Execute one catalogued diagnostic probe once against its lab service.',
             RunProbeArgs, run_probe),
    ToolSpec('run_investigation',
             'Run one Bayesian investigation over the 4 live probes; returns DIAGNOSED or ABSTAIN.',
             RunInvestigationArgs, run_investigation),
    ToolSpec('explain_trace_or_catalogue',
             'Explain the last investigation trace, or a catalogue hypothesis and its likelihoods.',
             ExplainArgs, explain_trace_or_catalogue),
)}


def openai_tools() -> list[dict[str, Any]]:
    return [spec.openai() for spec in TOOL_REGISTRY.values()]


def dispatch(name: str, arguments: str | dict[str, Any] | None = None) -> ToolResult:
    """Validate and run a tool call; failures are returned as data, never raised."""
    spec = TOOL_REGISTRY.get(name)
    if spec is None:
        return ToolResult(ok=False, tool=name, error=f'Unknown tool: {name}')
    try:
        raw = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else (arguments or {})
        if not isinstance(raw, dict):
            raise TypeError('Tool arguments must be a JSON object')
        validated = spec.args_model.model_validate(raw)
    except (ValueError, TypeError) as error:
        detail = '; '.join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}"
                           for e in error.errors()) if isinstance(error, ValidationError) else str(error)
        return ToolResult(ok=False, tool=name, error=f'Invalid arguments: {detail}')
    try:
        return ToolResult(ok=True, tool=name, data=spec.handler(validated))
    except Exception as error:
        return ToolResult(ok=False, tool=name, error=f'{type(error).__name__}: {error}')
