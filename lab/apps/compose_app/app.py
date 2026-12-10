"""Any Docker Compose project as a ``LabApp``: probes and catalogue generated, nothing hand-written.

``INFRASAGE_COMPOSE_PROJECT`` picks the project (its state name); with one project in
``lab/apps/compose_app/state/`` it is chosen automatically.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path

from lab.apps.base import TableApp
from lab.apps.compose_app.lab import ComposeLab, known_projects, read_manifest, state_dir
from lab.apps.compose_app.model import Topology, ident, probe_table
from lab.voting_app_descriptor import AdapterDescriptor


def descriptor_for(name: str, topology: Topology, probes) -> AdapterDescriptor:
    live = {test_id: service for test_id, (service, _) in probes.items()}
    tcp = next((t for t in live if t.endswith('_connectivity')), None)
    default_probe = tcp or next(t for t in live if t.endswith('_runtime_state'))
    pipeline = topology.pipeline()
    # The deepest dependency is where errors usually land; it is the default log to read.
    log_service = next((s for s in pipeline if topology.depends_on.get(s)), pipeline[0])
    return AdapterDescriptor(
        application=name, services=tuple(topology.services), aliases={},
        pipeline=tuple(pipeline), ui_services=tuple(sorted(topology.http_services)),
        live_probes=live, unknown_hypotheses=('other_unknown',), tcp_probe=tcp or default_probe,
        default_log_service=log_service, default_probe=default_probe)


class ComposeApp(TableApp):
    supports_sandbox_validation = False

    def __init__(self, name: str):
        manifest = read_manifest(name)
        self.state_name = ident(name)
        self.name = 'compose'
        self.title = f'{manifest["project"]} (Compose)'
        self.topology = Topology.from_json(manifest['topology'])
        self.probes = probe_table(self.topology)
        self.descriptor = descriptor_for(manifest['project'], self.topology, self.probes)
        self.catalogue_dir = state_dir(name) / 'catalogue'
        self.compose_path = Path(manifest['files'][0])

    def targets(self, client):
        return ComposeLab(client, self.state_name).targets()

    @contextmanager
    def lab(self):
        with self._client() as client:
            yield ComposeLab(client, self.state_name)


def from_state() -> ComposeApp:
    chosen = os.getenv('INFRASAGE_COMPOSE_PROJECT', '').strip()
    projects = known_projects()
    if not chosen:
        if len(projects) != 1:
            raise RuntimeError('Set INFRASAGE_COMPOSE_PROJECT to one of '
                               f'{projects or "(none: run ./infrasage.sh --app compose start --file PATH)"}')
        chosen = projects[0]
    return ComposeApp(chosen)
