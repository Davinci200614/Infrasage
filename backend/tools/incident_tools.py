"""Tools over the read-only watchdog's incident log."""
from typing import Any

from backend.daemon.incidents import INCIDENTS_PATH, read_incidents
from backend.tools.lab_access import APP
from lab.apps.registry import DEFAULT as DEFAULT_APP
from backend.tools.schemas import GetIncidentArgs, ListIncidentsArgs

LEGACY_APPLICATION = DEFAULT_APP  # incidents recorded before they named their application


def _records() -> list[dict[str, Any]]:
    """The active application's incidents only: one log serves every app's watchdog."""
    return [record for record in read_incidents(INCIDENTS_PATH)
            if (record.get('application') or LEGACY_APPLICATION) == APP.name]


def _investigation(record: dict[str, Any]) -> dict[str, Any]:
    result = record.get('investigation_result') or {}
    return result.get('data') or {} if result.get('ok') else {}


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    trigger = record.get('trigger_event') or {}
    data = _investigation(record)
    return {'incident_id': record['incident_id'], 'application': record.get('application') or LEGACY_APPLICATION,
            'timestamp': record.get('timestamp'),
            'trigger_reason': trigger.get('reason'), 'degraded': trigger.get('degraded'),
            'restarted': trigger.get('restarted'),
            'decision': data.get('decision'), 'diagnosed_hypothesis': data.get('diagnosed_hypothesis'),
            'investigation_ok': (record.get('investigation_result') or {}).get('ok'),
            'agent': _agent_summary(record.get('agent_run'))}


def _agent_summary(run: Any) -> dict[str, Any] | None:
    """The agent follow-up in one line: its verdict, or why it did not run."""
    if not isinstance(run, dict):
        return None
    if 'reply' not in run:
        return {'status': 'skipped' if 'skipped' in run else 'failed', 'note': run.get('skipped') or run.get('error')}
    first = next((line.strip() for line in str(run['reply']).splitlines() if line.strip()), '')
    return {'status': 'answered', 'run_id': run.get('run_id'), 'verdict': first.replace('**', '')[:300],
            'rounds': len(run.get('rounds') or []), 'steps': len(run.get('steps') or [])}


def list_incidents(args: ListIncidentsArgs) -> dict[str, Any]:
    records = _records()
    newest = list(reversed(records))[:args.limit]
    return {'total': len(records), 'incidents': [_summary(record) for record in newest]}


def get_incident(args: GetIncidentArgs) -> dict[str, Any]:
    records = _records()
    if not records:
        raise LookupError('No daemon incidents recorded; run ./infrasage.sh watch to capture them.')
    if args.incident_id is None:
        record = records[-1]
    else:
        record = next((r for r in records if r['incident_id'] == args.incident_id), None)
        if record is None:
            raise LookupError(f'Unknown incident: {args.incident_id}')
    trigger = record.get('trigger_event') or {}
    trace = record.get('trace') if isinstance(record.get('trace'), dict) else {}
    return {
        **trace, **_summary(record), 'source': 'daemon_incident', 'incident_at': record.get('timestamp'),
        'events': trigger.get('events', []), 'suppressed_repeats': trigger.get('suppressed_repeats'),
        'investigation_error': (record.get('investigation_result') or {}).get('error'),
        'agent_run': record.get('agent_run'),
    }
