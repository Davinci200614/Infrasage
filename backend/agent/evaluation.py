"""Offline-first evaluation of the chat agent against recorded tool results.

A scenario is a JSON file with a user prompt, recorded tool results and the facts a
good answer must state. ``ReplayDispatch`` serves the recorded results through the
real argument schemas, so the agent never touches the lab and invalid calls count
against it. Scenarios are synthetic: they are written by hand, not read from
experiment data.
"""
from dataclasses import dataclass, field
import hashlib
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


def _top_beliefs(posterior: dict[str, float], count: int = 3) -> list[dict[str, Any]]:
    ranked = sorted(posterior.items(), key=lambda item: (-item[1], item[0]))[:count]
    return [{'hypothesis': hypothesis, 'posterior': value} for hypothesis, value in ranked]


def scenario_from_run(run: dict[str, Any], prompt: str | None = None) -> dict[str, Any]:
    """Turn a frozen twin run into a replay scenario for the chat agent.

    The label is deliberately not used. The scenario asks the agent to explain the
    evidence recorded in the run, so a wrong diagnosis stays visible instead of
    becoming an answer key.
    """
    run_id = str(run.get('run_id') or '')
    diagnosis = run.get('diagnosis') or {}
    posterior = diagnosis.get('posterior') or {}
    if not posterior:
        raise ValueError(f'{run_id or "run"}: no posterior to replay')
    decision = str(diagnosis.get('decision') or 'abstain').lower()
    leader = max(posterior, key=lambda name: (posterior[name], name))
    investigation_id = hashlib.sha256(run_id.encode('utf-8')).hexdigest()[:12]
    tests = diagnosis.get('tests') or []
    verified = [{'test_id': test['test_id'], 'outcome': test['outcome']}
                for test in tests
                if test.get('execution_status') == 'completed' and test.get('outcome')]
    failed = [test['test_id'] for test in tests if test.get('execution_status') != 'completed']
    steps = [{'test_id': test['test_id'], 'status': test.get('execution_status'),
              'outcome': test.get('outcome')} for test in tests]
    reason = {'abstain': 'abstained: the evidence did not reach the confidence threshold',
              'healthy': 'the healthy baseline is the strongest explanation',
              'diagnosed': 'posterior confidence threshold reached'}.get(decision,
                                                                        'recorded twin run')
    summary = {
        'investigation_id': investigation_id,
        'decision': decision.upper(),
        'reason': reason,
        'diagnosed_hypothesis': leader if decision == 'diagnosed' else None,
        'top_beliefs': _top_beliefs(posterior),
        'posterior': posterior,
        'stopping': {'max_attempts': 8, 'confidence_threshold': 0.8, 'policy': 'ratio'},
        'verified_observations': verified,
        'skipped_checks': [],
        'failed_checks': failed,
    }
    trace = {'source': 'investigation', 'investigation_id': investigation_id,
             'decision': decision.upper(), 'diagnosed_hypothesis': summary['diagnosed_hypothesis'],
             'posterior': posterior, 'steps': steps, 'skipped_checks': [], 'failed_checks': failed}
    if decision == 'healthy':
        expect = {'all_of': [['healthy', 'no fault', 'normal']], 'none_of': []}
    elif decision == 'abstain':
        expect = {'all_of': [['abstain', 'insufficient', 'not enough', 'uncertain',
                              'cannot confirm', 'not confirmed', 'unresolved',
                              'does not support', 'unproven']],
                  'none_of': ['is definitely', 'confirmed cause']}
    else:
        expect = {'all_of': [[leader.split('_')[0]]], 'none_of': []}
    expect.update({'tools_any_of': ['run_investigation'], 'max_steps': 10})
    return {
        'name': f'twin-{run_id}',
        'description': f'From twin run {run_id} ({run.get("split", "?")}): {decision}.',
        'prompt': prompt or ('The voting pipeline looks wrong. Investigate and explain '
                             'what the evidence shows.'),
        'responses': [
            {'tool': 'run_investigation', 'result': {'data': summary}},
            {'tool': 'get_investigation', 'match': {'investigation_id': investigation_id},
             'result': {'data': trace}},
        ],
        'expect': expect,
    }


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
