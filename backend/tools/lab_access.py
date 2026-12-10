"""Ownership-checked access to the active application's lab and shared result helpers."""
from contextlib import contextmanager
import json
from pathlib import Path
from typing import Any

from lab.apps.registry import active_app

ROOT = Path(__file__).resolve().parents[2]
TOP_BELIEFS = 3
APP = active_app()


@contextmanager
def owned_lab():
    """Yield the active app's ownership-validated lab view and its Docker client."""
    with APP.owned() as context:
        yield context


def network_roles(lab) -> dict[str, str]:
    """Map owned network IDs to their manifest roles (for example ``redis-tier``)."""
    return {lab.owned_network(role).id: role for role in sorted(lab.manifest['networks'])}


def attached_networks(attrs: dict[str, Any], roles: dict[str, str]) -> dict[str, str | None]:
    """Owned networks a container is attached to, with its IP on each."""
    attached = (attrs.get('NetworkSettings') or {}).get('Networks') or {}
    return {roles[entry['NetworkID']]: entry.get('IPAddress') or None
            for entry in attached.values()
            if isinstance(entry, dict) and entry.get('NetworkID') in roles}


def exposed_tcp_ports(attrs: dict[str, Any]) -> list[int]:
    ports = (attrs.get('Config') or {}).get('ExposedPorts') or {}
    return sorted(int(key.split('/')[0]) for key in ports if key.endswith('/tcp') and key.split('/')[0].isdigit())


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def top_beliefs(beliefs: dict[str, float], count: int = TOP_BELIEFS) -> list[dict[str, Any]]:
    ranked = sorted(beliefs.items(), key=lambda item: (-item[1], item[0]))[:count]
    return [{'hypothesis': name, 'posterior': probability} for name, probability in ranked]
