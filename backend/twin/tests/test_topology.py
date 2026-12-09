"""Topology reader tests (T1 step 1). Docker is faked; no daemon is needed."""

from __future__ import annotations

import json
import subprocess

import pytest

from backend.twin import topology


def _container(service: str, *, networks: tuple[str, ...] = (), env: list[str] | None = None,
               image_env: list[str] | None = None, restart: str = "unless-stopped",
               ports: dict | None = None) -> dict:
    return {
        "Id": f"{service}-{'0' * 59}",
        "Image": f"sha256:{service}-image",
        "ImageEnv": image_env or [],
        "RepoDigests": [f"example/{service}@sha256:{service}-digest"],
        "Config": {
            "Labels": {"com.docker.compose.service": service},
            "Image": f"example/{service}:1",
            "Healthcheck": {"Test": ["CMD", "true"], "Interval": 2_000_000_000},
            "Cmd": ["run", service],
            "Env": env or [],
        },
        "HostConfig": {"RestartPolicy": {"Name": restart}, "PortBindings": ports or {}},
        "NetworkSettings": {"Networks": {f"real_{name}": {"NetworkID": name} for name in networks}},
    }


class FakeDocker:
    def __init__(self, containers: list[dict], networks: list[dict], project: str = "real"):
        self.containers = containers
        self.networks = networks
        self.project = project
        self.calls: list[tuple[str, ...]] = []

    def run(self, *args: str, timeout: float = 30):
        self.calls.append(args)
        if args[0] == "ps":
            return self._done("".join(f"{row['Id']}\n" for row in self.containers))
        if args[0] == "inspect":
            rows = [row for row in self.containers if row["Id"] in args[1:]]
            payload = rows[0] if len(rows) == 1 else rows
            return self._done(json.dumps(payload))
        if args[:2] == ("network", "inspect"):
            rows = [row for row in self.networks if row["Name"] in args[2:]]
            return self._done(json.dumps(rows))
        if args[:2] == ("image", "inspect"):
            rows = [{"Id": row["Image"], "Config": {"Env": row["ImageEnv"]}}
                    for row in self.containers if row["Image"] in args[2:]]
            return self._done(json.dumps(rows))
        return self._done("")

    @staticmethod
    def _done(stdout: str):
        return subprocess.CompletedProcess(["docker"], 0, stdout, "")


@pytest.fixture
def fake(monkeypatch):
    containers = [
        _container("redis", networks=("redis-tier",), env=["REDIS_PASSWORD=supersecret"],
                   image_env=["REDIS_VERSION=7"]),
        _container("worker", networks=("redis-tier", "db-tier"), restart="no"),
    ]
    networks = [
        {"Name": "real_redis-tier", "Driver": "bridge", "Internal": True, "Labels": {"tier": "back"}},
        {"Name": "real_db-tier", "Driver": "bridge", "Internal": True, "Labels": {}},
    ]
    stub = FakeDocker(containers, networks)
    monkeypatch.setattr(topology.docker, "run", stub.run)
    return stub


def test_reads_services_images_networks_and_runtime_policy(fake):
    result = topology.read_topology("real")

    assert set(result.services) == {"redis", "worker"}
    redis = result.services["redis"]
    assert redis.image_id == "sha256:redis-image"
    assert redis.image_digests == ("example/redis@sha256:redis-digest",)
    assert redis.networks == ("redis-tier",)
    assert redis.restart_policy == "unless-stopped"
    assert redis.command == ("run", "redis")
    assert redis.image_env_keys == ("REDIS_VERSION",)
    assert redis.healthcheck["Test"] == ["CMD", "true"]
    assert result.services["worker"].restart_policy == "no"
    assert set(result.networks) == {"redis-tier", "db-tier"}
    assert result.networks["redis-tier"].internal is True
    assert result.networks["redis-tier"].labels == {"tier": "back"}


def test_network_roles_lose_the_project_prefix(fake):
    result = topology.read_topology("real")
    assert set(result.networks) == {"redis-tier", "db-tier"}
    assert all(not name.startswith("real_") for name in result.networks)


def test_environment_values_never_leave_the_reader(fake):
    result = topology.read_topology("real")
    text = json.dumps(result.as_dict())
    assert "REDIS_PASSWORD" in text
    assert "supersecret" not in text
    assert result.services["redis"].env_keys == ("REDIS_PASSWORD",)


def test_published_ports_are_recorded_for_the_sandbox_to_strip(fake):
    fake.containers[0]["HostConfig"]["PortBindings"] = {"80/tcp": [{"HostIp": "127.0.0.1"}]}
    result = topology.read_topology("real")
    assert result.services["redis"].published_ports == ("80/tcp",)


def test_single_container_inspect_is_accepted(monkeypatch):
    stub = FakeDocker([_container("redis", networks=("redis-tier",))],
                      [{"Name": "real_redis-tier", "Driver": "bridge", "Internal": True, "Labels": {}}])
    monkeypatch.setattr(topology.docker, "run", stub.run)
    assert topology.read_topology("real").services["redis"].name == "redis"


def test_missing_project_is_an_error(fake):
    fake.containers = []
    with pytest.raises(topology.TopologyError, match="no containers"):
        topology.read_topology("real")


def test_container_without_a_service_label_is_rejected(fake):
    fake.containers[0]["Config"]["Labels"] = {}
    with pytest.raises(topology.TopologyError, match="service label"):
        topology.read_topology("real")


def test_manifest_supplies_the_project(tmp_path, fake):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"project": "real"}))
    assert topology.target_project(manifest) == "real"
    assert topology.read_target_topology(manifest).project == "real"


def test_missing_manifest_is_an_error(tmp_path):
    with pytest.raises(topology.TopologyError, match="no lab manifest"):
        topology.target_project(tmp_path / "absent.json")
