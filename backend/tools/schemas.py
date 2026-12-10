"""Pydantic argument schemas and OpenAI/Ollama function-tool export."""
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from lab.apps.registry import active_app

# Names come only from the active app's adapter descriptor; never add a second list here.
APP = active_app()
DESCRIPTOR = APP.descriptor
PROBE_SERVICES: dict[str, str] = dict(DESCRIPTOR.live_probes)
SERVICE_NAMES = DESCRIPTOR.services
ProbeName = Literal[tuple(PROBE_SERVICES)]
ServiceName = Literal[tuple(SERVICE_NAMES)]
TargetService = ServiceName
StreamName = Literal['both', 'stdout', 'stderr']
PolicyName = Literal['ratio', 'information_gain', 'weighted', 'fixed']
IDENTIFIER = r'^[a-z][a-z0-9_]*$'
INVESTIGATION_ID = r'^[0-9a-f]{12}$'
INCIDENT_ID = r'^(?:[0-9a-f]{32}|line-[1-9][0-9]*)$'


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ListServicesArgs(ToolArgs):
    pass


class InspectServiceArgs(ToolArgs):
    service: ServiceName = Field(description='Owned service to inspect.')


class GetLogsArgs(ToolArgs):
    service: ServiceName = Field(description='Owned service whose container logs to read.')
    tail: StrictInt = Field(100, ge=1, le=500, description='Most recent lines to return.')
    since_seconds: StrictInt = Field(900, ge=1, le=86_400, description='Only lines from this many seconds ago.')
    contains: str | None = Field(None, min_length=1, max_length=200,
                                 description='Case-insensitive substring filter (not a regex).')
    stream: StreamName = Field('both', description='Which output stream to read.')


class RecentEventsArgs(ToolArgs):
    since_seconds: StrictInt = Field(600, ge=1, le=3_600, description='Look-back window in seconds.')
    service: ServiceName | None = Field(None, description='Only events for this service.')
    limit: StrictInt = Field(50, ge=1, le=100, description='Most recent events to return.')


class ExplainPathArgs(ToolArgs):
    from_service: ServiceName = Field(description='Service that would open the connection.')
    to_service: ServiceName = Field(description='Destination service.')
    port: StrictInt | None = Field(
        None, ge=1, le=65_535, description='Optional destination TCP port to check against the exposed ports.')

    @model_validator(mode='after')
    def _distinct_services(self):
        if self.from_service == self.to_service:
            raise ValueError('from_service and to_service must differ')
        return self


class ConfigDiffArgs(ToolArgs):
    service: ServiceName | None = Field(None, description='One owned service; omit for all five.')


class ConnectivityArgs(ToolArgs):
    from_service: ServiceName = Field(description='Service whose network namespace opens the connection.')
    to_service: ServiceName = Field(description='Destination service.')
    port: StrictInt = Field(ge=1, le=65_535, description='Destination TCP port; must be exposed by to_service.')

    @model_validator(mode='after')
    def _distinct_services(self):
        if self.from_service == self.to_service:
            raise ValueError('from_service and to_service must differ')
        return self


class RunProbeArgs(ToolArgs):
    probe_name: ProbeName = Field(description='Catalogued probe to execute once.')
    target_service: TargetService | None = Field(
        None, description='Optional; inferred from probe_name. If given it must match the probe.')

    @model_validator(mode='after')
    def _service_matches_probe(self):
        expected = PROBE_SERVICES[self.probe_name]
        if self.target_service is not None and self.target_service != expected:
            raise ValueError(f'{self.probe_name} runs against {expected}, not {self.target_service}')
        return self


class RunInvestigationArgs(ToolArgs):
    policy: PolicyName = Field('ratio', description='Test-selection policy.')
    confidence_threshold: float = Field(0.80, gt=0, le=1,
                                        description='Posterior required to diagnose.')
    max_attempts: StrictInt = Field(8, ge=0, le=20, description='Maximum diagnostic attempts.')
    resume_from: str | None = Field(
        None, pattern=INVESTIGATION_ID,
        description='Continue this investigation: keep its posterior and skip the probes it ran.')
    include_tests: list[ProbeName] | None = Field(
        None, description='Run only these probes in this round. Omit to let the planner choose.')
    run_all_included: StrictBool = Field(
        False, description=('With include_tests: run every included probe before the confidence '
                            'threshold may stop the round (used to check a HEALTHY result).'))

    @model_validator(mode='after')
    def _run_all_needs_tests(self):
        if self.run_all_included and not self.include_tests:
            raise ValueError('run_all_included requires include_tests')
        if self.include_tests and self.run_all_included and len(self.include_tests) > self.max_attempts:
            raise ValueError('max_attempts must cover every included probe when run_all_included is set')
        return self


class CompareHypothesesArgs(ToolArgs):
    hypothesis_a: str = Field(pattern=r'^[a-z][a-z0-9_]*$', description='First catalogue hypothesis id.')
    hypothesis_b: str = Field(pattern=r'^[a-z][a-z0-9_]*$', description='Second catalogue hypothesis id.')


class GetInvestigationArgs(ToolArgs):
    investigation_id: str | None = Field(
        None, pattern=INVESTIGATION_ID, description='ID returned by run_investigation; omit for the latest.')


class AssessInvestigationArgs(ToolArgs):
    investigation_id: str | None = Field(
        None, pattern=INVESTIGATION_ID, description='ID returned by run_investigation; omit for the latest.')


class ValidateInTwinArgs(ToolArgs):
    hypotheses: list[str] = Field(
        min_length=1, max_length=2,
        description='One or two catalogue causes to reproduce in disposable sandboxes, strongest first.')
    investigation_id: str | None = Field(
        None, pattern=INVESTIGATION_ID, description='The investigation these causes came from, for the trace.')

    @model_validator(mode='after')
    def _distinct_identifiers(self):
        if any(not re.fullmatch(IDENTIFIER, h) for h in self.hypotheses):
            raise ValueError('hypotheses must be catalogue identifiers')
        if len(set(self.hypotheses)) != len(self.hypotheses):
            raise ValueError('hypotheses must differ')
        return self


class ListIncidentsArgs(ToolArgs):
    limit: StrictInt = Field(10, ge=1, le=50, description='Most recent daemon incidents to list.')


class GetIncidentArgs(ToolArgs):
    incident_id: str | None = Field(
        None, pattern=INCIDENT_ID, description='ID from list_incidents; omit for the latest incident.')


class ExplainHypothesisArgs(ToolArgs):
    hypothesis_id: str | None = Field(
        None, pattern=IDENTIFIER, description='Catalogue hypothesis; omit to list all hypotheses.')


class ToolResult(BaseModel):
    ok: bool
    tool: str
    data: Any = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)


def _inline_refs(node: Any, definitions: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if '$ref' in node:
            return _inline_refs(definitions[node['$ref'].rsplit('/', 1)[-1]], definitions)
        return {key: _inline_refs(value, definitions) for key, value in node.items()
                if key not in ('title', '$defs')}
    if isinstance(node, list):
        return [_inline_refs(item, definitions) for item in node]
    return node


def to_openai_tool(name: str, description: str, model: type[BaseModel]) -> dict[str, Any]:
    """Return a function-tool definition accepted by OpenAI and Ollama chat APIs."""
    schema = model.model_json_schema()
    parameters = _inline_refs(schema, schema.get('$defs', {}))
    parameters.setdefault('properties', {})
    parameters['type'] = 'object'
    parameters['additionalProperties'] = False
    return {'type': 'function',
            'function': {'name': name, 'description': description, 'parameters': parameters}}
