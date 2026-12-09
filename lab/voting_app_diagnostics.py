"""Voting App diagnostics and the adapter from Docker evidence to Core V1."""
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import math
import time
from typing import Any, Callable, Mapping, Sequence

# (test_id, acquire) -> (evidence, measured_joules | None, energy_method)
EnergyMeasure = Callable[[str, Callable[[], Any]], tuple[Any, float | None, str]]
# Optional observer for one live run. The API sets it per thread; every other caller leaves it unset.
PROGRESS_CALLBACK: ContextVar[Callable[[dict[str, Any]], None] | None] = ContextVar(
    'voting_app_progress', default=None)


def report_progress(**event: Any) -> None:
    """Report one progress event. A progress failure must never stop a diagnosis."""
    callback = PROGRESS_CALLBACK.get()
    if callback is None:
        return
    try:
        callback(event)
    except Exception:
        pass

from backend.collectors.docker import DockerCollector, valid_container_id, valid_container_name
from backend.collectors.tcp_probe import CONFIG_KEYS, valid_probe_config
from backend.collectors.tcp_probe_helper import PROTOCOL, TCP_OUTCOMES
from backend.collectors.collection_orchestrator import CollectionOrchestrator
from backend.core.models import (
    CandidateBinding, Capability, DiagnosticTest, Evidence, ExecutionStatus,
    InvestigationRequest, LiveInvestigationResult, Observation, validate_cost,
)
from backend.core.orchestrator import StoppingConfig, run_live_investigation
from lab.voting_app_descriptor import VOTING_APP
from lab.voting_app_probes import EXTENDED_PROBES, ProbeContext, execute_probe
from backend.diagnosis.catalogue_loader import DEFAULT_CATALOGUE_DIR, LoadedCatalogues
from backend.optimization.planner import DiagnosticPolicy

VOTING_APP_CATALOGUE_DIR = DEFAULT_CATALOGUE_DIR
RUNTIME_OUTCOMES = {'running': 'running', 'exited': 'stopped', 'restarting': 'restarting'}
REDIS_PING_ENDPOINT = ('127.0.0.1', 6379)
REDIS_PING_OPERATION = 'redis_tcp_ping'
OPERATIONS = {
    'redis_runtime_state': 'container_process_state',
    'worker_runtime_state': 'container_process_state',
    'redis_service_health': REDIS_PING_OPERATION,
    'worker_redis_connectivity': 'worker_to_redis_tcp',
}
VOTING_APP_UNKNOWN_HYPOTHESES = VOTING_APP.unknown_hypotheses


def _redis_ping_outcome(exit_code, output):
    if exit_code == 0 and output == 'PONG':
        return 'healthy'
    if exit_code == 1 and output in {
        f'Could not connect to Redis at 127.0.0.1:6379: {error}'
        for error in ('Connection refused', 'Connection timed out', 'Host is unreachable')
    }:
        return 'unreachable'
    if exit_code == 124 or (exit_code in (0, 1) and output.startswith(
            ('LOADING ', 'BUSY ', 'NOAUTH ', 'NOPERM ', 'Error: Server closed the connection'))):
        return 'degraded'
    return None


def _redis_ping_matches(result, identity):
    sample = result.get('redis_ping')
    return (isinstance(sample, dict)
            and sample.get('container_id') == identity.get('container_id')
            and sample.get('endpoint') == dict(zip(('host', 'port'), REDIS_PING_ENDPOINT))
            and type(sample.get('exit_code')) is int and isinstance(sample.get('output'), str)
            and sample.get('observed_at') == result.get('observed_at')
            and (outcome := _redis_ping_outcome(sample['exit_code'], sample['output'])) is not None
            and outcome == result.get('data', {}).get('outcome'))


