import pytest

from backend.twin.injector import injector


def test_apply_stops_the_service_and_verifies(lab_env):
    result = injector.apply("redis_process_stopped")
    assert result["method"] == "docker_stop"
    assert result["status"] == "verified"
    assert result["target_service"] == "redis"
    assert lab_env.running["redis"] is False
    # Stop is called with full container ID
    assert any(call[0] == "stop" and "redis" in call[1] for call in lab_env.calls)


def test_apply_reports_failed_when_the_stop_does_not_take_effect(lab_env):
    lab_env.stop_takes_effect = False
    result = injector.apply("postgres_unavailable")
    assert result["status"] == "failed"
    assert lab_env.running["db"] is True


def test_revert_restarts_the_service_and_verifies(lab_env):
    injector.apply("postgres_unavailable")
    result = injector.revert("postgres_unavailable")
    assert result["method"] == "docker_start"
    assert result["status"] == "verified"
    assert lab_env.running["db"] is True


def test_unverified_target_is_refused(lab_env):
    lab_env.running.pop("redis")  # no container carries the lab's labels
    try:
        injector.apply("redis_process_stopped")
    except RuntimeError as exc:
        assert "expected one infrasage-lab/redis container" in str(exc)
    else:
        raise AssertionError("injector must refuse a container without the lab label")


def test_chaos_injection_verifies_the_stopped_process(lab_env):
    result = injector.apply("other_unknown")
    assert result["method"] == "chaos"
    assert result["status"] == "verified"
    assert lab_env.process_stopped is True


def test_chaos_revert_resumes_the_process(lab_env):
    injector.apply("other_unknown")
    result = injector.revert("other_unknown")
    assert result["method"] == "chaos_revert"
    assert result["status"] == "verified"
    assert lab_env.process_stopped is False


def test_dns_revert_uses_the_actual_redis_address(lab_env):
    """Docker picks the subnet, so revert must not assume the 172.18 range."""
    assert injector.apply("connectivity_or_endpoint")["status"] == "verified"
    result = injector.revert("connectivity_or_endpoint")
    assert result["status"] == "verified"
    assert lab_env.hosts_override is False


def test_network_partition_uses_the_peer_network_and_reverts(lab_env):
    result = injector.apply("redis_network_unreachable")
    assert result["status"] == "verified"
    disconnect = next(call for call in lab_env.calls if call[0] == "network" and "disconnect" in call)
    assert disconnect[2] == "infrasage-lab_back-tier"
    reverted = injector.revert("redis_network_unreachable")
    assert reverted["status"] == "verified"


def test_injection_targets_the_requested_project(lab_env):
    injector.apply("redis_network_unreachable", project="infrasage-sbx-abc123")
    labels = [arg for call in lab_env.calls for arg in call
              if arg.startswith("label=com.docker.compose.project=")]
    assert "label=com.docker.compose.project=infrasage-sbx-abc123" in labels


def test_unknown_fault_is_refused():
    try:
        injector.apply("not_in_the_catalogue")
    except KeyError:
        pass
    else:
        raise AssertionError("ad hoc faults outside the catalogue must not run")


@pytest.mark.parametrize("project", [
    "voting-app-demo", "", "prod", "infrasage-sbx-", "infrasage-sbx-../x", "infrasage-sbx-ABC123",
    "infrasage-lab-extra", "infrasage-sbx-abc123 ",
])
def test_injection_outside_the_twin_and_sandboxes_is_refused_before_docker(lab_env, project):
    for action in (injector.apply, injector.revert):
        with pytest.raises(ValueError, match="fault injection refused"):
            action("redis_process_stopped", project=project)
    with pytest.raises(ValueError, match="fault injection refused"):
        injector.container("redis", project)
    assert lab_env.calls == []


@pytest.mark.parametrize("project", ["infrasage-lab", "infrasage-sbx-abc123", "infrasage-sbx-0f9e8d7c"])
def test_twin_lab_and_sandbox_projects_are_allowed(project):
    assert injector.allowed_project(project) == project
