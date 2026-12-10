"""Owned or adopted lifecycle for any Docker Compose project.

``start`` runs the user's compose files as project ``infrasage-c-<name>`` with a generated
overlay that rebinds every published port to a random loopback port and labels each
service with a per-project token. ``adopt`` attaches to a project already running and is
read-only: faults are refused on it. Either way the state directory
``lab/apps/compose_app/state/<name>/`` (never committed) holds the manifest, the
normalized configuration and the generated catalogue.

Every state change first re-checks ownership: each container must carry the project's
Compose label and, for a started project, the token.
"""
from __future__ import annotations

import json
from pathlib import Path
import secrets
import subprocess
import time
from typing import Any

import requests

from lab.apps.base import resolve_targets_from_manifest
from lab.apps.compose_app.model import Topology, ident, topology_from_config, write_catalogue
from lab.apps.probekit import Targets

APP_DIR = Path(__file__).resolve().parent
STATE_ROOT = APP_DIR / 'state'
PREFIX = 'infrasage-c-'
TOKEN_LABEL = 'io.infrasage.compose.token'
FAULTS = ('stop', 'freeze', 'detach')


class OwnershipError(RuntimeError):
    """The manifest does not match the running containers; nothing was changed."""


def state_dir(name: str) -> Path:
    return STATE_ROOT / ident(name)


def known_projects() -> list[str]:
    return sorted(p.name for p in STATE_ROOT.glob('*') if (p / 'manifest.json').is_file()) if STATE_ROOT.is_dir() else []


def read_manifest(name: str) -> dict[str, Any]:
    path = state_dir(name) / 'manifest.json'
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise FileNotFoundError(f'No compose project {name!r}. Run ./infrasage.sh --app compose start '
                                '--file PATH (or adopt) first.') from None


def _compose(project: str, files: list[str], *args: str, timeout: float = 600) -> subprocess.CompletedProcess:
    command = ['docker', 'compose', '-p', project]
    for path in files:
        command += ['-f', path]
    return subprocess.run([*command, *args], check=True, capture_output=True, text=True, timeout=timeout)


def normalized_config(project: str, files: list[str]) -> dict[str, Any]:
    return json.loads(_compose(project, files, 'config', '--format', 'json', timeout=60).stdout)


def overlay(config: dict[str, Any], token: str) -> dict[str, Any]:
    """Loopback-only random host ports and ownership labels for every service."""
    services = {}
    for name, spec in (config.get('services') or {}).items():
        entry: dict[str, Any] = {'labels': {TOKEN_LABEL: token, 'io.infrasage.application': 'compose'}}
        ports = [p for p in (spec.get('ports') or []) if isinstance(p, dict) and p.get('target')]
        if ports:
            entry['ports'] = [f"127.0.0.1::{p['target']}/{p.get('protocol') or 'tcp'}" for p in ports]
        services[name] = entry
    return {'services': services}


