"""Read-only diagnostic routes and the prototype browser console."""
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Lock, Thread
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.agent.chat_agent import (
    MAX_HISTORY, MAX_INVESTIGATION_ROUNDS, MAX_INVESTIGATION_SECONDS, MAX_MESSAGE, MAX_PROBES_PER_MESSAGE,
    MAX_TOOL_STEPS, MAX_VALIDATIONS,
)
from backend.tools import TOOL_REGISTRY, dispatch
from backend.tools.diagnosis import catalogue_counts
from backend.tools.schemas import RunInvestigationArgs, ToolResult
from backend.tools.lab_access import APP
from lab.apps.registry import catalogue as app_catalogue
from lab.progress import PROGRESS_CALLBACK

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parent / 'static'
INDEX = STATIC_DIR / 'index.html'
RUN_HISTORY = 8
PROGRESS_EVENTS = 60
_runs: dict[str, dict[str, Any]] = {}
_run_lock = Lock()
_active_run: str | None = None
CHAT_RUN_HISTORY = 8
CHAT_EVENTS = 60
_chat_runs: dict[str, dict[str, Any]] = {}
_chat_lock = Lock()
_active_chat_run: str | None = None
AGENT_TRACE = Path(__file__).resolve().parents[2] / 'experiments/data/agent/chat_runs.jsonl'


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_HISTORY)
    detail: Literal['brief', 'standard', 'detailed'] = 'standard'

    def options(self) -> dict[str, Any]:
        # Only a non-default length is passed, so agents written before the option still work.
        return {} if self.detail == 'standard' else {'detail': self.detail}


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[dict[str, Any]]
    rounds: list[dict[str, Any]] = Field(default_factory=list)
    history: list[dict[str, Any]]
    mode: str
    fallback_reason: str | None = None
    context: str | None = None


def _record_progress(run_id: str, event: dict[str, Any]) -> None:
    with _run_lock:
        run = _runs.get(run_id)
        if run is None:
            return
        run['events'].append({'at': datetime.now(timezone.utc).isoformat(timespec='seconds'), **event})
        if len(run['events']) > PROGRESS_EVENTS:
            del run['events'][:len(run['events']) - PROGRESS_EVENTS]


def _execute_run(run_id: str) -> None:
    token = PROGRESS_CALLBACK.set(lambda event: _record_progress(run_id, event))
    try:
        result = dispatch('run_investigation', {})
        payload = result.model_dump() if hasattr(result, 'model_dump') else result
        with _run_lock:
            run = _runs.get(run_id)
            if run is not None:
                run['result'] = payload
                ok = getattr(result, 'ok', False)
                run['state'] = 'done' if ok else 'error'
                run['error'] = None if ok else getattr(result, 'error', 'Investigation failed')
    except Exception as error:
        with _run_lock:
            run = _runs.get(run_id)
            if run is not None:
                run['state'] = 'error'
                run['error'] = str(error)
    finally:
        PROGRESS_CALLBACK.reset(token)


def _record_chat_event(run_id: str, event: dict[str, Any]) -> None:
    with _chat_lock:
        run = _chat_runs.get(run_id)
        if run is None:
            return
        run['events'].append({'at': datetime.now(timezone.utc).isoformat(timespec='seconds'), **event})
        if len(run['events']) > CHAT_EVENTS:
            del run['events'][:len(run['events']) - CHAT_EVENTS]


def _append_trace(record: dict[str, Any]) -> None:
    """Keep a durable, bounded record. A failed write must never fail the chat."""
    try:
        AGENT_TRACE.parent.mkdir(parents=True, exist_ok=True)
        with AGENT_TRACE.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _execute_chat_run(run_id: str, agent, message: str, history: list[dict[str, Any]],
                      options: dict[str, Any] | None = None) -> None:
    try:
        result = agent.chat(message, history, include_context=True,
                            on_event=lambda event: _record_chat_event(run_id, event), **(options or {}))
    except Exception as error:
        with _chat_lock:
            run = _chat_runs.get(run_id)
            if run is not None:
                run['state'] = 'error'
                run['error'] = str(error)
        return
    with _chat_lock:
        run = _chat_runs.get(run_id)
        if run is not None:
            run['state'] = 'done'
            run['result'] = result
            events = list(run['events'])
        else:
            events = []
    _trace_chat(run_id, message, result, events)


