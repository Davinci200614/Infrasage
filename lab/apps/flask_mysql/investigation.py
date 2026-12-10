"""Core V1 adapter and investigation runner for the flask-mysql lab.

The orchestrator, planner and Bayesian engine are the unchanged Core ones; this module
only binds the catalogue's tests to the lab's probes. Capability checks do no I/O, and a
selected probe executes once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.diagnosis.catalogue_loader import LoadedCatalogues, load_catalogues
from lab.apps.base import ProbeTableAdapter, TableApp, run_table_investigation, table_agent_check
from lab.apps.flask_mysql.probes import PROBES

CATALOGUE_DIR = Path(__file__).resolve().parents[3] / 'backend' / 'diagnosis' / 'catalogues' / 'flask_mysql'
NULL_HYPOTHESES = ('no_fault',)
UNKNOWN_HYPOTHESES = ('other_unknown',)


class FlaskMysqlAdapter(ProbeTableAdapter):
    """The shared table adapter bound to this lab's probes."""

    def __init__(self, catalogues: LoadedCatalogues, targets, test_ids=None):
        super().__init__(catalogues, targets, PROBES, test_ids)


def run_app_investigation(targets, *, max_attempts: int = 8, confidence_threshold: float = 0.80,
                          deadline_seconds: float = 45.0, exhaustive: bool = False, agent_check: bool = False,
                          catalogue_dir: Path = CATALOGUE_DIR, **options) -> dict[str, Any]:
    """One investigation of the owned lab; returns a JSON-safe payload like the launcher's.

    ``exhaustive`` runs every probe without stopping early, then judges the final posterior
    against ``confidence_threshold``. ``agent_check`` adds the agent's HEALTHY check.
    ``options`` (``policy``, ``resume``, ``include_tests``, ``run_all_included``) are the
    agent's round controls.
    """
    catalogues = load_catalogues(catalogue_dir, research_mode=True)
    payload = run_table_investigation(
        catalogue_dir, targets, PROBES, application='flask-mysql', max_attempts=max_attempts,
        confidence_threshold=confidence_threshold, deadline_seconds=deadline_seconds, exhaustive=exhaustive,
        unknown_hypotheses=UNKNOWN_HYPOTHESES, catalogues=catalogues, **options)
    if agent_check and not exhaustive:
        payload['agent_check'] = table_agent_check(catalogues, targets, PROBES, payload, confidence_threshold,
                                                   deadline_seconds, UNKNOWN_HYPOTHESES)
    return payload


class FlaskMysqlApp(TableApp):
    """The vendored awesome-compose sample as a ``LabApp`` for the tools, agent and console."""
    name = 'flask-mysql'
    title = 'nginx-flask-mysql (awesome-compose)'
    catalogue_dir = CATALOGUE_DIR
    probes = PROBES
    unknown_hypotheses = UNKNOWN_HYPOTHESES

    @property
    def descriptor(self):
        from lab.apps.flask_mysql.descriptor import FLASK_MYSQL
        return FLASK_MYSQL

    @property
    def compose_path(self):
        from lab.apps.flask_mysql.lab import UPSTREAM
        return UPSTREAM / 'compose.yaml'

    def targets(self, client):
        from lab.apps.flask_mysql.lab import FlaskMysqlLab
        return FlaskMysqlLab(client).targets()
