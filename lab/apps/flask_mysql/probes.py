"""Read-only probes for the flask-mysql lab, built from the shared probe kit.

Each measures once and never changes lab state; an unavailable probe raises
``ProbeUnavailable`` and never reaches the likelihood update.
"""
from __future__ import annotations

from typing import Any, Callable

from lab.apps import probekit
from lab.apps.probekit import ProbeUnavailable  # noqa: F401 - part of this module's interface

requests = probekit.requests  # tests patch the HTTP client here
DB_PORT = 3306

# test id -> (service the probe is about, probe function)
PROBES: dict[str, tuple[str, Callable[[Any], str]]] = {
    'proxy_runtime_state': ('proxy', probekit.runtime('proxy')),
    'backend_runtime_state': ('backend', probekit.runtime('backend')),
    'db_runtime_state': ('db', probekit.runtime('db')),
    'db_service_health': ('db', probekit.health('db')),
    'db_process_state': ('db', probekit.process_state('db')),
    'proxy_http_check': ('proxy', probekit.http('proxy')),
    'backend_http_check': ('backend', probekit.http('backend')),
    'backend_db_connectivity': ('backend', probekit.tcp('backend', 'db', DB_PORT)),
    'backend_network_attachment': ('backend', probekit.network_attachment('backend', 'backnet')),
}
LIVE_PROBES = {test_id: service for test_id, (service, _) in PROBES.items()}
