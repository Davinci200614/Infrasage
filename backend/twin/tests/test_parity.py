"""Parity comparison tests (T1 step 10). No Docker and no live lab are needed."""

from __future__ import annotations

from backend.api.investigate import InvestigationResult, TestResult
from backend.twin import parity


def _result(decision: str, *outcomes: tuple[str, str, str]) -> InvestigationResult:
    return InvestigationResult(
        decision=decision,
        abstained=decision == "abstain",
        tests=[TestResult(test_id=test_id, execution_status=status, outcome=outcome,
                          latency_ms=0)
               for test_id, status, outcome in outcomes],
    )


def test_equal_when_every_outcome_matches():
    real = _result("healthy", ("redis_runtime_state", "completed", "running"),
                   ("worker_redis_connectivity", "completed", "connected"))
    sandbox = _result("healthy", ("redis_runtime_state", "completed", "running"),
                      ("worker_redis_connectivity", "completed", "connected"))
    report = parity.compare(real, sandbox)
    assert report.equal and report.compared == 2
    assert report.differences == ()


def test_reports_a_changed_outcome():
    real = _result("healthy", ("redis_runtime_state", "completed", "running"))
    sandbox = _result("diagnosed", ("redis_runtime_state", "completed", "stopped"))
    report = parity.compare(real, sandbox)
    assert not report.equal
    assert report.differences[0].test_id == "redis_runtime_state"
    assert report.differences[0].real == ("completed", "running")
    assert report.differences[0].sandbox == ("completed", "stopped")


def test_reports_a_probe_that_one_side_did_not_run():
    real = _result("healthy", ("redis_runtime_state", "completed", "running"))
    sandbox = _result("healthy", ("redis_runtime_state", "completed", "running"),
                      ("worker_redis_connectivity", "completed", "connected"))
    report = parity.compare(real, sandbox)
    assert not report.equal
    assert report.differences[0].test_id == "worker_redis_connectivity"
    assert report.differences[0].real is None


def test_common_only_ignores_a_probe_that_one_side_did_not_run():
    real = _result("healthy", ("redis_runtime_state", "completed", "running"))
    sandbox = _result("healthy", ("redis_runtime_state", "completed", "running"),
                      ("worker_redis_connectivity", "completed", "connected"))
    assert not parity.compare(real, sandbox).equal
    report = parity.compare(real, sandbox, common_only=True)
    assert report.equal and report.compared == 1


def test_probe_investigates_both_targets(monkeypatch):
    calls = []

    def fake(target, **kwargs):
        calls.append((target.compose_project, kwargs))
        return _result("healthy", ("redis_runtime_state", "completed", "running"))

    monkeypatch.setattr(parity, "investigate", fake)
    report = parity.probe(parity.LabTarget(compose_project="real"),
                          parity.LabTarget(compose_project="sandbox"), exhaustive=True)
    assert report.equal
    assert [call[0] for call in calls] == ["real", "sandbox"]
    assert all(call[1] == {"exhaustive": True} for call in calls)
