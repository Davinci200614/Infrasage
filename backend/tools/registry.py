"""LLM tool registry: evidence (facts), inference (Bayesian ranking) and one sandbox action.

No tool changes the real lab: none restores, starts, stops or restarts it, or reads
experiment data. Evidence tools never feed likelihood updates. The one writing tool,
``validate_in_twin``, injects catalogued faults only into disposable sandbox copies,
exists only when the operator opts in, and its evidence never enters the posterior.
"""
from dataclasses import dataclass
import json
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from backend.tools.diagnosis import (
    NULL_HYPOTHESES, assess_investigation, catalogue_counts, compare_hypotheses, explain_hypothesis, get_investigation, last_investigation_explanation, run_investigation,
    run_probe,
)
from backend.tools.evidence import (
    check_connectivity, explain_path, get_config_diff, get_logs, get_recent_events, inspect_service, list_services,
)
from backend.tools.incident_tools import get_incident, list_incidents
from backend.tools import twin_validation
from backend.tools.schemas import (
    AssessInvestigationArgs, CompareHypothesesArgs, ConfigDiffArgs, ConnectivityArgs, ExplainHypothesisArgs, ExplainPathArgs,
    GetIncidentArgs, GetInvestigationArgs, GetLogsArgs, InspectServiceArgs, ListIncidentsArgs, ListServicesArgs,
    RecentEventsArgs, RunInvestigationArgs, RunProbeArgs, ToolResult, ValidateInTwinArgs, to_openai_tool,
)

from lab.voting_app_descriptor import VOTING_APP

__all__ = ['TOOL_REGISTRY', 'ToolSpec', 'dispatch', 'last_investigation_explanation', 'openai_tools']

_COUNTS = catalogue_counts()
_SERVICES = ', '.join(VOTING_APP.services)
_NULL = ', '.join(NULL_HYPOTHESES)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Any], dict[str, Any]]
    layer: str
    # None means always available; otherwise the tool exists only while this returns True.
    enabled: Callable[[], bool] | None = None

    def available(self) -> bool:
        return self.enabled is None or self.enabled()

    def openai(self) -> dict[str, Any]:
        return to_openai_tool(self.name, self.description, self.args_model)


