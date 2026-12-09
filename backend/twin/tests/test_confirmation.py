"""Confirmation sandbox tests (roadmap T2). No Docker, no fault injection."""

from __future__ import annotations

import pytest

from backend.api.investigate import InvestigationResult, TestResult
from backend.twin import confirmation


def _result(posterior: dict | None = None, *outcomes: tuple[str, str, str]):
    return InvestigationResult(
        decision="abstain",
        abstained=True,
        posterior=posterior or {},
        tests=[TestResult(test_id=test_id, execution_status=status, outcome=outcome,
                          latency_ms=0)
               for test_id, status, outcome in outcomes],
    )


class FakeSandbox:
    def __init__(self, lifecycle: list, warm: bool = True):
        self.project = "infrasage-sbx-test"
        self.lifecycle = lifecycle
        self.warm = warm

    def up(self):
        self.lifecycle.append("up")

    def down(self):
        self.lifecycle.append("down")

    def warm_up(self):
        self.lifecycle.append("warm")
        return self.warm


@pytest.fixture
def env(monkeypatch):
    lifecycle: list = []
    monkeypatch.setattr(confirmation, "sleep", lambda seconds: None)
    monkeypatch.setattr(confirmation.faults, "lab_network_ip",
                        lambda service, project: "172.20.0.2")
    monkeypatch.setattr(confirmation.faults, "apply",
                        lambda fault, project: lifecycle.append(("apply", fault)))
    monkeypatch.setattr(confirmation.faults, "revert",
                        lambda fault, project: lifecycle.append(("revert", fault)))
    return lifecycle


def test_fault_for_maps_catalogue_labels():
    assert confirmation.fault_for("redis_process_stopped") == "redis_process_stopped"
    assert confirmation.fault_for("worker_redis_network_failure") == "redis_network_unreachable"
    assert confirmation.fault_for("redis_service_degraded") is None


def test_suspects_exclude_healthy_and_keep_the_strongest():
    result = _result({"no_fault": 0.4, "b_cause": 0.3, "a_cause": 0.3, "weak": 0.05})
    assert confirmation.suspects(result, limit=2) == ["a_cause", "b_cause"]
    assert confirmation.suspects(result, floor=0.35) == []


def test_confirm_reproduces_one_cause_and_rejects_another(env):
    observed = _result({"redis_process_stopped": 0.45, "worker_process_stopped": 0.3},
                       ("redis_runtime_state", "completed", "stopped"))
    same = _result({}, ("redis_runtime_state", "completed", "stopped"))
    other = _result({}, ("redis_runtime_state", "completed", "running"))
    results = [same, other]
    boxes = []

    def factory():
        box = FakeSandbox(env)
        boxes.append(box)
        return box

    report = confirmation.confirm(
        observed, factory, investigate_fn=lambda target, **kwargs: results.pop(0))

    assert len(boxes) == 2
    assert [c.status for c in report.candidates] == ["reproduced", "different"]
    assert report.reproduced == ("redis_process_stopped",)
    assert report.conclusive
    assert "redis_process_stopped" in report.statement
    assert report.candidates[1].differences[0].sandbox == ("completed", "running")
    assert env.count("up") == 2 and env.count("down") == 2
    assert ("apply", "redis_process_stopped") in env
    assert ("revert", "redis_process_stopped") in env


def test_confirm_marks_a_cause_without_a_sandbox_fault(env):
    observed = _result({"redis_service_degraded": 0.6})
    report = confirmation.confirm(
        observed, lambda: pytest.fail("a sandbox must not start"),
        investigate_fn=lambda *args, **kwargs: pytest.fail("no investigation"))
    assert report.candidates[0].status == "no_fault"
    assert report.candidates[0].fault is None
    assert not report.conclusive


def test_confirm_skips_when_the_time_cap_is_hit(env):
    observed = _result({"redis_process_stopped": 0.6})
    report = confirmation.confirm(
        observed, lambda: pytest.fail("a sandbox must not start"), max_seconds=-1)
    assert report.candidates[0].status == "skipped"
    assert report.candidates[0].reason == "time cap"


def test_confirm_tears_down_when_the_investigation_fails(env):
    observed = _result({"redis_process_stopped": 0.6})

    def explode(*args, **kwargs):
        raise RuntimeError("investigation failed")

    with pytest.raises(RuntimeError, match="investigation failed"):
        confirmation.confirm(observed, lambda: FakeSandbox(env), investigate_fn=explode)
    assert env[-1] == "down"
    assert ("revert", "redis_process_stopped") in env


def test_confirm_reports_a_failed_warm_up_without_injecting(env):
    observed = _result({"redis_process_stopped": 0.6})
    report = confirmation.confirm(
        observed, lambda: FakeSandbox(env, warm=False),
        investigate_fn=lambda *args, **kwargs: pytest.fail("no investigation"))
    assert report.candidates[0].status == "error"
    assert report.candidates[0].reason == "warm-up failed"
    assert not any(item == ("apply", "redis_process_stopped") for item in env)
    assert env[-1] == "down"


def test_confirm_is_inconclusive_when_two_causes_match(env):
    observed = _result({"redis_process_stopped": 0.45, "worker_process_stopped": 0.3},
                       ("redis_runtime_state", "completed", "stopped"))
    same = _result({}, ("redis_runtime_state", "completed", "stopped"))
    report = confirmation.confirm(
        observed, lambda: FakeSandbox(env),
        investigate_fn=lambda *args, **kwargs: same)
    assert len(report.reproduced) == 2
    assert not report.conclusive
    assert "did not confirm" in report.statement


def test_named_hypotheses_replace_the_abstention_suspects(env):
    # A confident diagnosis has no abstention suspects, but the agent may still name its leader.
    observed = _result({"redis_process_stopped": 0.95}, ("redis_runtime_state", "completed", "stopped"))
    same = _result({}, ("redis_runtime_state", "completed", "stopped"))
    report = confirmation.confirm(
        observed, lambda: FakeSandbox(env), hypotheses=["redis_process_stopped", "redis_process_stopped"],
        investigate_fn=lambda target, **kwargs: same)
    assert [c.hypothesis for c in report.candidates] == ["redis_process_stopped"]
    assert report.reproduced == ("redis_process_stopped",) and report.conclusive
    assert env == ["up", "warm", ("apply", "redis_process_stopped"), ("revert", "redis_process_stopped"), "down"]