class ComposeLab:
    def __init__(self, client, name: str):
        self.client = client
        self.name = ident(name)
        self.dir = state_dir(self.name)

    # ---------- lifecycle ----------
    def start(self, files: list[str]) -> dict[str, Any]:
        files = [str(Path(f).resolve()) for f in files]
        project = PREFIX + self.name.replace('_', '-')
        self.dir.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(16)
        config = normalized_config(project, files)
        overlay_path = self.dir / 'overlay.json'  # JSON is valid YAML for compose
        overlay_path.write_text(json.dumps(overlay(config, token), indent=2))
        # !override is not expressible in JSON; reset published ports first, then add ours.
        reset_path = self.dir / 'reset-ports.yml'
        published = [name for name, spec in (config.get('services') or {}).items() if spec.get('ports')]
        reset_path.write_text('services:\n' + ''.join(f'  {name}:\n    ports: !reset []\n' for name in published)
                              if published else 'services: {}\n')
        all_files = [*files, str(reset_path), str(overlay_path)]
        _compose(project, all_files, 'up', '-d', '--build', '--wait', '--wait-timeout', '240', timeout=1200)
        return self._record(project, all_files, owned=True, token=token)

    def adopt(self, project: str, files: list[str]) -> dict[str, Any]:
        """Attach read-only to a running project; faults stay refused."""
        files = [str(Path(f).resolve()) for f in files]
        self.dir.mkdir(parents=True, exist_ok=True)
        return self._record(project, files, owned=False, token=None)

    def _record(self, project: str, files: list[str], *, owned: bool, token: str | None) -> dict[str, Any]:
        config = normalized_config(project, files)
        topology = topology_from_config(config)
        manifest: dict[str, Any] = {'application': 'compose', 'name': self.name, 'project': project,
                                    'files': files, 'owned': owned, 'token': token, 'created_at': time.time(),
                                    'containers': {}, 'networks': {}, 'ports': {}, 'port_keys': {}}
        for service in topology.services:
            found = self.client.containers.list(all=True, filters={'label': [
                f'com.docker.compose.project={project}', f'com.docker.compose.service={service}']})
            if len(found) != 1:
                raise OwnershipError(f'{service}: expected one container in {project}, found {len(found)}')
            manifest['containers'][service] = found[0].id
        roles = sorted({n for nets in topology.networks.values() for n in nets})
        for role in roles:
            found = self.client.networks.list(filters={'label': [
                f'com.docker.compose.project={project}', f'com.docker.compose.network={role}']})
            if len(found) != 1:
                raise OwnershipError(f'network {role}: expected one in {project}, found {len(found)}')
            manifest['networks'][role] = found[0].id
        # Facts measured once: the TCP port each service listens on, and which published port speaks HTTP.
        for service, identifier in manifest['containers'].items():
            attrs = self.client.containers.get(identifier).attrs
            exposed = sorted(int(k.split('/')[0]) for k in ((attrs.get('Config') or {}).get('ExposedPorts') or {})
                             if k.endswith('/tcp'))
            if exposed:
                topology.service_ports[service] = exposed[0]
            for key, bindings in ((attrs.get('NetworkSettings') or {}).get('Ports') or {}).items():
                host = next((int(b['HostPort']) for b in bindings or [] if b.get('HostIp') in ('127.0.0.1', '0.0.0.0')),
                            None)
                if host and key.endswith('/tcp') and service not in topology.http_services and _speaks_http(host):
                    topology.http_services[service] = int(key.split('/')[0])
                    manifest['ports'][service] = host
                    manifest['port_keys'][service] = key
        manifest['topology'] = topology.to_json()
        (self.dir / 'config.json').write_text(json.dumps(config, indent=2))
        write_catalogue(topology, self.name, self.dir / 'catalogue')
        (self.dir / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return {k: manifest[k] for k in ('name', 'project', 'owned', 'ports')} | {'topology': manifest['topology']}

    def stop(self) -> None:
        manifest = read_manifest(self.name)
        if manifest['owned']:
            _compose(manifest['project'], manifest['files'], 'down', '-v', '--remove-orphans', timeout=300)
        (self.dir / 'manifest.json').unlink(missing_ok=True)

    # ---------- ownership ----------
    def manifest(self) -> dict[str, Any]:
        return read_manifest(self.name)

    def topology(self) -> Topology:
        return Topology.from_json(self.manifest()['topology'])

    def targets(self) -> Targets:
        manifest = self.manifest()
        targets = resolve_targets_from_manifest(self.client, manifest, manifest['project'],
                                                manifest.get('port_keys') or {}, OwnershipError)
        if manifest['owned']:
            for service, container in targets.containers.items():
                if container.labels.get(TOKEN_LABEL) != manifest['token']:
                    raise OwnershipError(f'{service}: container lacks this project\'s InfraSage token')
        targets.service_ports = dict(self.topology().service_ports)
        return targets

    def status(self) -> dict[str, str]:
        return {service: c.status for service, c in self.targets().containers.items()}

    # ---------- faults (started projects only) ----------
    def inject(self, fault: str, service: str, *, network: str | None = None,
               allow_fault_injection: bool = False) -> dict[str, Any]:
        if not allow_fault_injection:
            raise PermissionError('fault injection needs allow_fault_injection=True (--allow-fault-injection)')
        manifest = self.manifest()
        if not manifest['owned']:
            raise PermissionError(f'{manifest["project"]} was adopted, not started by InfraSage: faults are refused')
        if fault not in FAULTS:
            raise ValueError(f'unknown fault {fault!r}; choose one of {FAULTS}')
        targets = self.targets()
        if service not in targets.containers:
            raise ValueError(f'unknown service {service!r}')
        container = targets.containers[service]
        topology = self.topology()
        if fault == 'stop':
            container.stop(timeout=5)
            check = lambda t: t.containers[service].status in ('exited', 'created')  # noqa: E731
        elif fault == 'freeze':
            container.kill(signal='SIGSTOP')
            check = lambda t: pid1_state(t.containers[service]) == 'frozen'  # noqa: E731
        else:
            choices = sorted(n for a, n in topology.partitions() if a == service)
            network = network if network in choices else (choices[0] if network is None and len(choices) == 1 else None)
            if network is None:
                raise ValueError(f'detach {service} needs --network, one of {choices or "none (no dependency path)"}')
            targets.networks[network].disconnect(container)
            check = lambda t: not _attached(t.containers[service], t.networks[network])  # noqa: E731
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            current = self.targets()
            for c in current.containers.values():
                c.reload()
            if check(current):
                return {'fault': fault, 'service': service, 'network': network, 'verified': True,
                        'hypothesis': expected_hypothesis(fault, service, network)}
            time.sleep(.5)
        raise RuntimeError(f'{fault} {service}: the fault did not verify within 30 s; run restore')

    def restore(self) -> dict[str, str]:
        """Resume frozen processes, reconnect declared networks, start what is stopped."""
        manifest = self.manifest()
        if not manifest['owned']:
            raise PermissionError('an adopted project is never changed by InfraSage')
        targets = self.targets()
        topology = self.topology()
        repaired, reconnected, restarted = set(), set(), set()
        for service, container in targets.containers.items():
            container.reload()
            if container.status == 'running' and pid1_state(container) == 'frozen':
                container.kill(signal='SIGCONT')
                repaired.add(service)
            for role in topology.networks.get(service, ()):
                if role in targets.networks and not _attached(container, targets.networks[role]):
                    targets.networks[role].connect(container, aliases=[service])
                    repaired.add(service)
                    reconnected.add(service)
        for service in reversed(topology.pipeline()):  # dependencies first
            container = targets.containers[service]
            container.reload()
            if container.status != 'running':
                container.start()
                repaired.add(service)
                restarted.add(service)
        # A client that keeps one connection open (many do) never recovers by itself after its
        # dependency was restarted, resumed or cut off; restart those clients, as Compose's
        # depends_on restart would. A service that was itself reconnected restarts too.
        for service in reversed(topology.pipeline()):
            if service not in restarted and (service in reconnected or topology.upstream(service) & repaired):
                targets.containers[service].restart(timeout=10)
                restarted.add(service)
        _compose(manifest['project'], manifest['files'], 'up', '-d', '--wait', '--wait-timeout', '180', timeout=400)
        self._refresh_ports()
        if not self._serving():
            # Some servers pass their health check but stay broken after a freeze or a cut;
            # a clean restart in dependency order is the restore of last resort.
            for service in reversed(topology.pipeline()):
                self.targets().containers[service].restart(timeout=10)
            _compose(manifest['project'], manifest['files'], 'up', '-d', '--wait', '--wait-timeout', '180',
                     timeout=400)
            self._refresh_ports()
            if not self._serving():
                raise RuntimeError('restore: the app still does not serve after a full restart')
        return self.status()

    def _serving(self) -> bool:
        """Every HTTP service answers GET / below 400 on its loopback port."""
        manifest = self.manifest()
        return all(_serves(port) for port in (manifest.get('ports') or {}).values())

    def _refresh_ports(self) -> None:
        """A restarted container may publish a new random port."""
        manifest = self.manifest()
        live = resolve_targets_from_manifest(self.client, {**manifest, 'ports': {}}, manifest['project'],
                                             manifest.get('port_keys') or {}, OwnershipError).ports
        manifest['ports'] = {s: live.get(s) or p for s, p in (manifest.get('ports') or {}).items()}
        (self.dir / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')


def expected_hypothesis(fault: str, service: str, network: str | None) -> str:
    return {'stop': f'{ident(service)}_stopped', 'freeze': f'{ident(service)}_frozen',
            'detach': f'{ident(service)}_{ident(network or "")}_detached'}[fault]


def _attached(container, network) -> bool:
    attached = (container.attrs.get('NetworkSettings') or {}).get('Networks') or {}
    return any(entry.get('NetworkID') == network.id for entry in attached.values())


def pid1_state(container) -> str:
    result = container.exec_run(['cat', '/proc/1/status'])
    if result.exit_code != 0:
        return 'unknown'
    for line in result.output.decode(errors='replace').splitlines():
        if line.startswith('State:'):
            return 'frozen' if line.split()[1] in ('T', 't') else 'running'
    return 'unknown'


def _serves(port: int | None, patience: float = 45.0) -> bool:
    """True once GET / answers below 400; a service still warming up gets ``patience`` seconds."""
    if port is None:
        return False
    deadline = time.monotonic() + patience
    while time.monotonic() < deadline:
        try:
            if requests.get(f'http://127.0.0.1:{port}/', timeout=10).status_code < 400:
                return True
        except requests.RequestException:
            pass
        time.sleep(1)
    return False


def _speaks_http(port: int, patience: float = 20.0) -> bool:
    """Whether the port answers HTTP (any status). A service still booting gets ``patience`` seconds."""
    deadline = time.monotonic() + patience
    while True:
        try:
            requests.get(f'http://127.0.0.1:{port}/', timeout=3)
            return True
        except requests.ConnectionError as error:
            # A refused connection may be a service still starting; anything else is not HTTP.
            if 'refused' not in str(error).lower() and 'reset' not in str(error).lower():
                return False
        except requests.RequestException:
            return False
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)
