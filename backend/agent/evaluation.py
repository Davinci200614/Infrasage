"""Offline-first evaluation of the chat agent against recorded tool results.

A scenario is a JSON file with a user prompt, recorded tool results and the facts a
good answer must state. ``ReplayDispatch`` serves the recorded results through the
real argument schemas, so the agent never touches the lab and invalid calls count
against it. Scenarios are synthetic: they are written by hand, not read from
experiment data.
"""
from dataclasses import dataclass, field
import json
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend.tools.registry import TOOL_REGISTRY
from backend.tools.schemas import ToolResult

FIXTURES_DIR = Path(__file__).resolve().parents[2] / 'tests/agent_eval/fixtures'
# Decimal numbers as written in a reply, optionally as a percentage ("0.815", "81.5%").
DECIMAL = re.compile(r'(?<![\w.])(\d+\.\d+)(\s?%)?(?![\w.]*\d)')


def load_scenarios(directory: str | Path = FIXTURES_DIR) -> list[dict[str, Any]]:
    scenarios = []
    for path in sorted(Path(directory).glob('*.json')):
        scenario = json.loads(path.read_text(encoding='utf-8'))
        for key in ('name', 'prompt', 'responses', 'expect'):
            if key not in scenario:
                raise ValueError(f'{path.name}: missing {key}')
        scenarios.append(scenario)
    return scenarios


@dataclass
class ReplayDispatch:
    """Drop-in for ``backend.tools.dispatch`` that serves a scenario's recorded results."""
    scenario: dict[str, Any]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, name: str, arguments: str | dict[str, Any] | None = None) -> ToolResult:
        record = {'name': name, 'arguments': arguments, 'valid': False}
        self.calls.append(record)
        spec = TOOL_REGISTRY.get(name)
        if spec is None:
            return ToolResult(ok=False, tool=name, error=f'Unknown tool: {name}')
        try:
            raw = json.loads(arguments) if isinstance(arguments, str) and arguments.strip() else (arguments or {})
            validated = spec.args_model.model_validate(raw).model_dump(exclude_none=True)
        except (ValueError, TypeError, ValidationError) as error:
            return ToolResult(ok=False, tool=name, error=f'Invalid arguments: {error}')
        record.update(valid=True, arguments=validated)
        for response in self.scenario['responses']:
            match = response.get('match') or {}
            if response['tool'] == name and all(validated.get(key) == value for key, value in match.items()):
                result = response['result']
                record['result'] = result
                return ToolResult(ok=result.get('ok', True), tool=name, data=result.get('data'),
                                  error=result.get('error'), warnings=result.get('warnings', []))
        return ToolResult(ok=False, tool=name, error='No recorded result for this call in the scenario.')


def _numbers(value) -> list[float]:
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    if isinstance(value, str):
        return [float(match) for match in re.findall(r'\d+\.\d+', value)]
    if isinstance(value, dict):
        return [number for item in value.values() for number in _numbers(item)]
    if isinstance(value, list):
        return [number for item in value for number in _numbers(item)]
    return []


def ungrounded_numbers(reply: str, sources: list[Any]) -> list[str]:
    """Decimals in the reply that no source value supports at the precision written."""
    known = [number for source in sources for number in _numbers(source)]
    missing = []
    for match in DECIMAL.finditer(reply):
        written, percent = match.group(1), bool(match.group(2))
        value = float(written) / (100 if percent else 1)
        decimals = len(written.split('.')[1]) + (2 if percent else 0)
        tolerance = 0.5 * 10 ** -decimals + 1e-12
        if not any(abs(number - value) <= tolerance for number in known):
            missing.append(match.group(0).strip())
    return missing


def score(scenario: dict[str, Any], reply: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Every ``all_of`` group needs one of its terms in the reply; no ``none_of`` term may appear.

    Every decimal number in the reply must be supported by a tool result the agent
    received (or by the user's prompt): quoted figures are checked, not just keywords.
    """
    expect = scenario['expect']
    text = reply.casefold()
    missing = [group for group in expect.get('all_of', [])
               if not any(term.casefold() in text for term in group)]
    forbidden = [term for term in expect.get('none_of', []) if term.casefold() in text]
    invalid = [call['name'] for call in calls if not call['valid']]
    used = {call['name'] for call in calls if call['valid']}
    required = [tool for tool in expect.get('tools_any_of', []) if tool in used]
    tools_ok = not expect.get('tools_any_of') or bool(required)
    steps_ok = len(calls) <= expect.get('max_steps', 10)
    ungrounded = ungrounded_numbers(reply, [scenario['prompt'], *(call.get('result') for call in calls)])
    return {'scenario': scenario['name'], 'passed': not missing and not forbidden and not invalid
            and tools_ok and steps_ok and not ungrounded,
            'missing': missing, 'forbidden': forbidden, 'invalid_calls': invalid,
            'ungrounded_numbers': ungrounded,
            'tools_used': sorted(used), 'steps': len(calls), 'tools_ok': tools_ok, 'steps_ok': steps_ok}


def run_scenario(scenario: dict[str, Any], make_agent) -> dict[str, Any]:
    """Run one scenario with ``make_agent(tool_dispatch)`` returning a ChatAgent-like object."""
    replay = ReplayDispatch(scenario)
    agent = make_agent(replay)
    try:
        result = agent.chat(scenario['prompt'])
    finally:
        close = getattr(agent, 'close', None)
        if close is not None:
            close()
    return {**score(scenario, result['reply'], replay.calls), 'mode': result['mode'], 'reply': result['reply']}
