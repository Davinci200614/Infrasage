"""Build a matched sandbox from the real topology (roadmap T1, steps 2 and 5-7).

The sandbox reuses the real image identities, commands, health checks, network
roles and internal flags. It publishes only the loopback ports the real target
publishes, uses only declared values and drops host bind mounts. One sandbox at
a time is the caller's rule; this module only builds and writes the file.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import requests
import yaml

from backend.twin import ROOT, catalogues, docker
from backend.twin.topology import Network, Service, Topology

DECLARED_COMPOSE = ROOT / "lab/compose.yaml"
SANDBOX_ROOT = ROOT / "experiments/data/sandboxes"
DEFAULT_MEMORY = "256m"
DEFAULT_CPUS = 0.5
SANDBOX_ID = re.compile(r"^[a-z0-9]{4,32}$")
SANDBOX_LABEL = "label=org.infrasage.twin=sandbox"
TIMEOUTS = catalogues.load("workloads")["timeouts_seconds"]


class SandboxError(RuntimeError):
    """The sandbox cannot be built without breaking an isolation rule."""


def new_sandbox_id() -> str:
    return uuid4().hex[:8]


def sandbox_project(sandbox_id: str) -> str:
    if not SANDBOX_ID.match(sandbox_id):
        raise SandboxError(f"invalid sandbox id {sandbox_id!r}")
    return f"infrasage-sbx-{sandbox_id}"


def _declared(path: str | Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as error:
        raise SandboxError(f"cannot read the declared compose at {path}") from error
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        raise SandboxError("the declared compose has no services")
    return data


def _env_map(environment: Any) -> dict[str, str]:
    if isinstance(environment, dict):
        return {str(key): str(value) for key, value in environment.items()}
    if isinstance(environment, list):
        return {str(item).partition("=")[0]: str(item).partition("=")[2] for item in environment}
    return {}


def _declared_value(name: str, service: Service, declared: dict[str, Any]) -> dict[str, str]:
    """Environment for the sandbox.

    A declared key is copied from the declared compose. An image default is left
    for the image to supply. Any other running key fails closed, because its value
    must never be read from the container (guide §16).
    """
    entry = declared["services"].get(service.name)
    values = _env_map(entry.get("environment") if isinstance(entry, dict) else None)
    environment: dict[str, str] = {}
    for key in service.env_keys:
        if key in service.image_env_keys and key not in values:
            continue
        if key not in values:
            raise SandboxError(f"{service.name}: {key} is not declared, so it cannot be copied")
        value = values[key]
        if "${" in value:
            raise SandboxError(f"{service.name}: {key} is not a literal declared value")
        environment[key] = value
    return environment


def _duration(nanoseconds: Any) -> str | None:
    if not isinstance(nanoseconds, (int, float)) or nanoseconds <= 0:
        return None
    return f"{nanoseconds / 1_000_000_000:g}s"


def _healthcheck(service: Service) -> dict[str, Any] | None:
    healthcheck = service.healthcheck
    if not healthcheck:
        return None
    result: dict[str, Any] = {"test": healthcheck.get("Test")}
    for source, target in (("Interval", "interval"), ("Timeout", "timeout"),
                           ("StartPeriod", "start_period")):
        value = _duration(healthcheck.get(source))
        if value:
            result[target] = value
    if isinstance(healthcheck.get("Retries"), int):
        result["retries"] = healthcheck["Retries"]
    return result


def _volumes(service: str, declared: dict[str, Any]) -> list[str]:
    entry = declared["services"].get(service) or {}
    volumes: list[str] = []
    for item in entry.get("volumes") or []:
        if not isinstance(item, str) or ":" not in item:
            raise SandboxError(f"{service}: unsupported volume entry {item!r}")
        source, _, target = item.partition(":")
        if source.startswith((".", "/", "~")):
            # A host bind mount would expose real data to the sandbox.
            raise SandboxError(f"{service}: bind mount {source!r} is not allowed in a sandbox")
        volumes.append(f"{source}:{target}")
    return volumes


def _network(network: Network, sandbox_id: str) -> dict[str, Any]:
    return {
        "driver": network.driver or "bridge",
        # Match the real target: internal networks stay cut off from the host.
        "internal": network.internal,
        "labels": {"org.infrasage.twin": "sandbox", "org.infrasage.sandbox.id": sandbox_id},
    }


def _service(service: Service, declared: dict[str, Any], sandbox_id: str,
             memory: str, cpus: float) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "image": service.image_id,
        "labels": {"org.infrasage.twin": "sandbox", "org.infrasage.sandbox.id": sandbox_id},
        "networks": list(service.networks),
        "mem_limit": (declared["services"].get(service.name) or {}).get("mem_limit") or memory,
        "cpus": cpus,
    }
    if service.command:
        entry["command"] = list(service.command)
    if service.restart_policy:
        entry["restart"] = service.restart_policy
    if service.published_ports:
        # Loopback only, with a random host port: the real target does the same.
        entry["ports"] = [f"127.0.0.1::{port}" for port in service.published_ports]
    environment = _declared_value(service.name, service, declared)
    if environment:
        entry["environment"] = environment
    healthcheck = _healthcheck(service)
    if healthcheck:
        entry["healthcheck"] = healthcheck
    volumes = _volumes(service.name, declared)
    if volumes:
        entry["volumes"] = volumes
    depends_on = (declared["services"].get(service.name) or {}).get("depends_on")
    if depends_on:
        entry["depends_on"] = depends_on
    return entry


def build_compose(topology: Topology, sandbox_id: str,
                  declared_path: str | Path = DECLARED_COMPOSE,
                  *, memory: str = DEFAULT_MEMORY, cpus: float = DEFAULT_CPUS) -> dict[str, Any]:
    """A Compose document that matches the real topology and keeps sandbox isolation."""
    if not topology.services:
        raise SandboxError("the real topology has no services")
    declared = _declared(declared_path)
    missing = sorted(set(topology.services) - set(declared["services"]))
    if missing:
        raise SandboxError(f"services not declared: {', '.join(missing)}")
    if not topology.networks:
        raise SandboxError("the real topology has no networks")
    return {
        "services": {
            name: _service(service, declared, sandbox_id, memory, cpus)
            for name, service in sorted(topology.services.items())
        },
        "networks": {
            name: _network(network, sandbox_id)
            for name, network in sorted(topology.networks.items())
        },
        "volumes": {
            name: {"labels": {"org.infrasage.twin": "sandbox", "org.infrasage.sandbox.id": sandbox_id}}
            for service in topology.services
            for item in _volumes(service, declared)
            for name in [item.partition(":")[0]]
        },
    }


def write_sandbox(topology: Topology, sandbox_id: str | None = None,
                  root: str | Path = SANDBOX_ROOT, **kwargs: Any) -> tuple[str, Path]:
    """Write one sandbox compose file. Returns the project name and the file path."""
    sandbox_id = sandbox_id or new_sandbox_id()
    project = sandbox_project(sandbox_id)
    document = build_compose(topology, sandbox_id, **kwargs)
    directory = Path(root) / project
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "compose.yaml"
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return project, path


def _check(proc: subprocess.CompletedProcess, action: str) -> subprocess.CompletedProcess:
    if proc.returncode:
        raise SandboxError(f"{action} failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
    return proc


def _projects(*args: str) -> set[str]:
    proc = docker.run(*args, "--filter", SANDBOX_LABEL, "--format",
                      '{{.Label "com.docker.compose.project"}}')
    if proc.returncode:
        raise SandboxError(f"cannot list sandbox projects: {proc.stderr.strip()}")
    return set(proc.stdout.split())


def existing_projects() -> set[str]:
    """Sandbox projects that still own a container or a network."""
    return _projects("ps", "-a") | _projects("network", "ls")


def _container_id(project: str, service: str) -> str:
    proc = docker.run("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}",
                      "--filter", f"label=com.docker.compose.service={service}")
    ids = proc.stdout.split()
    if proc.returncode or len(ids) != 1:
        raise SandboxError(f"expected one {project}/{service} container, found {ids or 'none'}")
    return ids[0]


def _vote_url(project: str) -> str:
    """The loopback URL the sandbox published for the vote frontend."""
    cid = _container_id(project, "vote")
    proc = docker.run("inspect", "-f", "{{json .NetworkSettings.Ports}}", cid)
    if proc.returncode:
        raise SandboxError(f"cannot inspect {project}/vote ports: {proc.stderr.strip()}")
    try:
        ports = json.loads(proc.stdout)
    except json.JSONDecodeError as error:
        raise SandboxError(f"invalid port data for {project}/vote") from error
    loopback = [binding for binding in (ports.get("80/tcp") or [])
                if binding.get("HostIp") == "127.0.0.1"
                and str(binding.get("HostPort", "")).isdigit()]
    if len(loopback) != 1:
        raise SandboxError(f"{project}/vote has no single loopback port")
    return f"http://127.0.0.1:{loopback[0]['HostPort']}/"


@dataclass(frozen=True)
class Sandbox:
    project: str
    compose_path: Path

    def __post_init__(self) -> None:
        if self.compose_path.parent.name != self.project:
            raise SandboxError(f"{self.compose_path} does not belong to {self.project}")

    @classmethod
    def create(cls, topology: Topology, sandbox_id: str | None = None,
               root: str | Path = SANDBOX_ROOT, **kwargs: Any) -> "Sandbox":
        project, path = write_sandbox(topology, sandbox_id, root, **kwargs)
        return cls(project, path)

    @property
    def compose_args(self) -> tuple[str, ...]:
        return ("compose", "-p", self.project, "-f", str(self.compose_path))

    def up(self) -> None:
        """Start one sandbox. Refuse when another one still owns resources."""
        others = existing_projects() - {self.project}
        if others:
            raise SandboxError(f"another sandbox exists: {', '.join(sorted(others))}")
        try:
            _check(docker.run(*self.compose_args, "up", "-d", "--wait",
                              timeout=TIMEOUTS["stack_up"]), "compose up")
        except (SandboxError, subprocess.TimeoutExpired) as error:
            try:
                self.down()
            except SandboxError as teardown:
                raise SandboxError(f"start failed: {error}; teardown failed: {teardown}") from error
            raise SandboxError(f"start failed: {error}") from error

    def down(self) -> None:
        """Remove the project with its volumes, then refuse a dirty residue."""
        _check(docker.run(*self.compose_args, "down", "-v", "--remove-orphans",
                          timeout=TIMEOUTS["teardown"]), "compose down")
        left = self.residue()
        if any(left.values()):
            raise SandboxError(f"residue after teardown: {left}")

    def vote_url(self) -> str:
        """The loopback vote URL this sandbox published."""
        return _vote_url(self.project)

    def warm_up(self, timeout: float = 15.0) -> bool:
        """Submit one vote and confirm its row reaches the database.

        A fresh worker survives a Redis stop. A warm worker exits, as the real
        lab's does, so every fault run needs one vote first (T1 finding).
        """
        url = _vote_url(self.project)
        voter = f"sandbox-{uuid4().hex}"
        try:
            response = requests.post(url, data={"vote": "a"}, cookies={"voter_id": voter}, timeout=5)
        except requests.RequestException:
            return False
        if response.status_code >= 400:
            return False
        db = _container_id(self.project, "db")
        deadline = time.monotonic() + timeout
        sql = f"select vote from votes where id = '{voter}'"
        while time.monotonic() < deadline:
            row = docker.run("exec", db, "psql", "-U", "postgres", "-d", "postgres", "-tAc", sql,
                             timeout=10)
            if row.returncode == 0 and row.stdout.strip() == "a":
                return True
            time.sleep(0.25)
        return False

    def residue(self) -> dict[str, list[str]]:
        """What this project still owns. All lists empty means a clean teardown."""
        label = f"label=com.docker.compose.project={self.project}"
        queries = {
            "containers": ("ps", "-aq", "--filter", label),
            "volumes": ("volume", "ls", "-q", "--filter", label),
            "networks": ("network", "ls", "-q", "--filter", label),
        }
        found: dict[str, list[str]] = {}
        for kind, args in queries.items():
            found[kind] = docker.run(*args, timeout=30).stdout.split()
        return found
