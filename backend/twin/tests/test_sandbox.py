"""Matched sandbox builder tests (T1 step 2). No Docker is needed."""

from __future__ import annotations

import dataclasses
import json

import pytest
import yaml

from backend.twin import sandbox
from backend.twin.topology import Network, Service, Topology

DECLARED = {
    "services": {
        "db": {
            "environment": {"POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": "postgres"},
            "volumes": ["db-data:/var/lib/postgresql/data"],
            "mem_limit": "256m",
            "healthcheck": {"test": ["CMD-SHELL", "pg_isready -U postgres"]},
        },
        "redis": {
            "environment": {"REDIS_PASSWORD": "sandbox"},
            "mem_limit": "128m",
        },
    },
    "networks": {"db-tier": {"internal": True}, "redis-tier": {"internal": True}},
    "volumes": {"db-data": {}},
}


def _topology() -> Topology:
    return Topology(
        project="real",
        services={
            "db": Service(
                name="db", image_id="sha256:db", image_digests=(), networks=("db-tier",),
                restart_policy="no",
                healthcheck={"Test": ["CMD-SHELL", "pg_isready"], "Interval": 2_000_000_000,
                             "Timeout": 2_000_000_000, "Retries": 3},
                command=("postgres",), env_keys=("DOCKER_PG_LLVM_DEPS", "POSTGRES_PASSWORD",
                                                 "POSTGRES_USER"),
                image_env_keys=("DOCKER_PG_LLVM_DEPS",), published_ports=(),
            ),
            "redis": Service(
                name="redis", image_id="sha256:redis", image_digests=(), networks=("redis-tier",),
                restart_policy="no", healthcheck=None,
                command=("redis-server",), env_keys=("REDIS_PASSWORD",),
                image_env_keys=(), published_ports=("80/tcp",),
            ),
        },
        networks={
            "db-tier": Network("db-tier", "bridge", True, {}),
            "redis-tier": Network("redis-tier", "bridge", True, {}),
        },
    )


@pytest.fixture
def declared(tmp_path):
    path = tmp_path / "compose.yaml"
    path.write_text(yaml.safe_dump(DECLARED))
    return path


def test_services_keep_image_identity_and_publish_only_loopback(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    redis = document["services"]["redis"]
    assert redis["image"] == "sha256:redis"
    assert redis["command"] == ["redis-server"]
    assert redis["restart"] == "no"
    assert redis["ports"] == ["127.0.0.1::80/tcp"]
    assert "ports" not in document["services"]["db"]
    assert redis["labels"]["org.infrasage.twin"] == "sandbox"
    assert redis["labels"]["org.infrasage.sandbox.id"] == "abc123"


def test_network_internal_flags_are_matched(declared):
    topology = _topology()
    topology.networks["ui-tier"] = Network("ui-tier", "bridge", False, {})
    document = sandbox.build_compose(topology, "abc123", declared)
    assert document["networks"]["db-tier"]["internal"] is True
    assert document["networks"]["ui-tier"]["internal"] is False
    assert document["networks"]["db-tier"]["driver"] == "bridge"


def test_env_values_come_from_the_declared_compose(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    assert document["services"]["db"]["environment"] == {
        "POSTGRES_PASSWORD": "postgres", "POSTGRES_USER": "postgres"}
    assert document["services"]["redis"]["environment"] == {"REDIS_PASSWORD": "sandbox"}


def test_image_default_keys_are_left_to_the_image(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    assert "DOCKER_PG_LLVM_DEPS" not in document["services"]["db"]["environment"]


def test_undeclared_env_key_fails_closed(declared):
    topology = _topology()
    topology.services["redis"] = dataclasses.replace(
        topology.services["redis"], env_keys=("REDIS_PASSWORD", "DB_HOST"))
    with pytest.raises(sandbox.SandboxError, match="DB_HOST is not declared"):
        sandbox.build_compose(topology, "abc123", declared)


def test_unresolved_declared_value_fails(declared, tmp_path):
    document = dict(DECLARED)
    document["services"] = json.loads(json.dumps(DECLARED["services"]))
    document["services"]["db"]["environment"]["POSTGRES_PASSWORD"] = "${FROM_ENV}"
    path = tmp_path / "compose.yaml"
    path.write_text(yaml.safe_dump(document))
    with pytest.raises(sandbox.SandboxError, match="not a literal declared value"):
        sandbox.build_compose(_topology(), "abc123", path)


def test_bind_mount_is_refused(declared, tmp_path):
    document = json.loads(json.dumps(DECLARED))
    document["services"]["db"]["volumes"] = ["/var/lib/real:/var/lib/postgresql/data"]
    path = tmp_path / "compose.yaml"
    path.write_text(yaml.safe_dump(document))
    with pytest.raises(sandbox.SandboxError, match="bind mount"):
        sandbox.build_compose(_topology(), "abc123", path)


def test_healthcheck_durations_become_compose_strings(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    healthcheck = document["services"]["db"]["healthcheck"]
    assert healthcheck["interval"] == "2s"
    assert healthcheck["timeout"] == "2s"
    assert healthcheck["retries"] == 3
    assert "start_period" not in healthcheck


def test_memory_cap_comes_from_the_declared_entry_or_the_default(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    assert document["services"]["redis"]["mem_limit"] == "128m"
    assert document["services"]["redis"]["cpus"] == 0.5


def test_volume_declarations_follow_the_services(declared):
    document = sandbox.build_compose(_topology(), "abc123", declared)
    assert document["services"]["db"]["volumes"] == ["db-data:/var/lib/postgresql/data"]
    assert set(document["volumes"]) == {"db-data"}


def test_write_sandbox_is_project_scoped_and_round_trips(declared, tmp_path):
    project, path = sandbox.write_sandbox(_topology(), "abc123", tmp_path, declared_path=declared)
    assert project == "infrasage-sbx-abc123"
    assert path == tmp_path / "infrasage-sbx-abc123/compose.yaml"
    document = yaml.safe_load(path.read_text())
    assert set(document["services"]) == {"db", "redis"}
    assert document["services"]["db"]["image"] == "sha256:db"


def test_invalid_sandbox_id_is_refused():
    with pytest.raises(sandbox.SandboxError, match="invalid sandbox id"):
        sandbox.sandbox_project("../infrasage-lab")
