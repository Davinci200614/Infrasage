"""Sandbox lifecycle tests (T1 steps 3, 4 and 8). No Docker is needed."""

from __future__ import annotations

import json
import subprocess

import pytest
import requests
import yaml

from backend.twin import sandbox
from backend.twin.tests.test_sandbox import DECLARED, _topology


class FakeDocker:
    def __init__(self):
        self.calls: list[tuple[str, ...]] = []
        self.projects: set[str] = set()
        self.left = {"containers": [], "volumes": [], "networks": []}
        self.timeout: str | None = None
        self.vote_row = "a"

    def run(self, *args: str, timeout: float = 30):
        self.calls.append(args)
        if self.timeout and self.timeout in args:
            raise subprocess.TimeoutExpired(args, timeout)
        if args[0] == "ps" and "-a" in args:
            return self._done("\n".join(sorted(self.projects)))
        if args[0] == "network" and "ls" in args and "-q" not in args:
            return self._done("\n".join(sorted(self.projects)))
        if args[0] == "compose":
            project = args[args.index("-p") + 1]
            if "up" in args:
                self.projects.add(project)
            elif "down" in args:
                self.projects.discard(project)
            return self._done("")
        if args[0] == "ps" and "-aq" in args and any("com.docker.compose.service=" in a for a in args):
            service = next(a.rsplit("=", 1)[-1] for a in args if "com.docker.compose.service=" in a)
            return self._done(f"cid-{service}\n")
        if args[0] == "ps" and "-aq" in args:
            return self._done("\n".join(self.left["containers"]))
        if args[0] == "inspect" and "-f" in args and "Ports" in args[-2]:
            return self._done(json.dumps({"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "32777"}]}))
        if args[0] == "exec" and "psql" in args:
            return self._done(self.vote_row + "\n")
        if args[0] == "volume" and "ls" in args:
            return self._done("\n".join(self.left["volumes"]))
        if args[0] == "network" and "ls" in args:
            return self._done("\n".join(self.left["networks"]))
        return self._done("")

    @staticmethod
    def _done(stdout: str):
        return subprocess.CompletedProcess(["docker"], 0, stdout, "")


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr(sandbox.docker, "run", fake.run)
    declared = tmp_path / "compose.yaml"
    declared.write_text(yaml.safe_dump(DECLARED))
    return fake, sandbox.Sandbox.create(_topology(), "abc123", tmp_path, declared_path=declared)


def test_up_uses_the_project_and_waits(env):
    fake, box = env
    box.up()
    call = next(call for call in fake.calls if call[0] == "compose" and "up" in call)
    assert "infrasage-sbx-abc123" in call
    assert "--wait" in call
    assert "infrasage-sbx-abc123" in fake.projects


def test_up_refuses_a_second_sandbox(env):
    fake, box = env
    fake.projects.add("infrasage-sbx-other")
    with pytest.raises(sandbox.SandboxError, match="another sandbox"):
        box.up()


def test_up_tears_down_when_it_times_out(env):
    fake, box = env
    fake.timeout = "up"
    with pytest.raises(sandbox.SandboxError, match="start failed"):
        box.up()
    assert any("down" in call for call in fake.calls if call[0] == "compose")
    assert "infrasage-sbx-abc123" not in fake.projects


def test_down_removes_volumes_and_orphans(env):
    fake, box = env
    box.down()
    call = next(call for call in fake.calls if call[0] == "compose" and "down" in call)
    assert "-v" in call and "--remove-orphans" in call


def test_down_refuses_a_dirty_residue(env):
    fake, box = env
    fake.left["networks"] = ["net-1"]
    with pytest.raises(sandbox.SandboxError, match="residue"):
        box.down()


def test_residue_is_queried_by_project_label(env):
    fake, box = env
    assert box.residue() == {"containers": [], "volumes": [], "networks": []}
    label = "label=com.docker.compose.project=infrasage-sbx-abc123"
    assert sum(label in call for call in fake.calls) == 3


def test_path_must_belong_to_the_project(tmp_path):
    with pytest.raises(sandbox.SandboxError, match="does not belong"):
        sandbox.Sandbox("infrasage-sbx-abc123", tmp_path / "other/compose.yaml")


def test_warm_up_posts_a_vote_and_confirms_the_row(env, monkeypatch):
    fake, box = env
    sent = {}

    def post(url, **kwargs):
        sent["url"], sent["cookies"] = url, kwargs["cookies"]
        return type("Response", (), {"status_code": 200})()

    monkeypatch.setattr(sandbox.requests, "post", post)
    assert box.warm_up(timeout=1) is True
    assert sent["url"] == "http://127.0.0.1:32777/"
    assert sent["cookies"]["voter_id"].startswith("sandbox-")
    assert any(call[0] == "exec" and "psql" in call for call in fake.calls)


def test_warm_up_fails_when_the_vote_never_lands(env, monkeypatch):
    fake, box = env
    fake.vote_row = ""
    monkeypatch.setattr(sandbox.requests, "post",
                        lambda *args, **kwargs: type("Response", (), {"status_code": 200})())
    assert box.warm_up(timeout=0.01) is False


def test_warm_up_fails_when_the_post_fails(env, monkeypatch):
    _, box = env
    def post(*args, **kwargs):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(sandbox.requests, "post", post)
    assert box.warm_up(timeout=0.01) is False
