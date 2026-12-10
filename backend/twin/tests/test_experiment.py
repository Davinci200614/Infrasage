import json
from pathlib import Path

import jsonschema
import pytest

from backend.api.investigate import InvestigationResult, LabTarget
from backend.twin.ground_truth import store
from backend.twin.runner import experiment

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "experiments" / "schema" / "run_record.schema.json"

RUN_ID = "redis_process_stopped-0001"


@pytest.fixture
def run_env(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(store, "DIR", tmp_path / "ground_truth")
    return tmp_path


def test_stub_diagnostic_returns_a_fixed_answer():
    result = experiment.stub_investigate(LabTarget())
    assert result.decision == "stub_cause"
    assert result.abstained is False


def test_full_run_writes_a_valid_record(lab_env, run_env):
    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, investigate=experiment.stub_investigate, warmup_seconds=0.0)
    assert record["lab_status"] == "valid"
    assert record["scenario"] == "redis_process_stopped"
    assert record["split"] == "calibration"
    assert record["ground_truth_label"] == "redis_process_stopped"
    assert record["scored"] == {"correct": False, "abstained": False}
    assert record["diagnosis"]["decision"] == "stub_cause"
    assert record["injection"]["status"] == "verified"
    assert record["injection"]["method"] == "docker_stop"
    assert (run_env / "runs" / f"{RUN_ID}.json").exists()


@pytest.mark.parametrize("seed, exhaustive", [(420, True), (421, False)])
def test_split_not_fault_selects_exhaustive_investigation(lab_env, run_env, seed, exhaustive):
    seen = {}

    def stub(target, energy_client=None, *, exhaustive=False):
        seen["exhaustive"] = exhaustive
        return experiment.stub_investigate(target)

    experiment.run("redis_process_stopped", seed=seed, run_id=RUN_ID, target=lab_env.target,
                   investigate=stub, warmup_seconds=0.0)
    assert seen["exhaustive"] is exhaustive


def test_engine_payload_is_saved_beside_the_record_and_referenced(lab_env, run_env):
    from backend.api.investigate import TestResult

    def stub(target, energy_client=None, *, exhaustive=False):
        return InvestigationResult("redis_process_stopped", False, {"redis_process_stopped": 0.9},
                                   [TestResult("redis_runtime_state", "stopped", "completed", 5)], 1, 0.1,
                                   payload={"investigation": {"evidence_records": []}})

    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target,
                            investigate=stub, warmup_seconds=0.0)
    reference = record["diagnosis"]["tests"][0]["raw_reference"]
    assert reference == f"investigations/{RUN_ID}.json"
    assert json.loads((run_env / "runs" / reference).read_text()) == {"investigation": {"evidence_records": []}}
    assert "payload" not in record["diagnosis"]
    jsonschema.validate(record, json.loads(SCHEMA_PATH.read_text()))
    assert sorted(p.name for p in (run_env / "runs").glob("*.json")) == [f"{RUN_ID}.json"]


def test_label_timing_and_run_record_contents(lab_env, run_env, tmp_path, monkeypatch):
    seen: dict = {}

    def stub(target: LabTarget, energy_client=None, *, exhaustive=False) -> InvestigationResult:
        seen["label_exists_at_investigation"] = store.path_for(RUN_ID).exists()
        return experiment.stub_investigate(target)

    _ = experiment.run(
        "redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, investigate=stub, warmup_seconds=0.0
    )
    assert seen["label_exists_at_investigation"] is True
    assert store.read(RUN_ID)["ground_truth_label"] == "redis_process_stopped"
    saved = json.loads((run_env / "runs" / f"{RUN_ID}.json").read_text())
    assert saved["ground_truth_label"] == "redis_process_stopped"
    assert saved["scored"]["correct"] is False


def test_invalid_baseline_stops_and_tears_down(lab_env, run_env):
    lab_env.psql_sees_votes = False
    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, warmup_seconds=0.0)
    assert record["lab_status"] == "invalid_baseline"
    assert not store.path_for(RUN_ID).exists()
    assert any("down" in call for call in lab_env.calls)


def test_injection_failure_stops_before_writing_the_label(lab_env, run_env):
    lab_env.stop_takes_effect = False
    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, warmup_seconds=0.0)
    assert record["lab_status"] == "injection_failed"
    assert not store.path_for(RUN_ID).exists()
    assert any("down" in call for call in lab_env.calls)


def test_investigation_error_marks_the_run_error_and_tears_down(lab_env, run_env):
    def boom(target: LabTarget, energy_client=None, *, exhaustive=False) -> InvestigationResult:
        raise RuntimeError("engine down")

    record = experiment.run(
        "redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, investigate=boom, warmup_seconds=0.0
    )
    assert record["lab_status"] == "error"
    assert any("down" in call for call in lab_env.calls)


def test_full_run_tears_the_stack_down_after_successful_injection(lab_env, run_env):
    experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target,
                   investigate=experiment.stub_investigate, warmup_seconds=0.0)
    assert any("down" in call for call in lab_env.calls)
    # Start is called with full container ID
    assert any(call[0] == "start" and "redis" in call[1] for call in lab_env.calls)


