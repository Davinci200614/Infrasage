"""The applications InfraSage can diagnose, and the one this process serves.

``INFRASAGE_APP`` (process environment, else ``.env``) names the active app; the default
is the Voting App demo lab. It is read once per process, because the tool schemas are
built from the active app's descriptor at import time. ``./infrasage.sh --app NAME``
sets it for one command.
"""
from __future__ import annotations

from functools import lru_cache
import importlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / '.env'
SWITCH = 'INFRASAGE_APP'
DEFAULT = 'voting-app'
# name -> (module, attribute or factory); modules load only when the app is used
APPS = {
    'voting-app': ('lab.apps.voting_app', 'APP'),
    'flask-mysql': ('lab.apps.flask_mysql.investigation', 'FlaskMysqlApp'),
    'compose': ('lab.apps.compose_app.app', 'from_state'),
}


def configured_name() -> str:
    value = os.getenv(SWITCH, '').strip()
    if not value and ENV_FILE.is_file():
        try:
            from dotenv import dotenv_values
        except ImportError:
            dotenv_values = None
        if dotenv_values is not None:
            value = (dotenv_values(ENV_FILE).get(SWITCH) or '').strip()
    return value or DEFAULT


def get_app(name: str):
    if name not in APPS:
        raise ValueError(f'unknown application {name!r}; choose one of {sorted(APPS)}')
    module, attribute = APPS[name]
    value = getattr(importlib.import_module(module), attribute)
    return value() if callable(value) else value


@lru_cache(maxsize=1)
def active_app():
    return get_app(configured_name())


def catalogue() -> list[dict[str, str]]:
    """The registry, for the console: names and whether each is the active one."""
    active = configured_name()
    return [{'app': name, 'active': name == active} for name in APPS]
