"""The agent-requested sandbox validation (T2 on request). No Docker, no fault injection."""

from __future__ import annotations

import json

import pytest

from backend.api.investigate import InvestigationResult, TestResult
from backend.twin import agent_validation, confirmation
from backend.twin.tests.test_confirmation import FakeSandbox


def _result(*outcomes, decision="diagnosed"):
    return InvestigationResult(decision=decision, abstained=False, posterior={},
                               tests=[TestResult(test_id=t, execution_status="completed", outcome=o,
                                                 latency_ms=0) for t, o in outcomes])


@pytest.fixture
def faults(monkeypatch):
    lifecycle: list = []
    monkeypatch.setattr(confirmation, "sleep", lambda seconds: None)
    monkeypatch.setattr(confirmation.faults, "lab_network_ip", lambda service, project: "172.20.0.2")
    monkeypatch.setattr(confirmation.faults, "apply", lambda fault, project: lifecycle.append(("apply", fault)))
    monkeypatch.setattr(confirmation.faults, "revert", lambda fault, project: lifecycle.append(("revert", fault)))
    return lifecycle


def _run(faults, results, hypotheses, residue=()):
    targets = []

    def investigate_fn(target, **kwargs):
        targets.append((target.compose_project, kwargs))
        return results.pop(0)

    report = agent_validation.run(
        hypotheses, investigate_fn=investigate_fn, sandbox_factory=lambda: FakeSandbox(faults),
        project_fn=lambda: "infrasage-voting-demo", residue_fn=lambda: set(residue))
    return report, targets


def test_reports_a_reproduced_and_a_refuted_hypothesis(faults):
    real = _result(("redis_runtime_state", "stopped"), ("worker_runtime_state", "exited"))
    same = _result(("redis_runtime_state", "stopped"), ("worker_runtime_state", "exited"))
    other = _result(("redis_runtime_state", "running"), ("worker_runtime_state", "exited"))
    report, targets = _run(faults, [real, same, other], ["redis_process_stopped", "worker_process_stopped"])
    assert report["ok"] and report["evidence_kind"] == "sandbox_validation"
    assert report["observed_decision"] == "diagnosed" and report["observed_probes"] == 2
    assert [c["status"] for c in report["candidates"]] == ["reproduced", "different"]
    assert report["candidates"][1]["differences"] == [
        {"test_id": "redis_runtime_state", "real": ["completed", "stopped"], "sandbox": ["completed", "running"]}]
    assert report["reproduced"] == ["redis_process_stopped"] and report["conclusive"]
    # The real lab is observed exhaustively and read-only, then each sandbox once.
    assert targets[0] == ("infrasage-voting-demo", {"exhaustive": True})
    assert faults.count("down") == 2
    json.dumps(report)


def test_a_cause_without_a_sandbox_fault_is_reported_not_guessed(faults):
    report, _ = _run(faults, [_result()], ["redis_service_degraded"])
    assert report["ok"] and report["candidates"][0]["status"] == "no_fault"
    assert report["conclusive"] is False and "up" not in faults


def test_errors_and_residue_are_data(faults):
    def broken(target, **kwargs):
        raise RuntimeError("docker unavailable")
    report = agent_validation.run(["redis_process_stopped"], investigate_fn=broken,
                                  project_fn=lambda: "p", residue_fn=lambda: set())
    assert report["ok"] is False and "docker unavailable" in report["error"]
    report, _ = _run(faults, [_result(), _result()], ["redis_process_stopped"],
                     residue={"infrasage-sbx-abcd"})
    assert report["ok"] is False and report["sandbox_residue"] == ["infrasage-sbx-abcd"]


@pytest.mark.parametrize("hypotheses", [[], ["a", "b", "c"]])
def test_one_or_two_hypotheses_only(hypotheses):
    with pytest.raises(ValueError):
        agent_validation.run(hypotheses, project_fn=lambda: "p", residue_fn=set)


def test_cli_requires_the_fault_injection_flag_and_valid_hypotheses(capsys):
    with pytest.raises(SystemExit):
        agent_validation.main(["--hypothesis", "redis_process_stopped"])
    assert "allow-fault-injection" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        agent_validation.main(["--allow-fault-injection", "--hypothesis", "a", "--hypothesis", "b",
                               "--hypothesis", "c"])