def test_run_record_validates_against_schema(lab_env, run_env):
    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target, investigate=experiment.stub_investigate, warmup_seconds=0.0)
    schema = json.loads(SCHEMA_PATH.read_text())
    jsonschema.validate(record, schema)


def test_default_seed_is_resolved_at_call_time(lab_env, run_env, monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setitem(experiment.WORKLOAD, 'seed', 777)
    workload = MagicMock(return_value=[])
    monkeypatch.setattr(experiment, 'run_workload', workload)
    record = experiment.run('redis_process_stopped', run_id=RUN_ID,
                            target=lab_env.target, warmup_seconds=0.0,
                            investigate=experiment.stub_investigate)
    assert record['lab_status'] == 'valid'
    assert record['seed'] == 777
    assert record['split'] == 'evaluation'
    assert workload.call_args.kwargs['seed'] == 777


def test_redis_endpoint_is_read_before_injection_and_passed_as_target_identity(lab_env, run_env, monkeypatch):
    order = []
    monkeypatch.setattr(experiment.injector, "lab_network_ip", lambda service, project: order.append("ip") or "172.18.0.9")
    apply = experiment.injector.apply
    monkeypatch.setattr(experiment.injector, "apply", lambda name, project: order.append("inject") or apply(name, project))
    seen = {}

    def stub(target, energy_client=None, *, exhaustive=False):
        seen["target"] = target
        return experiment.stub_investigate(target)

    experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target,
                   investigate=stub, warmup_seconds=0.0)
    assert order[:2] == ["ip", "inject"]
    assert seen["target"] == LabTarget(compose_project=experiment.LAB_PROJECT, redis_host="172.18.0.9")


def test_unreadable_redis_endpoint_falls_back_to_the_bridge(lab_env, run_env, monkeypatch):
    def fail(service, project):
        raise RuntimeError("inspect failed")

    monkeypatch.setattr(experiment.injector, "lab_network_ip", fail)
    seen = {}

    def stub(target, energy_client=None, *, exhaustive=False):
        seen["target"] = target
        return experiment.stub_investigate(target)

    record = experiment.run("redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target,
                            investigate=stub, warmup_seconds=0.0)
    assert record["lab_status"] == "valid"
    assert seen["target"].redis_host is None


def test_run_uses_the_supplied_lifecycle_project_and_target(lab_env, run_env):
    calls = []

    class Recording:
        environment = "sandbox-test"
        project = "infrasage-sbx-test"

        def reset(self):
            calls.append("reset")
            experiment.lab.reset()

        def down(self):
            calls.append("down")
            experiment.lab.down()

        def check_baseline(self, target=None, timeout=None):
            calls.append(("baseline", target))
            return {"ok": True}

        def residue(self):
            return experiment.lab.residue()

        def override_file_hash(self):
            return "sandbox-hash"

    record = experiment.run(
        "redis_process_stopped", seed=420, run_id=RUN_ID, target=lab_env.target,
        investigate=experiment.stub_investigate, warmup_seconds=0.0,
        lifecycle=Recording(), project="infrasage-sbx-test")

    assert record["lab_status"] == "valid"
    assert record["environment"] == "sandbox-test"
    assert record["override_file_hash"] == "sandbox-hash"
    assert ("baseline", lab_env.target) in calls
    assert "reset" in calls and calls[-1] == "down"
    assert any("infrasage-sbx-test" in arg for call in lab_env.calls for arg in call
               if isinstance(arg, str))


@pytest.mark.parametrize("seed", [421, 420])
def test_agent_check_is_a_campaign_option_scored_beside_the_engine_verdict(lab_env, run_env, seed):
    seen = {}
    check = {"ran": True, "rule": "r", "probes": ["worker_redis_endpoint"], "decision": "redis_process_stopped",
             "posterior": {"redis_process_stopped": 0.9}, "tests": [
                 {"test_id": "worker_redis_endpoint", "outcome": "incorrect", "execution_status": "completed"}]}

    def stub(target, energy_client=None, *, exhaustive=False, agent_check=False):
        seen.update(exhaustive=exhaustive, agent_check=agent_check)
        return InvestigationResult("no_fault", False, {"no_fault": 0.85}, [], 0, 0.1, payload={"agent_check": check})

    record = experiment.run("redis_process_stopped", seed=seed, run_id=RUN_ID, target=lab_env.target,
                            investigate=stub, warmup_seconds=0.0, agent_check=True)
    assert seen == {"exhaustive": seed % 2 == 0, "agent_check": True}
    assert record["diagnosis"]["decision"] == "no_fault" and record["diagnosis"]["agent_check"] == check
    assert record["scored"] == {"correct": False, "abstained": False, "agent_check": {
        "decision": "redis_process_stopped", "correct": True, "abstained": False}}
    jsonschema.validate(record, json.loads(SCHEMA_PATH.read_text()))


def test_without_the_option_the_investigate_call_is_unchanged(lab_env, run_env):
    def stub(target, energy_client=None, *, exhaustive=False):  # no agent_check keyword at all
        return experiment.stub_investigate(target)

    record = experiment.run("redis_process_stopped", seed=421, run_id=RUN_ID, target=lab_env.target,
                            investigate=stub, warmup_seconds=0.0)
    assert "agent_check" not in record["scored"] and "agent_check" not in record["diagnosis"]
