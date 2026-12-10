"""Optional sign-in for the console and the server-side chat store.

With ``INFRASAGE_CONSOLE_TOKEN`` set (process environment or ``.env``), every ``/api/``
route except the session routes requires either ``Authorization: Bearer <token>`` or the
HttpOnly session cookie that ``POST /api/login`` sets. The cookie holds an HMAC of the
token, never the token. Without the setting the console stays open, as a local prototype
bound to 127.0.0.1 is by default.

Chats are kept per application in ``experiments/data/agent/chats/<app>.json`` so a
conversation survives a browser change; the browser's copy stays the offline cache.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / '.env'
SWITCH = 'INFRASAGE_CONSOLE_TOKEN'
COOKIE = 'infrasage_session'
OPEN_PATHS = ('/api/session', '/api/login', '/api/logout')
CHATS_DIR = ROOT / 'experiments/data/agent/chats'
MAX_CHATS = 200
MAX_CHAT_BYTES = 4 * 1024 * 1024
_chat_lock = Lock()
router = APIRouter()


def configured_token() -> str:
    value = os.getenv(SWITCH, '').strip()
    if not value and ENV_FILE.is_file():
        try:
            from dotenv import dotenv_values
        except ImportError:
            dotenv_values = None
        if dotenv_values is not None:
            value = (dotenv_values(ENV_FILE).get(SWITCH) or '').strip()
    return value


def _session(token: str) -> str:
    return hmac.new(token.encode(), b'infrasage-console-session-v1', hashlib.sha256).hexdigest()


def authorized(request: Request, token: str) -> bool:
    if not token:
        return True
    header = request.headers.get('authorization', '')
    if header.lower().startswith('bearer ') and hmac.compare_digest(header[7:].strip().encode(), token.encode()):
        return True
    cookie = request.cookies.get(COOKIE, '')
    return bool(cookie) and hmac.compare_digest(cookie.encode(), _session(token).encode())


async def require_sign_in(request: Request, call_next):
    """HTTP middleware: refuse /api/ routes without a valid token or session when one is configured."""
    path = request.url.path
    if path.startswith('/api/') and path not in OPEN_PATHS and not authorized(request, configured_token()):
        return JSONResponse({'detail': 'Sign in to use the console.'}, status_code=401)
    return await call_next(request)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: str = Field(min_length=1, max_length=512)


@router.get('/api/session')
def session(request: Request):
    token = configured_token()
    return {'auth_required': bool(token), 'signed_in': authorized(request, token)}


@router.post('/api/login')
def login(body: LoginRequest, response: Response):
    token = configured_token()
    if not token:
        return {'auth_required': False, 'signed_in': True}
    if not hmac.compare_digest(body.token.encode(), token.encode()):
        raise HTTPException(status_code=401, detail='That token is not right.')
    response.set_cookie(COOKIE, _session(token), httponly=True, samesite='strict', path='/', max_age=12 * 3600)
    return {'auth_required': True, 'signed_in': True}


@router.post('/api/logout')
def logout(response: Response):
    response.delete_cookie(COOKIE, path='/')
    return {'signed_in': False}


class ChatStore(BaseModel):
    model_config = ConfigDict(extra='forbid')
    chats: list[dict[str, Any]] = Field(max_length=MAX_CHATS)


def _chat_path() -> Path:
    from backend.tools.lab_access import APP
    return CHATS_DIR / f'{APP.name}.json'


@router.get('/api/chats')
def get_chats():
    path = _chat_path()
    with _chat_lock:
        try:
            stored = json.loads(path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError):
            stored = {'chats': [], 'saved_at': None}
    return stored


@router.put('/api/chats')
def put_chats(body: ChatStore):
    from datetime import datetime, timezone
    chats = [chat for chat in body.chats if isinstance(chat.get('id'), str) and isinstance(chat.get('messages'), list)]
    document = {'chats': chats, 'saved_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    encoded = json.dumps(document, ensure_ascii=False)
    if len(encoded.encode()) > MAX_CHAT_BYTES:
        raise HTTPException(status_code=413, detail='Chats exceed the 4 MiB store; delete old ones.')
    path = _chat_path()
    with _chat_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(encoded, encoding='utf-8')
        temporary.replace(path)
    return {'saved': len(chats), 'saved_at': document['saved_at']}
