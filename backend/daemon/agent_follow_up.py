"""Optional follow-up: after the watchdog's own investigation, ask the chat agent about the incident.

Opt-in (``./infrasage.sh watch --agent`` or ``INFRASAGE_WATCH_AGENT=1``). The agent uses the
same tools, budgets and process-wide lock as a console chat, so it stays read-only towards the
lab (and sandbox-only when validation is on). Its answer is stored, bounded, on the incident
line; the watchdog's own verdict is never changed by it.
"""
from __future__ import annotations

import time
from typing import Any, Callable
import uuid

MAX_REPLY = 4_000
STEP_FIELDS = ('name', 'label', 'summary', 'layer', 'ok', 'duration_ms')


def incident_question(problems: dict[str, list[str]], restarts: list[str], data: dict[str, Any]) -> str:
    """The question the operator would type, built only from what the watchdog saw."""
    seen = '; '.join(f"{service} {', '.join(signs)}".replace('=', ' ') for service, signs in sorted(problems.items()))
    if restarts:
        seen = (seen + '; ' if seen else '') + 'restarted: ' + ', '.join(restarts)
    verdict = data.get('decision') or 'no verdict (the investigation failed)'
    leader = data.get('diagnosed_hypothesis')
    return ('The watchdog just recorded an incident: ' + (seen or 'a change in the owned services') +
            f'. Its own investigation said {verdict}' + (f' with leader {leader}' if leader else '') +
            '. Investigate it, check that result, and tell me what is wrong and what to do.')


def make_follow_up(agent) -> Callable[[dict[str, Any], dict[str, list[str]], list[str]], dict[str, Any]]:
    def follow_up(investigation_data, problems, restarts) -> dict[str, Any]:
        try:
            if agent.health().get('mode') != 'llm':
                return {'skipped': 'no LLM provider is configured, so no agent run'}
            question = incident_question(problems, restarts, investigation_data)
            started = time.monotonic()
            result = agent.chat(question, include_context=True)
            return {
                'run_id': uuid.uuid4().hex[:12],
                'question': question,
                'mode': result.get('mode'),
                'reply': (result.get('reply') or '')[:MAX_REPLY],
                'rounds': result.get('rounds') or [],
                'steps': [{key: call.get(key) for key in STEP_FIELDS} for call in result.get('tool_calls') or []],
                'duration_seconds': round(time.monotonic() - started, 1),
            }
        except Exception as error:  # the incident is still recorded
            return {'error': f'{type(error).__name__}: {error}'}
    return follow_up
