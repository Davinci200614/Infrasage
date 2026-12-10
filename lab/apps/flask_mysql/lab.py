"""Owned lifecycle for the vendored nginx-flask-mysql lab: start, stop, faults, restore.

Every operation that changes state first checks the manifest: the containers it names must
still carry this Compose project and service label. Faults run only through
``inject(..., allow_fault_injection=True)`` and every one has a verify step and a restore.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from typing import Any, Callable

APP_DIR = Path(__file__).resolve().parent
UPSTREAM = APP_DIR / 'upstream'
OVERLAY = APP_DIR / 'compose.infrasage.yml'
STATE_DIR = APP_DIR / 'state'
MANIFEST_PATH = APP_DIR / 'manifest.json'
PROJECT = 'infrasage-app2'
SERVICES = ('backend', 'db', 'proxy')
NETWORKS = ('backnet', 'frontnet')
PORTS = {'proxy': '80/tcp', 'backend': '8000/tcp'}


class OwnershipError(RuntimeError):
    """The manifest does not match the running containers; nothing was changed."""


def _compose(*args: str, timeout: float = 600) -> subprocess.CompletedProcess:
    command = ['docker', 'compose', '-p', PROJECT, '-f', str(UPSTREAM / 'compose.yaml'), '-f', str(OVERLAY), *args]
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)


def _secret() -> Path:
    STATE_DIR.mkdir(exist_ok=True)
    path = STATE_DIR / 'db-password'
    if not path.exists():
        path.write_text(secrets.token_urlsafe(24))
        # The db container's mysql user reads it as a Compose secret (a bind mount), so it is
        # world-readable on this machine; the state directory itself is never committed.
        os.chmod(path, 0o644)
    return path


def read_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise FileNotFoundError('No flask-mysql manifest. Run ./infrasage.sh --app flask-mysql start first.') from None


@dataclass
class Targets:
    """Resolved, ownership-checked identities for the probes."""
    containers: dict[str, Any]
    networks: dict[str, Any]
    ports: dict[str, int | None]


class FlaskMysqlLab:
    def __init__(self, client, manifest_path: Path = MANIFEST_PATH):
        self.client = client
        self.manifest_path = manifest_path

    # ---------- lifecycle ----------
    def start(self) -> dict[str, Any]:
        _secret()
        _compose('up', '-d', '--build', '--wait', '--wait-timeout', '180', timeout=900)
        manifest = {'application': 'flask-mysql', 'project': PROJECT, 'created_at': time.time(),
                    'containers': {}, 'networks': {}}
        for service in SERVICES:
            [container] = self.client.containers.list(all=True, filters={'label': [
                f'com.docker.compose.project={PROJECT}', f'com.docker.compose.service={service}']})
            manifest['containers'][service] = container.id
        for role in NETWORKS:
            [network] = self.client.networks.list(filters={'label': [
                f'com.docker.compose.project={PROJECT}', f'com.docker.compose.network={role}']})
            manifest['networks'][role] = network.id
        self.manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
        manifest['ports'] = self._record_ports()
        return manifest

    def _record_ports(self) -> dict[str, int | None]:
        """Remember the loopback ports: a stopped container no longer reports them, and the
        HTTP probes must still try the address the service should answer on."""
        manifest = read_manifest(self.manifest_path)
        live = self.targets().ports
        manifest['ports'] = {service: live.get(service) or (manifest.get('ports') or {}).get(service)
                             for service in PORTS}
        self.manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
        return manifest['ports']

    def stop(self) -> None:
        _compose('down', '-v', '--remove-orphans', timeout=300)
        self.manifest_path.unlink(missing_ok=True)

    # ---------- ownership ----------
    def targets(self) -> Targets:
        manifest = read_manifest(self.manifest_path)
        if manifest.get('project') != PROJECT:
            raise OwnershipError(f'manifest names project {manifest.get("project")!r}, not {PROJECT!r}')
        containers, networks, ports = {}, {}, {}
        for service in SERVICES:
            container = self.client.containers.get(manifest['containers'][service])
            labels = container.labels
            if (labels.get('com.docker.compose.project') != PROJECT
                    or labels.get('com.docker.compose.service') != service):
                raise OwnershipError(f'{service}: container {container.short_id} is not owned by {PROJECT}')
            containers[service] = container
        for role in NETWORKS:
            network = self.client.networks.get(manifest['networks'][role])
            if network.attrs.get('Labels', {}).get('com.docker.compose.project') != PROJECT:
                raise OwnershipError(f'{role}: network is not owned by {PROJECT}')
            networks[role] = network
        for service, port in PORTS.items():
            bindings = (containers[service].attrs.get('NetworkSettings', {}).get('Ports') or {}).get(port) or []
            ports[service] = next((int(b['HostPort']) for b in bindings if b.get('HostIp') == '127.0.0.1'),
                                  (manifest.get('ports') or {}).get(service))
        return Targets(containers, networks, ports)

    def status(self) -> dict[str, str]:
        targets = self.targets()
        return {service: container.status for service, container in targets.containers.items()}

    # ---------- faults ----------
    def inject(self, scenario: str, *, allow_fault_injection: bool = False) -> dict[str, Any]:
        if not allow_fault_injection:
            raise PermissionError('fault injection needs allow_fault_injection=True (--allow-fault-injection)')
        if scenario not in SCENARIOS:
            raise ValueError(f'unknown scenario {scenario!r}; choose one of {sorted(SCENARIOS)}')
        targets = self.targets()
        if scenario == 'healthy':
            return {'scenario': scenario, 'verified': True}
        inject, verify = SCENARIOS[scenario]
        inject(targets)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if verify(self.targets()):
                return {'scenario': scenario, 'verified': True}
            time.sleep(.5)
        raise RuntimeError(f'{scenario}: the fault did not verify within 30 s; run restore')

    def restore(self) -> dict[str, str]:
        """Undo every scenario: resume the db, reconnect backnet, start what is stopped."""
        targets = self.targets()
        db = targets.containers['db']
        if db.status == 'running' and _pid1_state(db) == 'frozen':
            db.kill(signal='SIGCONT')
        backend = targets.containers['backend']
        attached = backend.attrs.get('NetworkSettings', {}).get('Networks') or {}
        if not any(net.get('NetworkID') == targets.networks['backnet'].id for net in attached.values()):
            targets.networks['backnet'].connect(backend, aliases=['backend'])
        for service in ('db', 'backend', 'proxy'):  # dependency order
            container = targets.containers[service]
            container.reload()
            if container.status != 'running':
                container.start()
        _compose('up', '-d', '--wait', '--wait-timeout', '120', timeout=300)
        self._record_ports()  # a restarted container may publish a new random port
        return self.status()


def _pid1_state(container) -> str:
    """'frozen' when PID 1 is stopped (state T), else 'running'; reads /proc only."""
    result = container.exec_run(['cat', '/proc/1/status'], demux=False)
    if result.exit_code != 0:
        return 'unknown'
    for line in result.output.decode(errors='replace').splitlines():
        if line.startswith('State:'):
            return 'frozen' if line.split()[1] in ('T', 't') else 'running'
    return 'unknown'


def _stopped(service: str) -> tuple[Callable, Callable]:
    def inject(targets: Targets) -> None:
        targets.containers[service].stop(timeout=5)

    def verify(targets: Targets) -> bool:
        return targets.containers[service].status in ('exited', 'created')
    return inject, verify


def _freeze_db(targets: Targets) -> None:
    targets.containers['db'].kill(signal='SIGSTOP')


def _detach_backend(targets: Targets) -> None:
    targets.networks['backnet'].disconnect(targets.containers['backend'])


def _backend_detached(targets: Targets) -> bool:
    attached = targets.containers['backend'].attrs.get('NetworkSettings', {}).get('Networks') or {}
    return not any(net.get('NetworkID') == targets.networks['backnet'].id for net in attached.values())


SCENARIOS: dict[str, Any] = {
    'healthy': None,
    'db_stopped': _stopped('db'),
    'backend_stopped': _stopped('backend'),
    'proxy_stopped': _stopped('proxy'),
    'db_frozen': (_freeze_db, lambda targets: _pid1_state(targets.containers['db']) == 'frozen'),
    'backend_db_network_failure': (_detach_backend, _backend_detached),
}
