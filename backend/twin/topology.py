"""Read the real target's structure so a sandbox can be matched to it (roadmap T1).

The reader uses only Docker metadata and the lab manifest. It never reads
environment values, volumes or application data (guide §16).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.twin import docker

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "lab/voting-app-manifest.json"


class TopologyError(RuntimeError):
    """The target cannot be read as one Docker Compose project."""


@dataclass(frozen=True)
class Service:
    name: str
    image_id: str
    image_digests: tuple[str, ...]
    networks: tuple[str, ...]
    restart_policy: str
    healthcheck: dict[str, Any] | None
    command: tuple[str, ...]
    env_keys: tuple[str, ...]
    image_env_keys: tuple[str, ...]
    published_ports: tuple[str, ...]


@dataclass(frozen=True)
class Network:
    name: str
    driver: str
    internal: bool
    labels: dict[str, str]


@dataclass(frozen=True)
class Topology:
    project: str
    services: dict[str, Service]
    networks: dict[str, Network]

    def as_dict(self) -> dict[str, Any]:
        """A JSON-safe snapshot for the run record and the sandbox generator."""
        return {
            "project": self.project,
            "services": {name: service.__dict__ for name, service in sorted(self.services.items())},
            "networks": {name: network.__dict__ for name, network in sorted(self.networks.items())},
        }


def target_project(manifest_path: str | Path = MANIFEST) -> str:
    """The Compose project of the manifest-owned real lab."""
    try:
        manifest = json.loads(Path(manifest_path).read_text())
    except OSError as error:
        raise TopologyError(f"no lab manifest at {manifest_path}") from error
    except json.JSONDecodeError as error:
        raise TopologyError(f"invalid lab manifest at {manifest_path}") from error
    project = manifest.get("project") if isinstance(manifest, dict) else None
    if not project:
        raise TopologyError("the lab manifest has no project")
    return project


def _json(text: str, source: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise TopologyError(f"docker {source} returned invalid JSON") from error


def _container_ids(project: str) -> list[str]:
    proc = docker.run(
        "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"
    )
    if proc.returncode:
        raise TopologyError(f"docker ps failed: {proc.stderr.strip()}")
    return proc.stdout.split()


def _inspect(ids: list[str]) -> list[dict[str, Any]]:
    proc = docker.run("inspect", *ids)
    if proc.returncode:
        raise TopologyError(f"docker inspect failed: {proc.stderr.strip()}")
    rows = _json(proc.stdout, "inspect")
    # One ID returns an object, many return a list.
    return rows if isinstance(rows, list) else [rows]


def _as_tuple(value: Any) -> tuple[str, ...]:
    return tuple(value) if isinstance(value, list) else ()


def _env_keys(env: Any) -> tuple[str, ...]:
    """Environment key names only. Values never leave this function (guide §16)."""
    if not isinstance(env, list):
        return ()
    return tuple(sorted(str(item).partition("=")[0] for item in env))


def _network_role(name: str, project: str) -> str:
    """Compose prefixes network names with the project. The role is what a copy keeps."""
    return name.removeprefix(f"{project}_")


def _published_ports(attrs: dict[str, Any]) -> tuple[str, ...]:
    bindings = (attrs.get("HostConfig") or {}).get("PortBindings") or {}
    return tuple(sorted(bindings))


def _image_env_keys(image_ids: set[str]) -> dict[str, tuple[str, ...]]:
    """Environment key names the images already supply, so a copy need not repeat them."""
    if not image_ids:
        return {}
    proc = docker.run("image", "inspect", *sorted(image_ids))
    if proc.returncode:
        raise TopologyError(f"docker image inspect failed: {proc.stderr.strip()}")
    rows = _json(proc.stdout, "image inspect")
    return {
        row.get("Id", ""): _env_keys((row.get("Config") or {}).get("Env"))
        for row in (rows if isinstance(rows, list) else [rows])
    }


def _service(attrs: dict[str, Any], project: str,
             image_env: dict[str, tuple[str, ...]]) -> Service:
    labels = (attrs.get("Config") or {}).get("Labels") or {}
    name = labels.get("com.docker.compose.service")
    if not name:
        raise TopologyError(f"container {attrs.get('Id', '?')[:12]} has no Compose service label")
    config = attrs.get("Config") or {}
    healthcheck = config.get("Healthcheck")
    attached = (attrs.get("NetworkSettings") or {}).get("Networks") or {}
    image_id = attrs.get("Image") or config.get("Image") or ""
    return Service(
        name=name,
        image_id=image_id,
        image_digests=_as_tuple(attrs.get("RepoDigests")),
        networks=tuple(sorted({_network_role(key, project) for key in attached})),
        restart_policy=((attrs.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name") or "",
        healthcheck=dict(healthcheck) if isinstance(healthcheck, dict) else None,
        command=_as_tuple(config.get("Cmd")),
        env_keys=_env_keys(config.get("Env")),
        image_env_keys=image_env.get(image_id, ()),
        published_ports=_published_ports(attrs),
    )


def _networks(names: list[str]) -> dict[str, Network]:
    if not names:
        return {}
    proc = docker.run("network", "inspect", *names)
    if proc.returncode:
        raise TopologyError(f"docker network inspect failed: {proc.stderr.strip()}")
    rows = _json(proc.stdout, "network inspect")
    return {
        row.get("Name", ""): Network(
            name=row.get("Name", ""),
            driver=row.get("Driver") or "",
            internal=bool(row.get("Internal")),
            labels=row.get("Labels") or {},
        )
        for row in (rows if isinstance(rows, list) else [rows])
    }


def read_topology(project: str) -> Topology:
    """Services, image identities, networks, restart policies and health checks of one project."""
    ids = _container_ids(project)
    if not ids:
        raise TopologyError(f"no containers for project {project}")
    inspected = _inspect(ids)
    image_env = _image_env_keys({row.get("Image", "") for row in inspected} - {""})
    services: dict[str, Service] = {}
    network_names: set[str] = set()
    for attrs in inspected:
        service = _service(attrs, project, image_env)
        services[service.name] = service
        network_names.update(service.networks)
    networks = _networks([f"{project}_{name}" for name in sorted(network_names)])
    # Re-key by role so the sandbox generator never copies the real project name.
    networks = {_network_role(name, project): network for name, network in networks.items()}
    return Topology(project=project, services=services, networks=networks)


def read_target_topology(manifest_path: str | Path = MANIFEST) -> Topology:
    """The manifest-owned real lab, ready to be matched by a sandbox."""
    return read_topology(target_project(manifest_path))
