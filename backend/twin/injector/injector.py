"""Fault injection with its own verification (guide §7.4). Faults come from the catalogue."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from backend.twin import LAB_PROJECT, catalogues, docker

NETWORK_PEER = "redis"  # the partition separates the worker from this service
# The only projects a fault may touch: the twin lab and a matched T1 sandbox.
SANDBOX_PROJECT = re.compile(r"^infrasage-sbx-[a-z0-9]{4,32}$")


def allowed_project(project: str) -> str:
    """Refuse any Compose project that is not the twin lab or a sandbox, before any Docker call."""
    if project == LAB_PROJECT or (isinstance(project, str) and SANDBOX_PROJECT.fullmatch(project)):
        return project
    raise ValueError(f"fault injection refused for project {project!r}: "
                     f"only {LAB_PROJECT} or infrasage-sbx-<id> may be targeted")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _timeout() -> float:
    return catalogues.load("workloads")["timeouts_seconds"]["injection_verify"]


def _fault(name: str) -> dict:
    faults = catalogues.load("faults")["faults"]
    if name not in faults:
        raise KeyError(f"{name!r} is not in the fault catalogue")
    return faults[name]


def _check(proc, action: str):
    if proc.returncode:
        raise RuntimeError(f"{action} failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
    return proc


def container(service: str, project: str = LAB_PROJECT) -> str:
    """Resolve by Compose labels (guide §5.2). Returns full 64-char container ID."""
    allowed_project(project)
    proc = docker.run(
        "ps",
        "-aq",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--filter",
        f"label=com.docker.compose.service={service}",
    )
    ids = proc.stdout.split()
    if proc.returncode or len(ids) != 1:
        raise RuntimeError(f"expected one {project}/{service} container, found {ids or 'none'}")
    short_id = ids[0]
    # Get full 64-char ID via inspect
    proc = docker.run("inspect", "-f", "{{.Id}}", short_id)
    if proc.returncode or not proc.stdout.strip():
        raise RuntimeError(f"could not get full ID for {short_id}")
    return proc.stdout.strip()


def _running(cid: str) -> bool:
    proc = docker.run("inspect", "-f", "{{.State.Running}}", cid)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _process_state(cid: str) -> str:
    """PID 1 state from /proc. A new `docker exec` process is not stopped by SIGSTOP."""
    proc = _check(docker.run("exec", cid, "cat", "/proc/1/status", timeout=_timeout()),
                  "read worker process state")
    for line in proc.stdout.splitlines():
        if line.startswith("State:"):
            return line.split(":", 1)[1].strip()
    raise RuntimeError("worker /proc/1/status has no State line")


def _attached_networks(cid: str) -> dict:
    proc = _check(docker.run("inspect", "-f", "{{json .NetworkSettings.Networks}}", cid),
                  f"inspect {cid[:12]} networks")
    try:
        networks = json.loads(proc.stdout.strip() or "{}")
    except ValueError:
        raise RuntimeError(f"could not read networks for {cid[:12]}") from None
    return networks if isinstance(networks, dict) else {}


def _peer_network(project: str) -> str:
    """The peer's network, whatever the project and role are called.

    Redis has one lab network in every supported topology. The name is still
    readable after the worker is disconnected, which the revert needs.
    """
    networks = sorted(_attached_networks(container(NETWORK_PEER, project)))
    if not networks:
        raise RuntimeError(f"{NETWORK_PEER} has no network in {project}")
    return networks[0]


def _apply_network_partition(fault: dict, project: str) -> tuple[str, str]:
    """Disconnect the worker from the network it shares with redis."""
    worker_cid = container("worker", project)
    network = _peer_network(project)
    injected_at = _now()
    _check(docker.run("network", "disconnect", network, worker_cid, timeout=_timeout()),
           f"network disconnect worker from {network}")
    if network not in _attached_networks(worker_cid):
        return injected_at, worker_cid
    raise RuntimeError(f"Network partition verification failed: worker still connected to {network}")


def _revert_network_partition(fault: dict, project: str) -> tuple[str, str]:
    """Reconnect the worker to the network it shares with redis."""
    worker_cid = container("worker", project)
    network = _peer_network(project)
    reverted_at = _now()
    _check(docker.run("network", "connect", network, worker_cid, timeout=_timeout()),
           f"network connect worker to {network}")
    if network in _attached_networks(worker_cid):
        return reverted_at, worker_cid
    raise RuntimeError(f"Network partition revert verification failed: worker not reconnected to {network}")


def lab_network_ip(service: str, project: str = LAB_PROJECT) -> str:
    """Public read-only lookup of a service's lab-network address."""
    return _lab_network_ip(service, project)


def _lab_network_ip(service: str, project: str) -> str:
    """The service's address on its own Compose network, whatever subnet Docker chose."""
    import json

    cid = container(service, project)
    proc = _check(docker.run("inspect", "-f", "{{json .NetworkSettings.Networks}}", cid),
                  f"inspect {service} networks")
    try:
        networks = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError(f"could not read {service} networks") from None
    for name, settings in networks.items():
        if name.startswith(f"{project}_") and (settings or {}).get("IPAddress"):
            return settings["IPAddress"]
    raise RuntimeError(f"{service} has no address on the lab network")