class CollectorManager:
    """
    Interface between the diagnostic system and infrastructure collectors.

    Responsibilities:
    - Collect the initial infrastructure snapshot.
    - Resolve diagnostic tests from the catalogue.
    - Enforce live execution permissions.
    - Dispatch verified operations to Docker providers.
    - Return raw execution results.

    It does not:
    - Select the next diagnostic test.
    - Interpret diagnostic outcomes.
    - Calculate Bayesian probabilities.
    - Update beliefs.
    """

    def __init__(self, catalogue, collection_orchestrator=None, *, docker_collector=None):
        # Adapt the Phase 1 loader without changing its API or its documents.
        self.catalogue = catalogue
        self.collection_orchestrator = collection_orchestrator
        self.docker_collector = docker_collector
        self._owns_docker = False
        self._verified_definitions = {}

    # --------------------------------------------------
    # INITIAL SNAPSHOT
    # --------------------------------------------------

    def collect_snapshot(self, target=None):
        try:
            if self.collection_orchestrator is None:
                self.collection_orchestrator = CollectionOrchestrator()
            return self.collection_orchestrator.collect_initial()
        except Exception as error:
            return {"netdata": None, "docker": None, "errors": {"collection": str(error)}}

    # --------------------------------------------------
    # TEST IDENTIFIER
    # --------------------------------------------------

    def _get_test_id(self, test):

        if isinstance(test, str):
            return test

        if isinstance(test, dict):
            return test.get("identifier") or test.get("id")

        if hasattr(test, "identifier"):
            return test.identifier

        return None

    # --------------------------------------------------
    # CATALOGUE RESOLUTION
    # --------------------------------------------------

    def _get_test_definition(self, test_id):
        if test_id in self._verified_definitions:
            return self._verified_definitions[test_id]
        if isinstance(self.catalogue, LoadedCatalogues):
            return self.catalogue.test_metadata.get(test_id)
        if isinstance(self.catalogue, dict) and isinstance(self.catalogue.get("tests"), dict):
            return self.catalogue["tests"].get(test_id)
        return None

    # --------------------------------------------------
    # TARGETED DIAGNOSTIC TEST
    # --------------------------------------------------

    def execute_test(self, test, target):
        test_id = self._get_test_id(test)
        if not isinstance(test_id, str) or not test_id.strip():
            return self._result(test_id, "unavailable", error="Invalid test identifier")
        definition = self._get_test_definition(test_id)
        if not isinstance(definition, dict):
            return self._result(test_id, "unavailable", error="Test not found or malformed catalogue definition")
        execution = definition.get("execution")
        availability = definition.get("availability")
        if not isinstance(execution, dict) or not isinstance(availability, dict):
            return self._result(test_id, "unavailable", error="Malformed execution metadata")
        if availability.get("live") is not True:
            return self._result(test_id, "unavailable", error="Live execution is disabled for this test")
        if execution.get("binding_status") != "verified":
            return self._result(test_id, "unavailable", error="Test binding has not been verified")
        binding = execution.get("live_binding")
        if not self._valid_binding(binding):
            return self._result(test_id, "unavailable", error="Malformed or missing verified live binding")
        if (definition.get("provider") != "docker"
                or test_id not in OPERATIONS
                or execution.get("logical_operation") != OPERATIONS[test_id]
                or binding["operation"] != OPERATIONS[test_id]):
            return self._result(test_id, "unavailable", error="Unsupported provider, test or operation")
        if not self._target_matches(target, binding):
            return self._result(test_id, "unavailable", error="Missing, ambiguous or mismatched target identity")
        if test_id == "worker_redis_connectivity" and any(
                key in target and target[key] != binding[key] for key in CONFIG_KEYS):
            return self._result(test_id, "unavailable", error="Probe endpoint or configuration differs from verified binding")
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(binding["verified_at"])).total_seconds()
        if age < 0 or age > binding["freshness_max_seconds"]:
            return self._result(test_id, "unavailable", error="Runtime binding verification expired; verify again")
        try:
            result = self._execute_docker_test(test_id, execution["logical_operation"], target)
            if result.get("status") == "completed":
                actual = result.get("target", {})
                if (actual.get("container_id") != binding["container_id"]
                        or actual.get("container_name") != binding["container_name"]
                        or result.get("docker_endpoint") != binding["docker_endpoint"]):
                    return {**result, "status": "failed", "binding": deepcopy(binding),
                            "error": "Docker identity changed since binding verification"}
                if test_id == "worker_redis_connectivity" and not self._connectivity_result_matches(result, binding):
                    return {**result, "status": "failed", "binding": deepcopy(binding),
                            "error": "Probe result differs from verified endpoint or namespace"}
                if test_id == 'redis_service_health' and not _redis_ping_matches(result, binding):
                    return {**result, 'status': 'failed', 'error': 'Redis PING evidence failed verification'}
            result["binding"] = deepcopy(binding)
            return result
        except Exception as error:
            return self._result(test_id, "failed", error=str(error))

    # --------------------------------------------------
    # DOCKER OPERATIONS
    # --------------------------------------------------

    def _execute_docker_test(self, test_id, operation, target, *, deadline_at=None):

        if operation == "worker_to_redis_tcp":
            binding = self._get_test_definition(test_id)["execution"]["live_binding"]
            return self._execute_connectivity(test_id, target, {key: binding[key] for key in CONFIG_KEYS})

        if operation == "container_process_state":
            return self._execute_runtime_state(test_id, target)
        if operation == REDIS_PING_OPERATION:
            return self._execute_redis_ping(target, deadline_at=deadline_at)

        return self._result(
            test_id,
            "unavailable",
            error=f"Unsupported Docker operation: {operation}"
        )

    def _execute_runtime_state(self, test_id, target):
        # Targeted inspect only: no Netdata requests, stats or whole-host snapshot.
        result = self._docker().inspect_runtime(
            container_id=target.get("container_id"), container_name=target.get("container_name"))
        return {**result, "test_id": test_id}

    def _execute_redis_ping(self, target, *, deadline_at=None):
        """Check the canonical Redis TCP listener from inside its own container."""
        start = time.monotonic()
        deadline = deadline_at if deadline_at is not None else start + 5.0
        provider = self._docker(timeout=2)
        client = provider.client
        original_timeout = client.api.timeout

        def call(function, *args, **kwargs):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Redis PING execution deadline exceeded')
            client.api.timeout = remaining
            return function(*args, **kwargs)

        try:
            before = call(provider.inspect_runtime, **{
                key: target[key] for key in ('container_id', 'container_name') if target.get(key) is not None
            })
            result = {**before, 'test_id': 'redis_service_health'}
            if before['status'] != 'completed':
                return result
            if before['data']['status'] != 'running':
                return {**result, 'status': 'unavailable', 'error': 'Redis container is not running'}
            cid = before['target']['container_id']
            container = call(client.containers.get, cid)
            if container.id != cid:
                return {**result, 'status': 'failed', 'error': 'Redis container identity changed'}
            host, port = REDIS_PING_ENDPOINT
            reply = call(container.exec_run, ['timeout', '2', 'redis-cli', '--raw', '-h', host, '-p', str(port), 'PING'],
                         environment={'LC_ALL': 'C'})
            output = reply.output.decode('utf-8', errors='replace').strip()
            outcome = _redis_ping_outcome(reply.exit_code, output)
            if outcome is None:
                return {**result, 'status': 'failed', 'error': 'Redis PING did not return a recognized response'}
            stamp = datetime.now(timezone.utc).isoformat()
            after = call(provider.inspect_runtime, container_id=cid)
            if (after['status'] != 'completed' or after['target'] != before['target']
                    or after['data']['status'] != 'running'
                    or after['data']['started_at'] != before['data']['started_at']):
                return {**result, 'status': 'failed', 'error': 'Redis changed or stopped during PING'}
            return {**result, 'observed_at': stamp, 'retrieved_at': after['retrieved_at'],
                    'duration_seconds': time.monotonic() - start,
                    'data': {**before['data'], 'outcome': outcome},
                    'redis_ping': {'container_id': cid, 'endpoint': {'host': host, 'port': port},
                                   'exit_code': reply.exit_code, 'output': output, 'observed_at': stamp}}
        finally:
            client.api.timeout = original_timeout

    def _result(self, test_id, status, data=None, error=None):

        result = {
            "test_id": test_id,
            "status": status,
            "data": data
        }

        if error is not None:
            result["error"] = error

        return result

    def _docker(self, *, timeout=None):
        if self.docker_collector is None:
            if self.collection_orchestrator is not None:
                self.docker_collector = self.collection_orchestrator.docker_collector
            else:
                self.docker_collector = DockerCollector() if timeout is None else DockerCollector(timeout=timeout)
                self._owns_docker = True
        return self.docker_collector


    @staticmethod
    def _valid_binding(binding):
        if not isinstance(binding, dict):
            return False
        if (binding.get("provider") != "docker" or binding.get("operation") not in OPERATIONS.values()
                or not valid_container_id(binding.get("container_id"))
                or not valid_container_name(binding.get("container_name"))
                or not isinstance(binding.get("docker_endpoint"), str) or not binding["docker_endpoint"]):
            return False
        if binding["operation"] == "worker_to_redis_tcp" and not valid_probe_config(binding):
            return False
        limit = binding.get("freshness_max_seconds")
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 0 < limit <= 15:
            return False
        if not math.isfinite(limit):
            return False
        try:
            stamp = datetime.fromisoformat(binding["verified_at"])
            return stamp.tzinfo is not None and stamp.utcoffset() is not None
        except (KeyError, TypeError, ValueError):
            return False


    @staticmethod
    def _target_matches(target, identity):
        if not isinstance(target, dict):
            return False
        cid, name = target.get("container_id"), target.get("container_name")
        if cid is None and name is None:
            return False
        return ((cid is None or (valid_container_id(cid) and cid == identity.get("container_id")))
                and (name is None or (valid_container_name(name) and name == identity.get("container_name"))))


    def verify_runtime_binding(self, test, target):
        """Read-only inspect and activate one process-local research binding.

        No catalogue file is changed. Verification itself never samples a fault
        outcome or updates beliefs. The following execution performs a new inspect.
        """
        return self._verify_container_binding(test, target, 'container_process_state')

    def _verify_container_binding(self, test, target, operation, *, deadline_at=None):
        test_id = self._get_test_id(test)
        if not isinstance(test_id, str) or not test_id.strip():
            return self._result(None, "unavailable", error="Invalid test identifier")
        if not isinstance(self.catalogue, LoadedCatalogues) or not self.catalogue.research_mode:
            return self._result(test_id, "unavailable", error="Verification requires explicit loaded research catalogues")
        self._verified_definitions.pop(test_id, None)
        original = self.catalogue.test_metadata.get(test_id)
        if (OPERATIONS.get(test_id) != operation or not isinstance(original, dict)
                or not isinstance(original.get("execution"), dict)
                or not isinstance(original.get("availability"), dict)
                or original["execution"].get("logical_operation") != operation
                or original["availability"].get("simulation") is not True):
            return self._result(test_id, "unavailable", error="Unsupported catalogue operation or research availability")
        if not isinstance(target, dict) or not any(target.get(k) for k in ("container_id", "container_name")):
            return self._result(test_id, "unavailable", error="Explicit Docker target required")
        try:
            result = self._execute_docker_test(test_id, operation, target, deadline_at=deadline_at)
            if result.get("status") != "completed":
                return result
            identity = result.get("target", {})
            if not self._target_matches(target, identity):
                return self._result(test_id, "failed", error="Provider target identity mismatch")
            if operation == 'container_process_state' and result.get('data', {}).get('status') not in RUNTIME_OUTCOMES:
                return self._result(test_id, "unavailable", error="Docker state has no validated runtime outcome mapping")
            if operation == REDIS_PING_OPERATION and not _redis_ping_matches(result, identity):
                return self._result(test_id, 'failed', error='Redis PING evidence failed verification')
            binding = {"provider": "docker", "operation": operation,
                       **identity, "verified_at": result.get("observed_at"),
                       "docker_endpoint": result.get("docker_endpoint"), "freshness_max_seconds": 15}
            if not self._valid_binding(binding):
                return self._result(test_id, "failed", error="Provider returned malformed binding evidence")
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(binding["verified_at"])).total_seconds()
            if age < 0 or age > binding["freshness_max_seconds"]:
                return {**result, "status": "unavailable", "error": "Stale or future binding evidence"}
            if (result.get("source") != "docker" or result.get("error") or result.get("errors")
                    or result["data"].get("id") != identity.get("container_id")
                    or result["data"].get("name") != identity.get("container_name")
                    or result.get("target_identifier") != "docker:" + identity["container_id"]):
                return {**result, "status": "failed", "error": "Inconsistent provider binding evidence"}
            definition = deepcopy(original)
            definition["provider"] = "docker"
            definition["availability"]["live"] = True
            definition["execution"].update(binding_status="verified", live_binding=binding)
            self._verified_definitions[test_id] = definition
            return {**result, "binding": deepcopy(binding), "verification_scope": "process-local research only"}
        except Exception as error:
            return self._result(test_id, "failed", error=str(error))


    def close(self):
        if self._owns_docker and self.docker_collector is not None:
            self.docker_collector.client.close()
            self.docker_collector = None
            self._owns_docker = False


    def _execute_connectivity(self, test_id, target, config, *, deadline_at=None):
        start = time.monotonic()
        deadline = min(start + config['execution_deadline'], deadline_at) if deadline_at is not None else start + config['execution_deadline']
        try:
            # Bound initial Docker version negotiation as well as probe requests.
            provider = self._docker(timeout=min(2, config['execution_deadline']))
            result = provider.probe_worker_redis(
                container_id=target.get('container_id'), container_name=target.get('container_name'),
                **config, _deadline_at=deadline)
            return {**result, 'test_id': test_id}
        except Exception as error:
            return {**self._result(test_id, 'failed', error=str(error)),
                    'source': 'docker', 'probe_config': dict(config),
                    'duration_seconds': time.monotonic() - start}

    @staticmethod
    def _connectivity_result_matches(result, binding):
        data, payload = result.get('data'), result.get('probe_result')
        if not isinstance(data, dict) or not isinstance(payload, dict):
            return False
        endpoint = {'host': binding['redis_host'], 'port': binding['redis_port']}
        return (result.get('probe_config') == {key: binding[key] for key in CONFIG_KEYS}
                and result.get('namespace') == 'container:' + binding['container_id']
                and result.get('helper_image') == binding['helper_image']
                and result.get('helper_removed') is True
                and data.get('endpoint') == endpoint and payload.get('endpoint') == endpoint
                and payload.get('protocol') == PROTOCOL
                and payload.get('request_id') == result.get('request_id')
                and payload.get('worker_id') == binding['container_id']
                and payload.get('status') == 'completed' and not payload.get('error')
                and payload.get('outcome') == data.get('outcome')
                and data.get('outcome') in TCP_OUTCOMES
                and payload.get('observed_at') == result.get('observed_at'))

    def verify_connectivity_binding(self, test, target, *, redis_host, redis_port,
                                    connection_timeout=1.0, execution_deadline=8.0, helper_image,
                                    _deadline_at=None):
        """Verify the fixed helper operation before enabling a scoped lab binding.

        Verification is itself a real TCP probe; execution performs another probe.
        Launch, overall deadline and cleanup failures never activate the binding.
        """
        test_id = self._get_test_id(test)
        if test_id != 'worker_redis_connectivity':
            return self._result(None, 'unavailable', error='Only worker_redis_connectivity can use this verification')
        self._verified_definitions.pop(test_id, None)
        if not isinstance(self.catalogue, LoadedCatalogues) or not self.catalogue.research_mode:
            return self._result(test_id, 'unavailable', error='Explicit research catalogues required')
        original = self.catalogue.test_metadata.get(test_id)
        if (not isinstance(original, dict) or not isinstance(original.get('execution'), dict)
                or not isinstance(original.get('availability'), dict)
                or original['execution'].get('logical_operation') != 'worker_to_redis_tcp'
                or original['availability'].get('simulation') is not True):
            return self._result(test_id, 'unavailable', error='Unsupported catalogue operation or research availability')
        config = dict(redis_host=redis_host, redis_port=redis_port, connection_timeout=connection_timeout,
                      execution_deadline=execution_deadline, helper_image=helper_image)
        if (not valid_probe_config(config) or not self._target_matches(target, target)
                or any(key in target and target[key] != config[key] for key in CONFIG_KEYS)):
            return self._result(test_id, 'unavailable', error='Invalid explicit worker, Redis endpoint or probe configuration')
        result = self._execute_connectivity(test_id, target, config, deadline_at=_deadline_at)
        if result.get('status') != 'completed':
            return result
        identity = result.get('target', {})
        binding = {'provider': 'docker', 'operation': 'worker_to_redis_tcp', **identity, **config,
                   'docker_endpoint': result.get('docker_endpoint'), 'verified_at': result.get('observed_at'),
                   'freshness_max_seconds': 15}
        if (not self._valid_binding(binding) or not self._target_matches(target, binding)
                or not self._connectivity_result_matches(result, binding)
                or result.get('source') != 'docker' or result.get('error') or result.get('errors')
                or result.get('target_identifier') != 'docker:' + binding.get('container_id', '')
                or result.get('data', {}).get('id') != binding.get('container_id')
                or result.get('data', {}).get('name') != binding.get('container_name')):
            return {**result, 'status': 'failed', 'error': 'Malformed probe verification evidence'}
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(binding['verified_at'])).total_seconds()
        if not 0 <= age <= 15:
            return {**result, 'status': 'unavailable', 'error': 'Stale probe verification evidence'}
        definition = deepcopy(original)
        definition['provider'] = 'docker'
        definition['availability']['live'] = True
        definition['execution'].update(binding_status='verified', live_binding=binding)
        self._verified_definitions[test_id] = definition
        return {**result, 'binding': deepcopy(binding), 'verification_scope': 'process-local research only'}

    def check_test_capability(self, test, target, *, probe_config=None, deadline_seconds=None):
        """Pure configuration/pathway check, NOT live verification or diagnostic I/O."""
        test_id = self._get_test_id(test)
        def answer(eligible, reason):
            return {'eligible': eligible, 'reason': reason, 'verification_performed': False}
        if (not isinstance(test_id, str) or test_id not in OPERATIONS or not isinstance(self.catalogue, LoadedCatalogues)
                or not self.catalogue.research_mode):
            return answer(False, 'unsupported test or missing research catalogues')
        definition = self.catalogue.test_metadata.get(test_id)
        if (not isinstance(definition, dict) or not isinstance(definition.get('execution'), dict)
                or definition['execution'].get('logical_operation') != OPERATIONS[test_id]
                or not isinstance(definition.get('availability'), dict)
                or definition['availability'].get('simulation') is not True):
            return answer(False, 'unsupported catalogue execution configuration')
        if not self._target_matches(target, target):
            return answer(False, 'missing or invalid explicit target')
        if test_id == 'worker_redis_connectivity' and not valid_probe_config(probe_config):
            return answer(False, 'missing or invalid worker endpoint/helper/budgets')
        if test_id == 'worker_redis_connectivity' and any(
                key in target and target[key] != probe_config[key] for key in CONFIG_KEYS):
            return answer(False, 'explicit target conflicts with configured probe endpoint/budgets')
        if (isinstance(deadline_seconds, bool) or not isinstance(deadline_seconds, (int, float))
                or not math.isfinite(deadline_seconds) or deadline_seconds <= 0):
            return answer(False, 'no valid execution deadline')
        if test_id == 'worker_redis_connectivity' and deadline_seconds < probe_config['execution_deadline']:
            return answer(False, 'insufficient deadline for configured worker probe')
        return answer(True, 'configured pathway; live verification deferred until selection')

    def execute_investigation_test(self, test, target, *, probe_config=None, deadline_seconds):
        """One selected diagnostic action. Verification evidence IS its result.

        Never follow verification with execute_test(): that would repeat the action.
        Existing standalone verification/execution APIs remain unchanged.
        """
        test_id = self._get_test_id(test)
        capability = self.check_test_capability(test, target, probe_config=probe_config,
                                                deadline_seconds=deadline_seconds)
        if not capability['eligible']:
            return {**self._result(test_id, 'unavailable', error=capability['reason']),
                    'diagnostic_actions': 0, 'action_phase': 'configuration_rejected'}
        start = time.monotonic()
        deadline_at = start + deadline_seconds
        provider = None
        previous_timeout = None
        try:
            provider = self._docker(timeout=min(2, deadline_seconds))
            previous_timeout = provider.client.api.timeout
            remaining = deadline_at - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Diagnostic execution deadline exhausted before verification')
            provider.client.api.timeout = remaining
            operation = OPERATIONS[test_id]
            if operation == 'worker_to_redis_tcp':
                result = self.verify_connectivity_binding(test, target, **probe_config,
                                                          _deadline_at=deadline_at)
            elif operation == REDIS_PING_OPERATION:
                result = self._verify_container_binding(test, target, operation, deadline_at=deadline_at)
            else:
                result = self.verify_runtime_binding(test, target)
            if time.monotonic() > deadline_at:
                self._verified_definitions.pop(test_id, None)
                result = {**result, 'status': 'failed', 'error': 'Selected diagnostic exceeded its execution deadline'}
            return {**result, 'diagnostic_actions': 1, 'action_phase': 'binding_verification_with_evidence',
                    'evidence_from_verification': True, 'action_duration_seconds': time.monotonic() - start}
        except Exception as error:
            self._verified_definitions.pop(test_id, None)
            return {**self._result(test_id, 'failed', error=str(error)), 'diagnostic_actions': 1,
                    'action_phase': 'verification_failed', 'action_duration_seconds': time.monotonic() - start}
        finally:
            if provider is not None and previous_timeout is not None:
                provider.client.api.timeout = previous_timeout


