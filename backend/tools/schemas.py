"""Pydantic argument schemas and OpenAI/Ollama function-tool export."""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

ProbeName = Literal[
    'redis_runtime_state',
    'worker_runtime_state',
    'redis_service_health',
    'worker_redis_connectivity',
]
TargetService = Literal['redis', 'worker']
PolicyName = Literal['ratio', 'information_gain', 'weighted', 'fixed']

# Must agree with lab.voting_app_diagnostics.VotingAppDiagnostics target bindings.
PROBE_SERVICES: dict[str, str] = {
    'redis_runtime_state': 'redis',
    'redis_service_health': 'redis',
    'worker_runtime_state': 'worker',
    'worker_redis_connectivity': 'worker',
}


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra='forbid')


class GetLabStatusArgs(ToolArgs):
    pass


class RunProbeArgs(ToolArgs):
    probe_name: ProbeName = Field(description='Catalogued probe to execute once.')
    target_service: TargetService = Field(description='Lab service the probe is bound to.')

    @model_validator(mode='after')
    def _service_matches_probe(self):
        expected = PROBE_SERVICES[self.probe_name]
        if self.target_service != expected:
            raise ValueError(f'{self.probe_name} runs against {expected}, not {self.target_service}')
        return self


class RunInvestigationArgs(ToolArgs):
    policy: PolicyName = Field('ratio', description='Test-selection policy.')
    confidence_threshold: float = Field(0.80, gt=0, le=1,
                                        description='Posterior required to diagnose.')
    max_attempts: StrictInt = Field(5, ge=0, le=10, description='Maximum diagnostic attempts.')


class ExplainArgs(ToolArgs):
    hypothesis_id: str | None = Field(
        None, pattern=r'^[a-z][a-z0-9_]*$',
        description='Catalogue hypothesis to explain; omit to explain the last investigation trace.')


class ToolResult(BaseModel):
    ok: bool
    tool: str
    data: Any = None
    error: str | None = None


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