def _apply_dns_override(fault: dict, project: str) -> tuple[str, str]:
    """Override /etc/hosts in worker to point redis to wrong IP."""
    worker_cid = container("worker", project)
    wrong_ip = fault["injection"]["parameters"]["wrong_ip"]
    injected_at = _now()
    # Backup /etc/hosts and add wrong entry
    _check(docker.run("exec", worker_cid, "cp", "/etc/hosts", "/etc/hosts.infrasage.bak", timeout=_timeout()),
           "backup /etc/hosts")
    _check(docker.run("exec", worker_cid, "sh", "-c", f"echo '{wrong_ip} redis' >> /etc/hosts", timeout=_timeout()),
           "add wrong redis entry to /etc/hosts")
    # Verify: redis should resolve to wrong IP
    proc = docker.run("exec", worker_cid, "getent", "hosts", "redis", timeout=_timeout())
    if proc.returncode == 0 and wrong_ip in proc.stdout:
        return injected_at, worker_cid
    raise RuntimeError(f"DNS override verification failed: redis does not resolve to {wrong_ip}")


def _revert_dns_override(fault: dict, project: str) -> tuple[str, str]:
    """Restore /etc/hosts in worker."""
    worker_cid = container("worker", project)
    reverted_at = _now()
    _check(docker.run("exec", worker_cid, "cp", "/etc/hosts.infrasage.bak", "/etc/hosts", timeout=_timeout()),
           "restore /etc/hosts")
    # Verify: redis should resolve to its real lab address again.
    expected_ip = _lab_network_ip("redis", project)
    proc = docker.run("exec", worker_cid, "getent", "hosts", "redis", timeout=_timeout())
    if proc.returncode == 0 and expected_ip in proc.stdout.split():
        return reverted_at, worker_cid
    raise RuntimeError("DNS override revert verification failed: redis not restored to correct IP")


def _apply_chaos(fault: dict, project: str) -> tuple[str, str]:
    """Send STOP signal to worker process (unmodeled fault)."""
    worker_cid = container("worker", project)
    injected_at = _now()
    _check(docker.run("kill", "--signal=STOP", worker_cid, timeout=_timeout()), "docker kill --signal=STOP worker")
    import time
    time.sleep(0.5)  # Give signal time to take effect
    if not _process_state(worker_cid).startswith("T"):
        raise RuntimeError("Chaos injection verification failed: worker process is not stopped")
    return injected_at, worker_cid


def _revert_chaos(fault: dict, project: str) -> tuple[str, str]:
    """Send CONT signal to resume worker."""
    worker_cid = container("worker", project)
    reverted_at = _now()
    _check(docker.run("kill", "--signal=CONT", worker_cid, timeout=_timeout()), "docker kill --signal=CONT worker")
    import time
    time.sleep(0.5)
    if _process_state(worker_cid).startswith("T"):
        raise RuntimeError("Chaos revert verification failed: worker process is still stopped")
    return reverted_at, worker_cid


def apply(name: str, project: str = LAB_PROJECT) -> dict:
    """Inject, then verify. ``status`` is ``verified`` only if the container state changed."""
    allowed_project(project)
    fault = _fault(name)
    method = fault["injection"]["method"]

    if method == "docker_stop":
        cid = container(fault["target_service"], project)
        injected_at = _now()
        _check(docker.run("stop", cid, timeout=_timeout()), f"docker stop {cid}")
        return {
            "method": method,
            "status": "verified" if not _running(cid) else "failed",
            "injected_at": injected_at,
            "target_service": fault["target_service"],
        }

    elif method == "network_partition":
        injected_at, target_cid = _apply_network_partition(fault, project)
        return {
            "method": method,
            "status": "verified",
            "injected_at": injected_at,
            "target_service": fault["target_service"],
        }

    elif method == "dns_override":
        injected_at, target_cid = _apply_dns_override(fault, project)
        return {
            "method": method,
            "status": "verified",
            "injected_at": injected_at,
            "target_service": fault["target_service"],
        }

    elif method == "chaos":
        injected_at, target_cid = _apply_chaos(fault, project)
        return {
            "method": method,
            "status": "verified",
            "injected_at": injected_at,
            "target_service": fault["target_service"],
        }

    else:
        raise ValueError(f"{name}: injection method {method!r} is not implemented yet")


def revert(name: str, project: str = LAB_PROJECT) -> dict:
    """Undo an injection and verify the container is running again."""
    allowed_project(project)
    fault = _fault(name)
    method = fault["revert"]["method"]

    if method == "docker_start":
        cid = container(fault["target_service"], project)
        reverted_at = _now()
        _check(docker.run("start", cid, timeout=_timeout()), f"docker start {cid}")
        return {
            "method": method,
            "status": "verified" if _running(cid) else "failed",
            "reverted_at": reverted_at,
            "target_service": fault["target_service"],
        }

    elif method == "network_partition_revert":
        reverted_at, target_cid = _revert_network_partition(fault, project)
        return {
            "method": method,
            "status": "verified",
            "reverted_at": reverted_at,
            "target_service": fault["target_service"],
        }

    elif method == "dns_override_revert":
        reverted_at, target_cid = _revert_dns_override(fault, project)
        return {
            "method": method,
            "status": "verified",
            "reverted_at": reverted_at,
            "target_service": fault["target_service"],
        }

    elif method == "chaos_revert":
        reverted_at, target_cid = _revert_chaos(fault, project)
        return {
            "method": method,
            "status": "verified",
            "reverted_at": reverted_at,
            "target_service": fault["target_service"],
        }

    else:
        raise ValueError(f"{name}: revert method {method!r} is not implemented yet")