def finite_nonnegative(value):
    try:
        return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


class DiagnosticAdapter:
    """
    Converts raw CollectorManager results into normalized Observations.

    It does not execute tests or update Bayesian beliefs.
    """

    def __init__(self, outcome_mappings=None, *, freshness_max_seconds=15):
        self.outcome_mappings = {
            test_id: {'type': 'field', 'field': 'status', 'values': RUNTIME_OUTCOMES}
            for test_id in ('redis_runtime_state', 'worker_runtime_state')
        }
        for test_id, outcomes in (('redis_service_health', ('healthy', 'unreachable', 'degraded')),
                                  ('worker_redis_connectivity', TCP_OUTCOMES)):
            self.outcome_mappings[test_id] = {'type': 'field', 'field': 'outcome',
                                              'values': {outcome: outcome for outcome in outcomes}}
        if outcome_mappings is not None:
            self.outcome_mappings.update(outcome_mappings)
        if not finite_nonnegative(freshness_max_seconds) or freshness_max_seconds == 0:
            raise ValueError("A positive finite freshness limit is required")
        self.freshness_max_seconds = freshness_max_seconds

    def adapt(self, test, execution_result, target):
        """Backwards-compatible Observation return; use adapt_with_metadata for audit context."""
        return self.adapt_with_metadata(test, execution_result, target).observation

    # --------------------------------------------------
    # OUTCOME RESOLUTION
    # --------------------------------------------------

    def _resolve_outcome(self, test_id, raw_data):

        mapping = self.outcome_mappings.get(test_id)

        if not isinstance(mapping, dict):
            return None

        mapping_type = mapping.get("type", "field")

        if mapping_type == "field":
            return self._resolve_field(raw_data, mapping)

        if mapping_type == "restart_activity":
            return self._resolve_restart_activity(raw_data, mapping)

        if mapping_type == "worker_error_signature":
            return self._resolve_worker_errors(raw_data, mapping)

        return None

    # --------------------------------------------------
    # SIMPLE FIELD MAPPING
    # --------------------------------------------------

    def _resolve_field(self, raw_data, mapping):

        field = mapping.get("field")
        values = mapping.get("values", {})

        if not isinstance(field, str) or not isinstance(values, dict):
            return None

        raw_value = self._get_nested_value(raw_data, field)

        if raw_value is None:
            return None

        return values.get(str(raw_value))

    # --------------------------------------------------
    # DOCKER RESTART ACTIVITY
    # --------------------------------------------------

    def _resolve_restart_activity(self, raw_data, mapping):

        count_field = mapping.get("count_field", "restart_count")
        repeated_threshold = mapping.get("repeated_threshold", 2)

        if (
            not isinstance(repeated_threshold, int)
            or isinstance(repeated_threshold, bool)
            or repeated_threshold < 2
        ):
            return None

        count = self._get_nested_value(raw_data, count_field)

        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or count < 0
        ):
            return None

        if count == 0:
            return "none"

        if count >= repeated_threshold:
            return "repeated"

        return "recent"

    # --------------------------------------------------
    # DOCKER WORKER LOGS
    # --------------------------------------------------

    def _resolve_worker_errors(self, raw_data, mapping):

        signatures_field = mapping.get(
            "signatures_field",
            "error_signatures"
        )

        signatures = self._get_nested_value(
            raw_data,
            signatures_field
        )

        if not isinstance(signatures, dict):
            return None

        categories = {
            "redis_error": signatures.get("redis_error_count"),
            "postgres_error": signatures.get("postgres_error_count"),
            "other_error": signatures.get("other_error_count")
        }

        # Validate counters
        for count in categories.values():
            if (
                not isinstance(count, int)
                or isinstance(count, bool)
                or count < 0
            ):
                return None

        detected = [
            category
            for category, count in categories.items()
            if count > 0
        ]

        if not detected:
            return "none"

        # Avoid choosing arbitrarily if several categories are present.
        if len(detected) > 1:
            return None

        return detected[0]

    # --------------------------------------------------
    # GENERIC HELPERS
    # --------------------------------------------------

    def _get_nested_value(self, data, path):

        if not isinstance(path, str):
            return None

        value = data

        for key in path.split("."):
            if not isinstance(value, dict):
                return None

            value = value.get(key)

            if value is None:
                return None

        return value

    def _get_target_identifier(self, target):
        if not isinstance(target, dict) or not valid_container_id(target.get("container_id")):
            raise ValueError("Canonical full container identity required")
        return "docker:" + target["container_id"]

    def _build_observation(
        self,
        test_id,
        target_id,
        status,
        execution_result,
        outcome=None,
        *,
        timestamp=None
    ):

        if timestamp is None or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("An explicit aware evidence or processing timestamp is required")
        duration = execution_result.get("duration_seconds", 0.0)
        energy = execution_result.get("measured_energy_joules")

        return Observation(
            test_identifier=test_id,
            target_identifier=target_id,
            execution_status=status,
            observed_outcome=outcome,
            duration_seconds=duration,
            measured_energy_joules=energy,
            timestamp=timestamp
        )

    def adapt_with_metadata(self, test, execution_result, target, *, retrieved_at=None):
        if not isinstance(test, DiagnosticTest):
            raise TypeError("test must be a DiagnosticTest")
        if not isinstance(execution_result, dict):
            raise TypeError("execution_result must be a dictionary")
        if not isinstance(target, dict) or not any(target.get(k) for k in ("container_id", "container_name")):
            raise ValueError("An explicit target identity is required")
        if ((target.get("container_id") is not None and not valid_container_id(target["container_id"]))
                or (target.get("container_name") is not None and not valid_container_name(target["container_name"]))):
            raise ValueError("Ambiguous or malformed target identity")
        now = retrieved_at if retrieved_at is not None else datetime.now(timezone.utc)
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("retrieved_at must be timezone-aware")
        target_id = ("docker:" + target["container_id"] if target.get("container_id")
                     else "docker-name:" + target["container_name"])
        meta = {"execution_result": deepcopy(execution_result), "source": execution_result.get("source"),
                "retrieved_at": now.isoformat(), "measurement_timestamp": execution_result.get("observed_at"),
                "observation_timestamp_role": "processing_attempt", "identity_verified": False}

        def finish(status, reason, outcome=None, stamp=None):
            meta["reason"] = reason
            duration = execution_result.get("duration_seconds", 0.0)
            energy = execution_result.get("measured_energy_joules")
            if not finite_nonnegative(duration):
                duration = 0.0
            if energy is not None and not finite_nonnegative(energy):
                energy = None
            measurements = {"duration_seconds": duration, "measured_energy_joules": energy}
            obs = self._build_observation(test.identifier, target_id, status, measurements, outcome,
                                          timestamp=stamp if stamp is not None else now)
            return Evidence(obs, meta)

        if execution_result.get("test_id") != test.identifier:
            return finish(ExecutionStatus.FAILED, "execution_test_identifier_mismatch")
        status = execution_result.get("status")
        if status in (ExecutionStatus.FAILED, ExecutionStatus.UNAVAILABLE):
            return finish(ExecutionStatus(status), "provider_execution_unsuccessful")
        if status != ExecutionStatus.COMPLETED:
            return finish(ExecutionStatus.UNAVAILABLE, "unsupported_execution_status")
        if execution_result.get("error") or execution_result.get("errors"):
            return finish(ExecutionStatus.FAILED, "completed_result_contains_errors")
        if execution_result.get("source") != "docker":
            return finish(ExecutionStatus.FAILED, "unexpected_provider")
        identity = execution_result.get("target")
        raw_data = execution_result.get("data")
        if not isinstance(identity, dict) or not isinstance(raw_data, dict):
            return finish(ExecutionStatus.FAILED, "missing_provider_identity_or_data")
        cid, name = identity.get("container_id"), identity.get("container_name")
        if (not valid_container_id(cid) or not valid_container_name(name)
                or (target.get("container_id") is not None and target["container_id"] != cid)
                or (target.get("container_name") is not None and target["container_name"] != name)
                or raw_data.get("id") != cid or raw_data.get("name") != name
                or execution_result.get("target_identifier") != "docker:" + cid):
            return finish(ExecutionStatus.FAILED, "execution_target_identifier_mismatch")
        target_id = self._get_target_identifier(identity)
        meta["identity_verified"] = True
        binding = execution_result.get("binding")
        if (not CollectorManager._valid_binding(binding)
                or binding["container_id"] != cid or binding["container_name"] != name
                or execution_result.get("docker_endpoint") != binding["docker_endpoint"]):
            return finish(ExecutionStatus.FAILED, "missing_or_mismatched_verified_binding")
        expected_operation = OPERATIONS.get(test.identifier)
        if binding["operation"] != expected_operation:
            return finish(ExecutionStatus.FAILED, "test_binding_operation_mismatch")
        if expected_operation == REDIS_PING_OPERATION and not _redis_ping_matches(execution_result, identity):
            return finish(ExecutionStatus.FAILED, 'redis_ping_provenance_mismatch')
        if test.identifier == "worker_redis_connectivity":
            if not CollectorManager._connectivity_result_matches(execution_result, binding):
                return finish(ExecutionStatus.FAILED, "probe_endpoint_or_namespace_mismatch")
            if any(key in target and target[key] != binding[key]
                   for key in CONFIG_KEYS):
                return finish(ExecutionStatus.FAILED, "requested_probe_configuration_mismatch")
        try:
            stamp = datetime.fromisoformat(execution_result["observed_at"])
            provider_retrieved = datetime.fromisoformat(execution_result["retrieved_at"])
            verified = datetime.fromisoformat(binding["verified_at"])
            if any(s.tzinfo is None or s.utcoffset() is None for s in (stamp, provider_retrieved, verified)):
                raise ValueError("naive timestamp")
        except (KeyError, TypeError, ValueError):
            return finish(ExecutionStatus.UNAVAILABLE, "missing_or_invalid_evidence_timestamp")
        age = (now - stamp).total_seconds()
        binding_age = (now - verified).total_seconds()
        if (age < 0 or age > self.freshness_max_seconds
                or binding_age < 0 or binding_age > binding["freshness_max_seconds"]
                or not verified <= stamp <= provider_retrieved <= now):
            return finish(ExecutionStatus.UNAVAILABLE, "stale_or_inconsistent_evidence_timestamps")
        if (not finite_nonnegative(execution_result.get("duration_seconds"))
                or (execution_result.get("measured_energy_joules") is not None
                    and not finite_nonnegative(execution_result["measured_energy_joules"]))):
            return finish(ExecutionStatus.FAILED, "invalid_execution_measurements")
        outcome = self._resolve_outcome(test.identifier, raw_data)
        if outcome not in test.outcomes:
            return finish(ExecutionStatus.UNAVAILABLE, "unsupported_or_missing_outcome")
        meta["observation_timestamp_role"] = "measurement_sample"
        return finish(ExecutionStatus.COMPLETED, "validated_runtime_observation", outcome, stamp)