def _trace_chat(run_id: str, message: str, result: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """One bounded JSONL record per finished chat, whichever route served it."""
    _append_trace({
        'run_id': run_id,
        'at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'message': message[:400],
        'mode': result.get('mode'),
        'tools': [call.get('name') for call in result.get('tool_calls') or []],
        'rounds': result.get('rounds'),
        'reply': (result.get('reply') or '')[:2000],
        'events': events,
    })


@router.get('/', include_in_schema=False)
def index():
    return FileResponse(INDEX, media_type='text/html')


@router.get('/api/adapter')
def adapter():
    """Names the console needs, from the active app's descriptor: services, aliases, probes."""
    return {**APP.descriptor.public(), **APP.public()}


@router.get('/api/apps')
def apps():
    """The applications this build can diagnose and the one this server serves."""
    return {'active': APP.name, 'title': APP.title, 'apps': app_catalogue(),
            'note': 'Choose the app at start: ./infrasage.sh --app NAME serve (or INFRASAGE_APP).'}


# The only layer whose tool changes anything, and only in disposable sandboxes.
WRITE_LAYERS = frozenset({'sandbox_action'})


@router.get('/api/tools')
def tools():
    """The agent's toolkit as the console shows it: layer, purpose, availability, writes."""
    return {
        'tools': [{'name': spec.name, 'layer': spec.layer,
                   'summary': spec.description.split('. ')[0].rstrip('.') + '.',
                   'enabled': spec.available(), 'writes': spec.layer in WRITE_LAYERS}
                  for spec in TOOL_REGISTRY.values()],
        'limits': {'rounds': MAX_INVESTIGATION_ROUNDS, 'probes': MAX_PROBES_PER_MESSAGE,
                   'validations': MAX_VALIDATIONS, 'tool_steps': MAX_TOOL_STEPS,
                   'investigation_seconds': MAX_INVESTIGATION_SECONDS},
        'catalogue': catalogue_counts(),
    }


@router.get('/api/health')
def health(request: Request):
    return request.app.state.chat_agent.health()


@router.get('/api/status')
def status() -> ToolResult:
    return dispatch('list_services', {})


@router.get('/api/incidents')
def incidents(limit: int = 10) -> ToolResult:
    return dispatch('list_incidents', {'limit': limit})


@router.get('/api/incidents/latest')
def latest_incident() -> ToolResult:
    return dispatch('get_incident', {})


@router.post('/api/tools/{tool_name}')
def run_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> ToolResult:
    if tool_name not in TOOL_REGISTRY:
        raise HTTPException(status_code=404, detail='Unknown diagnostic tool')
    return dispatch(tool_name, arguments or {})


@router.post('/api/chat', response_model=ChatResponse)
def chat(body: ChatRequest, request: Request):
    result = request.app.state.chat_agent.chat(body.message, body.history, include_context=True, **body.options())
    _trace_chat(uuid4().hex[:12], body.message, result, [])
    return result


@router.post('/api/chat/runs')
def start_chat_run(body: ChatRequest, request: Request):
    global _active_chat_run
    with _chat_lock:
        active = _chat_runs.get(_active_chat_run) if _active_chat_run else None
        if active is not None and active['state'] == 'running':
            raise HTTPException(status_code=409, detail='A chat run is already active')
        run_id = uuid4().hex[:12]
        _chat_runs[run_id] = {'state': 'running', 'events': [], 'result': None, 'error': None}
        _active_chat_run = run_id
        while len(_chat_runs) > CHAT_RUN_HISTORY:
            oldest = next(iter(_chat_runs))
            if oldest == run_id:
                break
            _chat_runs.pop(oldest, None)
    Thread(target=_execute_chat_run,
           args=(run_id, request.app.state.chat_agent, body.message, body.history, body.options()),
           daemon=True).start()
    return {'run_id': run_id}


@router.get('/api/chat/runs/{run_id}')
def chat_run_status(run_id: str):
    with _chat_lock:
        run = _chat_runs.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail='Unknown chat run')
        return {'state': run['state'], 'events': list(run['events']),
                'result': run['result'], 'error': run['error']}


@router.post('/api/investigations')
def start_investigation():
    global _active_run
    with _run_lock:
        active = _runs.get(_active_run) if _active_run else None
        if active is not None and active['state'] == 'running':
            raise HTTPException(status_code=409, detail='An investigation is already running')
        run_id = uuid4().hex[:12]
        _runs[run_id] = {'state': 'running', 'events': [], 'result': None, 'error': None}
        _active_run = run_id
        while len(_runs) > RUN_HISTORY:
            oldest = next(iter(_runs))
            if oldest == run_id:
                break
            _runs.pop(oldest, None)
    Thread(target=_execute_run, args=(run_id,), daemon=True).start()
    return {'run_id': run_id, 'max_attempts': RunInvestigationArgs().max_attempts}


@router.get('/api/investigations/{run_id}')
def investigation_status(run_id: str):
    with _run_lock:
        run = _runs.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail='Unknown investigation')
        return {'state': run['state'], 'events': list(run['events']),
                'result': run['result'], 'error': run['error']}
