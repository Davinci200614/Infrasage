"""Read-only diagnostic routes and the prototype browser console."""
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.agent.chat_agent import MAX_HISTORY, MAX_MESSAGE
from backend.tools import TOOL_REGISTRY, dispatch
from backend.tools.schemas import ToolResult

router = APIRouter()
INDEX = Path(__file__).resolve().parent / 'static' / 'index.html'


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_HISTORY)


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[dict[str, Any]]
    history: list[dict[str, Any]]
    mode: str
    fallback_reason: str | None = None
    context: str | None = None


@router.get('/', include_in_schema=False)
def index():
    return FileResponse(INDEX, media_type='text/html')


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
    return request.app.state.chat_agent.chat(body.message, body.history, include_context=True)