@dataclass(frozen=True)
class LiveInvestigationConfig:
    redis_target: dict | None = None
    worker_target: dict | None = None
    probe_config: dict | None = None
    maximum_duration_seconds: float = 30.0
    runtime_deadline_seconds: float = 3.0
    test_ids: tuple[str, ...] = tuple(OPERATIONS)
    probe_context: ProbeContext | None = None

    def __post_init__(self):
        for name in ('maximum_duration_seconds', 'runtime_deadline_seconds'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f'{name} must be numeric')
            validate_cost(value, name)
        if not .1 <= self.runtime_deadline_seconds <= 10:
            raise ValueError('Runtime diagnostic deadline must be between .1 and 10 seconds')
        extended = [test_id for test_id in self.test_ids if test_id in EXTENDED_PROBES]
        if extended and not isinstance(self.probe_context, ProbeContext):
            raise ValueError('Extended probes require a ProbeContext')
        unknown = [test_id for test_id in self.test_ids if test_id not in OPERATIONS and test_id not in EXTENDED_PROBES]
        if unknown:
            raise ValueError(f'Unsupported live tests: {unknown}')


def build_investigation_config(redis_target, worker_target, *, redis_host=None, redis_port=6379,
                               helper_image=None, runtime_only=False, connection_timeout=1.0,
                               probe_deadline=8.0, maximum_duration_seconds=30.0,
                               runtime_deadline_seconds=3.0,
                               probe_context: ProbeContext | None = None) -> LiveInvestigationConfig:
    """Bind the original four probes and, given a ProbeContext, every extended probe it can serve."""
    probe = None
    if not runtime_only:
        probe = dict(redis_host=redis_host, redis_port=redis_port, helper_image=helper_image,
                     connection_timeout=connection_timeout, execution_deadline=probe_deadline)
    test_ids = ('redis_runtime_state', 'worker_redis_connectivity') if runtime_only else tuple(OPERATIONS)
    if probe_context is not None:
        test_ids += tuple(test_id for test_id, spec in EXTENDED_PROBES.items()
                          if spec.service in probe_context.containers)
    return LiveInvestigationConfig(redis_target, worker_target, probe, maximum_duration_seconds,
                                   runtime_deadline_seconds, test_ids, probe_context)


