"""Run the experiment lifecycle on a matched T1 sandbox instead of the twin lab."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from backend.twin.sandbox import SANDBOX_ROOT, Sandbox
from backend.twin.topology import Topology, read_target_topology


class SandboxLifecycle:
    """The interface ``backend.twin.runner.experiment.run`` expects from ``lab``."""

    environment = "voting-app-sandbox-v1"

    def __init__(self, topology: Topology | None = None, sandbox_id: str | None = None,
                 root: str | Path = SANDBOX_ROOT) -> None:
        self.box = Sandbox.create(topology or read_target_topology(), sandbox_id, root)
        self.project = self.box.project

    def reset(self) -> None:
        self.box.up()

    def down(self) -> None:
        self.box.down()

    def check_baseline(self, target: str | None = None, timeout: float | None = None) -> dict[str, Any]:
        return {"ok": self.box.warm_up(timeout or 15.0)}

    def residue(self) -> dict[str, list[str]]:
        return self.box.residue()

    def target(self) -> str:
        return self.box.vote_url()

    def override_file_hash(self) -> str:
        return hashlib.sha256(self.box.compose_path.read_bytes()).hexdigest()