_SPECS = (
    # Evidence layer: raw, bounded, redacted facts.
    ToolSpec('list_services', (
        f'Start here. Lists the {len(VOTING_APP.services)} owned {VOTING_APP.application} services '
        f'({_SERVICES}) with status, health, restart count, image, attached networks with IPs, exposed TCP ports and UI URLs. '
        'Services can only talk to each other over a shared network.'),
        ListServicesArgs, list_services, 'evidence'),
    ToolSpec('inspect_service', (
        'Container details for one service: status, exit code, OOM kill, Docker error, start/finish times, '
        'restart count, health status with the last health-check outputs, command, networks and ports. '
        'Use it to explain why a container stopped or is unhealthy. Environment variables are never returned.'),
        InspectServiceArgs, inspect_service, 'evidence'),
    ToolSpec('get_logs', (
        'Recent container log lines for one service, newest last, credentials redacted, at most 8,000 characters. '
        'Filter with a plain substring (for example "error" or "timeout"). Use it to find the application-level '
        'cause behind a crash, restart or failed connection.'),
        GetLogsArgs, get_logs, 'evidence'),
    ToolSpec('get_recent_events', (
        'Docker lifecycle events for owned services: die, stop, kill, oom, restart, start, health changes and '
        'network connect/disconnect. Use it to establish what changed and in which order.'),
        RecentEventsArgs, get_recent_events, 'evidence'),
    ToolSpec('test_connectivity', (
        'Open one TCP connection from one service\'s network namespace to another service\'s exposed port '
        '(services must share a network; list_services shows networks and ports). Returns connected, refused, timeout, '
        'dns_error, network_unreachable, or no_shared_network without probing. A fact check only; it never '
        'changes the Bayesian posterior.'),
        ConnectivityArgs, check_connectivity, 'evidence'),
    ToolSpec('explain_path', (
        'Static network path between two owned services: their attached networks and IPs, the shared '
        'networks, the destination exposed TCP ports and whether the path can work. It reads Docker '
        'metadata only and opens no connection. Use test_connectivity for a real TCP check.'),
        ExplainPathArgs, explain_path, 'evidence'),
    ToolSpec('get_config_diff', (
        'Compare each owned container with its image defaults and the manifest: image identity, an '
        'overridden command, and environment keys added, removed or changed. Environment values are '
        'never returned. Use it to find a wrong endpoint or a replaced image that no probe can see.'),
        ConfigDiffArgs, get_config_diff, 'evidence'),
    # Inference layer: catalogued probes and Bayesian ranking.
    ToolSpec('run_probe', (
        f'Execute one catalogued Bayesian probe once ({_COUNTS["probes"]} live probes): runtime and process '
        'state, service health checks, TCP reachability between services, HTTP checks, network attachment, '
        'endpoint configuration, exit reason and log signature, and host CPU, memory and disk pressure. '
        'Returns the observation and the single-probe '
        'posterior; not a diagnosis.'),
        RunProbeArgs, run_probe, 'inference'),
    ToolSpec('run_investigation', (
        f'Bayesian ranking over {_COUNTS["hypotheses"]} catalogued hypotheses ({_COUNTS["faults"]} faults plus '
        f'{_NULL}) using {_COUNTS["probes"]} live probes that cover every service and the host. Returns HEALTHY '
        f'when {_NULL} reaches the threshold, DIAGNOSED '
        'with a fault hypothesis when it does, otherwise ABSTAIN (insufficient evidence). Research model '
        f'calibrated on {VOTING_APP.application} fault-injection runs; rows listed in the model assumptions '
        'remain engineering estimates. '
        'Returns an investigation_id for get_investigation. To continue after an '
        'ABSTAIN, call it again with resume_from set to that id and include_tests set '
        'to the probes that separate the leaders. The engine keeps the posterior and '
        'never re-runs a probe or evidence group that already reported.'),
        RunInvestigationArgs, run_investigation, 'inference'),
    ToolSpec('assess_investigation', (
        'Call after every run_investigation. A deterministic critique of that stored result: the leader '
        'and runner-up with the margin between them, entropy, whether the leader is observable live or is '
        'the open-world cause, observations that contradict the leader, collection failures (not faults), '
        'the unused probes that best separate the two leaders, and a recommended_action: accept, refine '
        '(with a ready resume_from/include_tests call), broaden (gather facts with evidence tools) or '
        'abstain. It runs no probe and computes no new probability.'),
        AssessInvestigationArgs, assess_investigation, 'inference'),
    ToolSpec('get_investigation', (
        'Step-by-step trace of an investigation from this session: each probe, its outcome and the leading '
        'hypothesis after it, plus skipped and failed checks.'),
        GetInvestigationArgs, get_investigation, 'inference'),
    ToolSpec('list_incidents', (
        'Incidents captured by the read-only watchdog (./infrasage.sh watch): when, what degraded, and the '
        'automatic investigation verdict. Newest first.'),
        ListIncidentsArgs, list_incidents, 'inference'),
    ToolSpec('get_incident', (
        'Full record of one watchdog incident (latest if no ID): trigger events, degraded services, '
        'verdict, posterior and investigation steps.'),
        GetIncidentArgs, get_incident, 'inference'),
    ToolSpec('explain_hypothesis', (
        f'Catalogue knowledge. With no ID: all {_COUNTS["hypotheses"]} hypotheses with priors and whether the live probes can observe '
        'them. With an ID: description, prior, likelihoods for every live probe, the outcome pattern that would '
        'support it, and catalogue relationships.'),
        ExplainHypothesisArgs, explain_hypothesis, 'inference'),
    ToolSpec('compare_hypotheses', (
        'Catalogue-only comparison of two hypotheses: the live probes that separate them most, the '
        'likelihood of the most different outcome under each, and whether each one is observable live. '
        'Use it to choose the next targeted probe. It computes no posterior.'),
        CompareHypothesesArgs, compare_hypotheses, 'inference'),
    # Sandbox action: writes only to disposable sandbox copies, never to the real lab.
    ToolSpec('validate_in_twin', (
        'Validate one or two causes in the digital twin. Each named cause is injected into its own '
        'disposable sandbox copy of the lab (never the real lab), the same probes run there, and the '
        'pattern is compared with the real lab. Returns interpretation: confirmed (only that cause '
        'reproduces the real pattern), refuted (it does not; differing_probes lists the probes to '
        'check next with run_investigation resume_from/include_tests), not_testable (no sandbox fault '
        'exists for it) or inconclusive. Takes minutes. Sandbox evidence never changes a probability. '
        'At most once per message.'),
        ValidateInTwinArgs, twin_validation.validate_in_twin, 'sandbox_action', twin_validation.enabled),
)
TOOL_REGISTRY: dict[str, ToolSpec] = {spec.name: spec for spec in _SPECS}


def openai_tools() -> list[dict[str, Any]]:
    return [spec.openai() for spec in TOOL_REGISTRY.values() if spec.available()]


def dispatch(name: str, arguments: str | dict[str, Any] | None = None) -> ToolResult:
    """Validate and run a tool call; failures are returned as data, never raised."""
    spec = TOOL_REGISTRY.get(name)
    if spec is None:
        return ToolResult(ok=False, tool=name, error=f'Unknown tool: {name}')
    if not spec.available():
        return ToolResult(ok=False, tool=name, error=f'{name} is disabled on this server')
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
        data = spec.handler(validated)
    except Exception as error:
        return ToolResult(ok=False, tool=name, error=f'{type(error).__name__}: {error}')
    warnings = data.pop('_warnings', []) if isinstance(data, dict) else []
    return ToolResult(ok=True, tool=name, data=data, warnings=warnings)