class VotingAppDiagnostics:
    """Bind the research catalogue to explicitly supplied Docker targets."""

    def __init__(self, manager: CollectorManager, config: LiveInvestigationConfig,
                 energy_measure: EnergyMeasure | None = None):
        self.manager = manager
        self.energy_measure = energy_measure
        self.probe_config = config.probe_config
        self.normalizer = DiagnosticAdapter()
        self.context = config.probe_context
        targets = {
            'redis_runtime_state': config.redis_target,
            'worker_runtime_state': config.worker_target,
            'redis_service_health': config.redis_target,
            'worker_redis_connectivity': config.worker_target,
        }
        self.timeouts = {
            'redis_runtime_state': config.runtime_deadline_seconds,
            'worker_runtime_state': config.runtime_deadline_seconds,
            'redis_service_health': 5.0,
            'worker_redis_connectivity': (
                self.probe_config['execution_deadline'] if valid_probe_config(self.probe_config) else 1.0
            ),
        }
        for test_id, spec in EXTENDED_PROBES.items():
            if self.context is not None and spec.service in self.context.containers:
                targets[test_id] = {'container_id': self.context.containers[spec.service]}
                self.timeouts[test_id] = (max(spec.timeout, self.context.probe_deadline)
                                          if spec.kind == 'tcp' else spec.timeout)
        self.targets = {test_id: targets[test_id] for test_id in config.test_ids}

    def _binding(self, test: DiagnosticTest) -> CandidateBinding:
        target = self.targets[test.identifier]
        if not isinstance(target, dict):
            target = {}
        reference = ('docker:' + str(target['container_id']) if target.get('container_id')
                     else 'docker-name:' + str(target.get('container_name', 'unresolved')))
        group = self.manager.catalogue.test_metadata.get(test.identifier, {}).get('evidence_group')
        return CandidateBinding(test, reference, group if isinstance(group, str) else None,
                                self.timeouts[test.identifier], freshness_seconds=15.0)

    def check_capability(self, binding: CandidateBinding) -> Capability:
        test = self.manager.catalogue.tests.get(binding.test.identifier)
        if test is None or test.identifier not in self.targets or binding != self._binding(test):
            return Capability(False, 'binding does not match the configured Voting App candidate')
        if test.identifier in EXTENDED_PROBES:
            return self._extended_capability(test.identifier, binding.timeout_seconds)
        check = self.manager.check_test_capability(
            binding.test, self.targets[binding.test.identifier], probe_config=self.probe_config,
            deadline_seconds=binding.timeout_seconds,
        )
        return Capability(check['eligible'], check['reason'])

    def _normalize(self, binding: CandidateBinding, raw) -> Evidence:
        try:
            evidence = self.normalizer.adapt_with_metadata(binding.test, raw, self.targets[binding.test.identifier])
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            observation = Observation(binding.test.identifier, binding.target_reference, ExecutionStatus.FAILED)
            return Evidence(observation, {'reason': str(error), 'execution_result': raw,
                                          'observation_timestamp_role': 'processing_attempt'})
        observation = evidence.observation
        metadata = dict(evidence.metadata, action_phase=raw.get('action_phase'), action_status=raw.get('status'))
        measurement = None
        if observation.execution_status == ExecutionStatus.COMPLETED:
            measurement = (raw['source'], observation.target_identifier,
                           observation.timestamp.astimezone(timezone.utc).isoformat())
        return Evidence(observation, metadata, measurement, binding.target_reference)

    def _extended_capability(self, test_id: str, deadline_seconds) -> Capability:
        """Configuration-only check for an extended probe; performs no provider I/O."""
        spec, context = EXTENDED_PROBES[test_id], self.context
        if (isinstance(deadline_seconds, bool) or not isinstance(deadline_seconds, (int, float))
                or not math.isfinite(deadline_seconds) or deadline_seconds <= 0):
            return Capability(False, 'no valid execution deadline')
        if spec.kind == 'tcp' and (not context.helper_image or spec.destination not in context.endpoints):
            return Capability(False, f'missing TCP helper image or {spec.destination} endpoint')
        if test_id == 'worker_network_attachment' and not {'redis-tier', 'db-tier'} <= set(context.networks):
            return Capability(False, 'missing owned network identities')
        if test_id == 'worker_redis_endpoint' and 'redis' not in context.endpoints:
            return Capability(False, 'missing owned redis endpoint')
        return Capability(True, 'configured extended probe; executes once when selected')

    def _normalize_extended(self, binding: CandidateBinding, raw) -> Evidence:
        """Validate an extended probe record: identity, freshness and outcome vocabulary."""
        test = binding.test
        expected = self.targets.get(test.identifier, {}).get('container_id')
        meta = {'execution_result': deepcopy(raw), 'source': raw.get('source') if isinstance(raw, dict) else None,
                'retrieved_at': datetime.now(timezone.utc).isoformat(), 'identity_verified': False,
                'observation_timestamp_role': 'processing_attempt',
                'action_phase': 'extended_probe', 'action_status': raw.get('status') if isinstance(raw, dict) else None}

        def unsuccessful(status, reason):
            observation = Observation(test.identifier, binding.target_reference, status)
            return Evidence(observation, {**meta, 'reason': reason})

        if not isinstance(raw, dict) or raw.get('test_id') != test.identifier:
            return unsuccessful(ExecutionStatus.FAILED, 'execution_test_identifier_mismatch')
        if raw.get('status') in (ExecutionStatus.FAILED, ExecutionStatus.UNAVAILABLE):
            return unsuccessful(ExecutionStatus(raw['status']), raw.get('error') or 'provider_execution_unsuccessful')
        if raw.get('status') != ExecutionStatus.COMPLETED or raw.get('error'):
            return unsuccessful(ExecutionStatus.FAILED, 'unsupported_execution_status')
        target = raw.get('target') or {}
        if target.get('container_id') != expected or raw.get('target_identifier') != 'docker:' + str(expected):
            return unsuccessful(ExecutionStatus.FAILED, 'execution_target_identifier_mismatch')
        outcome = (raw.get('data') or {}).get('outcome')
        if outcome not in test.outcomes:
            return unsuccessful(ExecutionStatus.UNAVAILABLE, 'unsupported_or_missing_outcome')
        try:
            stamp = datetime.fromisoformat(raw['observed_at'])
            if stamp.utcoffset() is None:
                raise ValueError('naive timestamp')
        except (KeyError, TypeError, ValueError):
            return unsuccessful(ExecutionStatus.UNAVAILABLE, 'missing_or_invalid_evidence_timestamp')
        duration = raw.get('duration_seconds', 0.0)
        if not finite_nonnegative(duration):
            return unsuccessful(ExecutionStatus.FAILED, 'invalid_execution_measurements')
        meta.update(identity_verified=True, measurement_timestamp=raw['observed_at'],
                    observation_timestamp_role='measurement_sample', reason='validated_extended_observation')
        observation = Observation(test.identifier, raw['target_identifier'], ExecutionStatus.COMPLETED, outcome,
                                  duration_seconds=duration, timestamp=stamp)
        measurement = (str(raw['source']), test.identifier, raw['target_identifier'], raw['observed_at'])
        return Evidence(observation, meta, measurement, binding.target_reference)

    def execute(self, binding: CandidateBinding, *, deadline_seconds: float) -> Evidence:
        """Acquire once; optional energy telemetry wraps the acquisition and never repeats it."""
        test_id = binding.test.identifier
        report_progress(phase='probe_started', test_id=test_id)
        try:
            if self.energy_measure is None:
                evidence = self._acquire(binding, deadline_seconds=deadline_seconds)
            else:
                evidence, joules, method = self.energy_measure(
                    test_id, lambda: self._acquire(binding, deadline_seconds=deadline_seconds))
                observation = evidence.observation
                if joules is not None and math.isfinite(joules) and joules >= 0:
                    observation = replace(observation, measured_energy_joules=joules)
                else:
                    method = 'not_measured'
                evidence = replace(evidence, observation=observation,
                                   metadata={**evidence.metadata, 'energy_method': method})
        except Exception:
            report_progress(phase='probe_failed', test_id=test_id)
            raise
        observation = getattr(evidence, 'observation', None)
        if observation is not None:
            report_progress(phase='probe_finished', test_id=test_id,
                            status=getattr(observation.execution_status, 'value', 'unknown'),
                            outcome=observation.observed_outcome)
        return evidence

    def _acquire(self, binding: CandidateBinding, *, deadline_seconds: float) -> Evidence:
        capability = self.check_capability(binding)
        if not capability.eligible:
            observation = Observation(binding.test.identifier, binding.target_reference, ExecutionStatus.UNAVAILABLE)
            return Evidence(observation, {'reason': capability.reason})
        if binding.test.identifier in EXTENDED_PROBES:
            deadline_at = time.monotonic() + deadline_seconds
            try:
                raw = execute_probe(binding.test.identifier, self.manager._docker(timeout=min(2, deadline_seconds)),
                                    self.context, deadline_at)
            except Exception as error:  # noqa: BLE001 - acquisition failure, not evidence
                raw = {'test_id': binding.test.identifier, 'status': 'failed', 'error': str(error)}
            return self._normalize_extended(binding, raw)
        try:
            raw = self.manager.execute_investigation_test(
                binding.test, self.targets[binding.test.identifier],
                probe_config=self.probe_config, deadline_seconds=deadline_seconds,
            )
        except Exception as error:
            raw = {'test_id': binding.test.identifier, 'status': 'failed', 'error': str(error)}
        return self._normalize(binding, raw)

    def _revalidate(self, binding: CandidateBinding, supplied: Evidence) -> Evidence:
        normalized = self._normalize(binding, supplied.metadata.get('execution_result'))
        old, new = supplied.observation, normalized.observation
        identity = ('test_identifier', 'target_identifier', 'execution_status', 'observed_outcome', 'timestamp')
        if any(getattr(old, field) != getattr(new, field) for field in identity):
            observation = replace(new, execution_status=ExecutionStatus.FAILED, observed_outcome=None)
            return Evidence(observation, dict(normalized.metadata,
                            reason='initial observation differs from revalidated raw evidence'))
        return normalized

    def build_request(self, maximum_duration_seconds: float,
                      initial_evidence: Sequence[Evidence],
                      initial_beliefs: Mapping[str, float] | None = None,
                      excluded_tests: Sequence[str] = (),
                      excluded_groups: Sequence[str] = ()) -> InvestigationRequest:
        catalogue = self.manager.catalogue
        bindings = {tid: self._binding(catalogue.tests[tid]) for tid in self.targets if tid in catalogue.tests}
        revalidated = []
        for evidence in initial_evidence:
            binding = (bindings.get(evidence.observation.test_identifier)
                       if isinstance(evidence, Evidence) and isinstance(evidence.observation, Observation)
                       and isinstance(evidence.observation.test_identifier, str)
                       and isinstance(evidence.metadata, dict) else None)
            if binding is not None and binding.test.identifier in EXTENDED_PROBES:
                revalidated.append(self._normalize_extended(binding, evidence.metadata.get('execution_result')))
            else:
                revalidated.append(self._revalidate(binding, evidence) if binding else evidence)
        # Every round of one diagnosis re-opens the open world at the catalogue prior.
        return InvestigationRequest(initial_beliefs or catalogue.initial_prior, tuple(bindings.values()),
                                    maximum_duration_seconds, tuple(revalidated),
                                    tuple(excluded_tests), tuple(excluded_groups),
                                    open_world_prior=dict(catalogue.initial_prior))


def run_voting_app_investigation(catalogues: LoadedCatalogues, manager: CollectorManager,
                                 configuration: LiveInvestigationConfig,
                                 policy: DiagnosticPolicy | None = None,
                                 stopping: StoppingConfig | None = None,
                                 initial_evidence: Sequence[Evidence] = (),
                                 energy_measure: EnergyMeasure | None = None,
                                 initial_beliefs: Mapping[str, float] | None = None,
                                 excluded_tests: Sequence[str] = (),
                                 excluded_groups: Sequence[str] = ()) -> LiveInvestigationResult:
    """Adapt the Voting App model, targets and prior raw records to Core V1."""
    if not isinstance(catalogues, LoadedCatalogues) or not catalogues.research_mode:
        raise ValueError('Live investigations require explicit research catalogues')
    if manager.catalogue is not catalogues:
        raise ValueError('Manager must use the same loaded catalogue instance')
    if not isinstance(configuration, LiveInvestigationConfig):
        raise TypeError('configuration must be LiveInvestigationConfig')
    adapter = VotingAppDiagnostics(manager, configuration, energy_measure)
    request = adapter.build_request(configuration.maximum_duration_seconds, initial_evidence,
                                    initial_beliefs, excluded_tests, excluded_groups)
    stopping = stopping or StoppingConfig()
    if stopping.unknown_hypotheses is None:
        stopping = replace(stopping, unknown_hypotheses=VOTING_APP_UNKNOWN_HYPOTHESES)
    result = run_live_investigation(request, adapter, policy, stopping)
    result.trace[0]['mode'] = ('research prototype: probabilities as stated in model.status; '
                               'planner costs are estimates')
    for event in result.trace:
        if event['event'] == 'selected':
            event['target'] = adapter.targets[event['test_id']]
    return result
