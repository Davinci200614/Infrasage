# InfraSage code truth audit

Scope is `backend/`, `scripts/` (including the two archived Python CLIs), `lab/`, `infrasage.sh`, and `tests/`. For the packaging question I also checked root config-file existence, the dependency declaration, and the installed pytest launchers. No files under `docs/` were opened. This audit uses source inspection and pytest collection with bytecode and pytest caching disabled. Docker, Netdata, and lab actions were not executed. “Uncalled” means no evidenced caller in this scope. A directly executable CLI may have no source caller. `path:1` on a zero-byte file is a navigation anchor, verified by checking the file's length.

## Findings

- **The public runtime is a Voting App CLI.** The shell dispatches to the Voting App scripts. The investigation's live allowlist has exactly two test IDs, Redis runtime state and worker-to-Redis connectivity. Netdata is independently callable through a snapshot path and a demo. Arbitrary catalogue-driven live provider dispatch **NOT IMPLEMENTED** on this route. [infrasage.sh:39](/home/davinci/infrasage/infrasage.sh:39), [infrasage.sh:47](/home/davinci/infrasage/infrasage.sh:47), [backend/core/orchestrator.py:167](/home/davinci/infrasage/backend/core/orchestrator.py:167), [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103), [backend/core/collector_manager.py:510](/home/davinci/infrasage/backend/core/collector_manager.py:510), [backend/core/collection_orchestrator.py:35](/home/davinci/infrasage/backend/core/collection_orchestrator.py:35), [scripts/demo_real_observation.py:35](/home/davinci/infrasage/scripts/demo_real_observation.py:35).
- **Bayesian math and scoring are independent of the Voting App.** They operate on supplied models and outcomes. Domain choices enter through catalogue content, the simulation fixture, the live test allowlist and target routing, and a fixed unknown-hypothesis name in stopping. [backend/diagnosis/bayesian.py:14](/home/davinci/infrasage/backend/diagnosis/bayesian.py:14), [backend/optimization/planner.py:23](/home/davinci/infrasage/backend/optimization/planner.py:23), [backend/diagnosis/catalogues/tests.yaml:8](/home/davinci/infrasage/backend/diagnosis/catalogues/tests.yaml:8), [backend/diagnosis/example.py:5](/home/davinci/infrasage/backend/diagnosis/example.py:5), [backend/core/orchestrator.py:38](/home/davinci/infrasage/backend/core/orchestrator.py:38), [backend/core/orchestrator.py:167](/home/davinci/infrasage/backend/core/orchestrator.py:167), [backend/core/orchestrator.py:189](/home/davinci/infrasage/backend/core/orchestrator.py:189).
- **Verification is the selected action on the live path.** The standalone Redis and worker demos verify and then execute again. The live manager explicitly returns the verification evidence as its one action and the live loop accounts for that result. [scripts/demo_live_diagnostic.py:32](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:32), [scripts/demo_live_diagnostic.py:37](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:37), [scripts/archive/demo_worker_redis_connectivity.py:36](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:36), [scripts/archive/demo_worker_redis_connectivity.py:40](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:40), [backend/core/collector_manager.py:537](/home/davinci/infrasage/backend/core/collector_manager.py:537), [backend/core/collector_manager.py:568](/home/davinci/infrasage/backend/core/collector_manager.py:568), [backend/core/orchestrator.py:363](/home/davinci/infrasage/backend/core/orchestrator.py:363), [backend/core/orchestrator.py:372](/home/davinci/infrasage/backend/core/orchestrator.py:372).
- **Application/API entry, probability estimator, energy meter, and twin manager are NOT IMPLEMENTED** in their zero-byte modules. Cost inputs on the live path are estimates and the loop reports accounted totals. [backend/main.py:1](/home/davinci/infrasage/backend/main.py:1), [backend/api/routes.py:1](/home/davinci/infrasage/backend/api/routes.py:1), [backend/diagnosis/probability_estimator.py:1](/home/davinci/infrasage/backend/diagnosis/probability_estimator.py:1), [backend/energy/meter.py:1](/home/davinci/infrasage/backend/energy/meter.py:1), [backend/twin/manager.py:1](/home/davinci/infrasage/backend/twin/manager.py:1), [backend/core/orchestrator.py:342](/home/davinci/infrasage/backend/core/orchestrator.py:342), [backend/core/orchestrator.py:375](/home/davinci/infrasage/backend/core/orchestrator.py:375).

## 1. Module-by-module inventory

All 42 Python source files under the three requested inventory roots are listed. Public symbols are declaration names without a leading underscore, including public class methods. For source evidence, I used `rg --files`, Python AST line numbers, and `rg -n -w -F` for symbol references. Reference links are examples of imports, calls, or dispatch sites, while the module descriptions distinguish executable paths. For ambiguous names such as `main` and `collect`, the listed evidence comes from the actual launcher or receiver.

### `backend/__init__.py`

[backend/__init__.py:1](/home/davinci/infrasage/backend/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/api/__init__.py`

[backend/api/__init__.py:1](/home/davinci/infrasage/backend/api/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/api/routes.py`

[backend/api/routes.py:1](/home/davinci/infrasage/backend/api/routes.py:1) · API routes **NOT IMPLEMENTED**. No public declarations or dependencies.

### `backend/collectors/__init__.py`

[backend/collectors/__init__.py:1](/home/davinci/infrasage/backend/collectors/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/collectors/base.py`

Abstract collector contract. Subclass declarations and actual dispatch are visible at [backend/collectors/docker.py:18](/home/davinci/infrasage/backend/collectors/docker.py:18), [backend/collectors/netdata.py:7](/home/davinci/infrasage/backend/collectors/netdata.py:7), [backend/collectors/docker_logs.py:7](/home/davinci/infrasage/backend/collectors/docker_logs.py:7), [backend/collectors/docker_events.py:10](/home/davinci/infrasage/backend/collectors/docker_events.py:10) and [backend/core/collection_orchestrator.py:92](/home/davinci/infrasage/backend/core/collection_orchestrator.py:92). Standard-library ABC at [backend/collectors/base.py:1](/home/davinci/infrasage/backend/collectors/base.py:1).

- `BaseCollector` · [backend/collectors/base.py:4](/home/davinci/infrasage/backend/collectors/base.py:4). Reference evidence at [backend/collectors/docker.py:15](/home/davinci/infrasage/backend/collectors/docker.py:15), [backend/collectors/docker_events.py:7](/home/davinci/infrasage/backend/collectors/docker_events.py:7), [backend/collectors/docker_logs.py:4](/home/davinci/infrasage/backend/collectors/docker_logs.py:4).
- `BaseCollector.collect` · [backend/collectors/base.py:10](/home/davinci/infrasage/backend/collectors/base.py:10). Contract/dispatch evidence at [backend/core/collection_orchestrator.py:92](/home/davinci/infrasage/backend/core/collection_orchestrator.py:92).

### `backend/collectors/docker.py`

Docker SDK via [backend/collectors/docker.py:21](/home/davinci/infrasage/backend/collectors/docker.py:21). The live manager reaches targeted inspect and TCP delegation at [backend/core/collector_manager.py:191](/home/davinci/infrasage/backend/core/collector_manager.py:191) and [backend/core/collector_manager.py:430](/home/davinci/infrasage/backend/core/collector_manager.py:430). Full container enumeration and stats belong to the snapshot route at [backend/collectors/docker.py:24](/home/davinci/infrasage/backend/collectors/docker.py:24), [backend/collectors/docker.py:54](/home/davinci/infrasage/backend/collectors/docker.py:54) and [backend/core/collection_orchestrator.py:42](/home/davinci/infrasage/backend/core/collection_orchestrator.py:42).

- `valid_container_id` · [backend/collectors/docker.py:6](/home/davinci/infrasage/backend/collectors/docker.py:6). Reference evidence at [backend/core/collector_manager.py:335](/home/davinci/infrasage/backend/core/collector_manager.py:335), [backend/core/collector_manager.py:360](/home/davinci/infrasage/backend/core/collector_manager.py:360), [backend/core/diagnostic_adapter.py:189](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:189).
- `valid_container_name` · [backend/collectors/docker.py:10](/home/davinci/infrasage/backend/collectors/docker.py:10). Reference evidence at [backend/core/collector_manager.py:336](/home/davinci/infrasage/backend/core/collector_manager.py:336), [backend/core/collector_manager.py:361](/home/davinci/infrasage/backend/core/collector_manager.py:361), [backend/core/diagnostic_adapter.py:227](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:227).
- `DockerCollector` · [backend/collectors/docker.py:18](/home/davinci/infrasage/backend/collectors/docker.py:18). Reference evidence at [backend/core/collection_orchestrator.py:19](/home/davinci/infrasage/backend/core/collection_orchestrator.py:19), [backend/core/collector_manager.py:325](/home/davinci/infrasage/backend/core/collector_manager.py:325), [backend/core/collection_orchestrator.py:3](/home/davinci/infrasage/backend/core/collection_orchestrator.py:3).
- `DockerCollector.collect` · [backend/collectors/docker.py:23](/home/davinci/infrasage/backend/collectors/docker.py:23). Contract/dispatch evidence at [backend/core/collection_orchestrator.py:42](/home/davinci/infrasage/backend/core/collection_orchestrator.py:42).
- `DockerCollector.calculate_cpu_percent` · [backend/collectors/docker.py:86](/home/davinci/infrasage/backend/collectors/docker.py:86). Reference evidence at [backend/collectors/docker.py:56](/home/davinci/infrasage/backend/collectors/docker.py:56).
- `DockerCollector.inspect_runtime` · [backend/collectors/docker.py:107](/home/davinci/infrasage/backend/collectors/docker.py:107). Reference evidence at [backend/core/collector_manager.py:193](/home/davinci/infrasage/backend/core/collector_manager.py:193), [tests/test_collector_manager.py:153](/home/davinci/infrasage/tests/test_collector_manager.py:153).
- `DockerCollector.probe_worker_redis` · [backend/collectors/docker.py:160](/home/davinci/infrasage/backend/collectors/docker.py:160). Reference evidence at [backend/core/collector_manager.py:430](/home/davinci/infrasage/backend/core/collector_manager.py:430).

### `backend/collectors/docker_events.py`

Registered at [backend/core/collection_orchestrator.py:11](/home/davinci/infrasage/backend/core/collection_orchestrator.py:11) and invoked by the conditional restart-history path at [backend/core/collector_manager.py:212](/home/davinci/infrasage/backend/core/collector_manager.py:212). Uses Docker SDK event streaming at [backend/collectors/docker_events.py:13](/home/davinci/infrasage/backend/collectors/docker_events.py:13) and [backend/collectors/docker_events.py:86](/home/davinci/infrasage/backend/collectors/docker_events.py:86). The current runtime gates do not admit restart history at [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103) and [backend/core/collector_manager.py:510](/home/davinci/infrasage/backend/core/collector_manager.py:510).

- `DockerEventsCollector` · [backend/collectors/docker_events.py:10](/home/davinci/infrasage/backend/collectors/docker_events.py:10). Reference evidence at [backend/core/collection_orchestrator.py:13](/home/davinci/infrasage/backend/core/collection_orchestrator.py:13), [backend/core/collection_orchestrator.py:5](/home/davinci/infrasage/backend/core/collection_orchestrator.py:5).
- `DockerEventsCollector.collect` · [backend/collectors/docker_events.py:15](/home/davinci/infrasage/backend/collectors/docker_events.py:15). Contract/dispatch evidence at [backend/core/collection_orchestrator.py:13](/home/davinci/infrasage/backend/core/collection_orchestrator.py:13), [backend/core/collection_orchestrator.py:92](/home/davinci/infrasage/backend/core/collection_orchestrator.py:92).

### `backend/collectors/docker_logs.py`

Registered at [backend/core/collection_orchestrator.py:11](/home/davinci/infrasage/backend/core/collection_orchestrator.py:11) and invoked by the conditional worker-log path at [backend/core/collector_manager.py:242](/home/davinci/infrasage/backend/core/collector_manager.py:242). Uses Docker SDK container lookup and log reads at [backend/collectors/docker_logs.py:10](/home/davinci/infrasage/backend/collectors/docker_logs.py:10), [backend/collectors/docker_logs.py:48](/home/davinci/infrasage/backend/collectors/docker_logs.py:48) and [backend/collectors/docker_logs.py:60](/home/davinci/infrasage/backend/collectors/docker_logs.py:60). The current runtime gates do not admit that operation at [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103) and [backend/core/collector_manager.py:510](/home/davinci/infrasage/backend/core/collector_manager.py:510).

- `DockerLogsCollector` · [backend/collectors/docker_logs.py:7](/home/davinci/infrasage/backend/collectors/docker_logs.py:7). Reference evidence at [backend/core/collection_orchestrator.py:12](/home/davinci/infrasage/backend/core/collection_orchestrator.py:12), [backend/core/collection_orchestrator.py:4](/home/davinci/infrasage/backend/core/collection_orchestrator.py:4).
- `DockerLogsCollector.collect` · [backend/collectors/docker_logs.py:12](/home/davinci/infrasage/backend/collectors/docker_logs.py:12). Contract/dispatch evidence at [backend/core/collection_orchestrator.py:12](/home/davinci/infrasage/backend/core/collection_orchestrator.py:12), [backend/core/collection_orchestrator.py:92](/home/davinci/infrasage/backend/core/collection_orchestrator.py:92).

### `backend/collectors/netdata.py`

Requests session with a configurable base URL and loopback default at [backend/collectors/netdata.py:9](/home/davinci/infrasage/backend/collectors/netdata.py:9). HTTP data and chart calls are at [backend/collectors/netdata.py:22](/home/davinci/infrasage/backend/collectors/netdata.py:22) and [backend/collectors/netdata.py:39](/home/davinci/infrasage/backend/collectors/netdata.py:39). The standalone Netdata CLI and snapshot orchestrator call it at [scripts/demo_real_observation.py:35](/home/davinci/infrasage/scripts/demo_real_observation.py:35) and [backend/core/collection_orchestrator.py:35](/home/davinci/infrasage/backend/core/collection_orchestrator.py:35). The live investigation allowlist at [backend/core/orchestrator.py:167](/home/davinci/infrasage/backend/core/orchestrator.py:167) omits Netdata.

- `NetdataCollector` · [backend/collectors/netdata.py:7](/home/davinci/infrasage/backend/collectors/netdata.py:7). Reference evidence at [backend/core/collection_orchestrator.py:18](/home/davinci/infrasage/backend/core/collection_orchestrator.py:18), [scripts/demo_real_observation.py:32](/home/davinci/infrasage/scripts/demo_real_observation.py:32), [tests/test_real_observation_integration.py:45](/home/davinci/infrasage/tests/test_real_observation_integration.py:45).
- `NetdataCollector.collect` · [backend/collectors/netdata.py:50](/home/davinci/infrasage/backend/collectors/netdata.py:50). Contract/dispatch evidence at [backend/core/collection_orchestrator.py:35](/home/davinci/infrasage/backend/core/collection_orchestrator.py:35), [scripts/demo_real_observation.py:35](/home/davinci/infrasage/scripts/demo_real_observation.py:35).

### `backend/collectors/tcp_probe.py`

Docker SDK and filesystem. Checks a local helper build using the adjacent source digest at [backend/collectors/tcp_probe.py:21](/home/davinci/infrasage/backend/collectors/tcp_probe.py:21) and [backend/collectors/tcp_probe.py:92](/home/davinci/infrasage/backend/collectors/tcp_probe.py:92), manages the helper at [backend/collectors/tcp_probe.py:102](/home/davinci/infrasage/backend/collectors/tcp_probe.py:102) and [backend/collectors/tcp_probe.py:118](/home/davinci/infrasage/backend/collectors/tcp_probe.py:118), and checks returned identity and output at [backend/collectors/tcp_probe.py:124](/home/davinci/infrasage/backend/collectors/tcp_probe.py:124). The Docker collector delegates here at [backend/collectors/docker.py:160](/home/davinci/infrasage/backend/collectors/docker.py:160).

- `helper_source_sha` · [backend/collectors/tcp_probe.py:21](/home/davinci/infrasage/backend/collectors/tcp_probe.py:21). Reference evidence at [scripts/build_tcp_probe_image.py:32](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:32), [scripts/build_tcp_probe_image.py:33](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:33), [scripts/launch_voting_app.py:50](/home/davinci/infrasage/scripts/launch_voting_app.py:50).
- `valid_probe_config` · [backend/collectors/tcp_probe.py:25](/home/davinci/infrasage/backend/collectors/tcp_probe.py:25). Reference evidence at [backend/core/collector_manager.py:339](/home/davinci/infrasage/backend/core/collector_manager.py:339), [backend/core/collector_manager.py:480](/home/davinci/infrasage/backend/core/collector_manager.py:480), [backend/core/collector_manager.py:525](/home/davinci/infrasage/backend/core/collector_manager.py:525).
- `run_worker_probe` · [backend/collectors/tcp_probe.py:49](/home/davinci/infrasage/backend/collectors/tcp_probe.py:49). Reference evidence at [backend/collectors/docker.py:170](/home/davinci/infrasage/backend/collectors/docker.py:170), [backend/collectors/docker.py:164](/home/davinci/infrasage/backend/collectors/docker.py:164).

### `backend/collectors/tcp_probe_helper.py`

Processes one JSON argument, uses DNS/TCP sockets and an OS alarm, and emits JSON at [backend/collectors/tcp_probe_helper.py:23](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:23), [backend/collectors/tcp_probe_helper.py:35](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:35) and [backend/collectors/tcp_probe_helper.py:62](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:62). Runs inside the helper image through [lab/tcp-probe/Dockerfile:5](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:5) and [lab/tcp-probe/Dockerfile:7](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:7). The parent also imports its protocol constant at [backend/collectors/tcp_probe.py:15](/home/davinci/infrasage/backend/collectors/tcp_probe.py:15).

- `ProbeDeadline` · [backend/collectors/tcp_probe_helper.py:13](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:13). Reference evidence at [backend/collectors/tcp_probe_helper.py:65](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:65).
- `run_probe` · [backend/collectors/tcp_probe_helper.py:17](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:17). Reference evidence at [backend/collectors/tcp_probe_helper.py:69](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:69), [tests/test_worker_redis_connectivity.py:250](/home/davinci/infrasage/tests/test_worker_redis_connectivity.py:250).
- `main` · [backend/collectors/tcp_probe_helper.py:62](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:62). Executed by [backend/collectors/tcp_probe_helper.py:77](/home/davinci/infrasage/backend/collectors/tcp_probe_helper.py:77) and the container command at [lab/tcp-probe/Dockerfile:7](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:7).

### `backend/core/__init__.py`

[backend/core/__init__.py:1](/home/davinci/infrasage/backend/core/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/core/collection_orchestrator.py`

Combines Netdata HTTP and Docker SDK snapshot data through locally constructed collectors at [backend/core/collection_orchestrator.py:16](/home/davinci/infrasage/backend/core/collection_orchestrator.py:16), [backend/core/collection_orchestrator.py:35](/home/davinci/infrasage/backend/core/collection_orchestrator.py:35) and [backend/core/collection_orchestrator.py:42](/home/davinci/infrasage/backend/core/collection_orchestrator.py:42). Dynamically creates the registered on-demand collector and calls its method at [backend/core/collection_orchestrator.py:79](/home/davinci/infrasage/backend/core/collection_orchestrator.py:79) and [backend/core/collection_orchestrator.py:92](/home/davinci/infrasage/backend/core/collection_orchestrator.py:92). The snapshot wrapper is exercised in [tests/test_collector_manager.py:127](/home/davinci/infrasage/tests/test_collector_manager.py:127). The compatibility alias has only its definition at [backend/core/collection_orchestrator.py:49](/home/davinci/infrasage/backend/core/collection_orchestrator.py:49).

- `CollectionOrchestrator` · [backend/core/collection_orchestrator.py:8](/home/davinci/infrasage/backend/core/collection_orchestrator.py:8). Reference evidence at [backend/core/collector_manager.py:21](/home/davinci/infrasage/backend/core/collector_manager.py:21), [backend/core/collector_manager.py:46](/home/davinci/infrasage/backend/core/collector_manager.py:46), [backend/core/collector_manager.py:10](/home/davinci/infrasage/backend/core/collector_manager.py:10).
- `CollectionOrchestrator.collect_initial` · [backend/core/collection_orchestrator.py:21](/home/davinci/infrasage/backend/core/collection_orchestrator.py:21). Reference evidence at [backend/core/collector_manager.py:47](/home/davinci/infrasage/backend/core/collector_manager.py:47), [backend/core/collection_orchestrator.py:54](/home/davinci/infrasage/backend/core/collection_orchestrator.py:54), [tests/test_collector_manager.py:126](/home/davinci/infrasage/tests/test_collector_manager.py:126).
- `CollectionOrchestrator.collect_all` · [backend/core/collection_orchestrator.py:49](/home/davinci/infrasage/backend/core/collection_orchestrator.py:49). No in-scope caller found by the symbol/dispatch scan.
- `CollectionOrchestrator.collect_on_demand` · [backend/core/collection_orchestrator.py:56](/home/davinci/infrasage/backend/core/collection_orchestrator.py:56). Reference evidence at [backend/core/collector_manager.py:212](/home/davinci/infrasage/backend/core/collector_manager.py:212), [backend/core/collector_manager.py:242](/home/davinci/infrasage/backend/core/collector_manager.py:242).

### `backend/core/collector_manager.py`

Live capability checks, Docker client management, and one-shot binding verification at [backend/core/collector_manager.py:320](/home/davinci/infrasage/backend/core/collector_manager.py:320), [backend/core/collector_manager.py:507](/home/davinci/infrasage/backend/core/collector_manager.py:507) and [backend/core/collector_manager.py:537](/home/davinci/infrasage/backend/core/collector_manager.py:537). The legacy verify-then-execute path is used by standalone demos at [scripts/demo_live_diagnostic.py:32](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:32) and [scripts/archive/demo_worker_redis_connectivity.py:36](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:36). Netdata HTTP is indirect through the snapshot path at [backend/core/collector_manager.py:43](/home/davinci/infrasage/backend/core/collector_manager.py:43). Restart/history and worker logs have code but cannot pass the two-operation gate at [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103) to reach their dispatch branches at [backend/core/collector_manager.py:151](/home/davinci/infrasage/backend/core/collector_manager.py:151) and [backend/core/collector_manager.py:157](/home/davinci/infrasage/backend/core/collector_manager.py:157).

- `CollectorManager` · [backend/core/collector_manager.py:13](/home/davinci/infrasage/backend/core/collector_manager.py:13). Reference evidence at [backend/core/diagnostic_adapter.py:276](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:276), [backend/core/diagnostic_adapter.py:285](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:285), [lab/voting_app.py:235](/home/davinci/infrasage/lab/voting_app.py:235).
- `CollectorManager.collect_snapshot` · [backend/core/collector_manager.py:43](/home/davinci/infrasage/backend/core/collector_manager.py:43). Reference evidence at [tests/test_collector_manager.py:127](/home/davinci/infrasage/tests/test_collector_manager.py:127).
- `CollectorManager.execute_test` · [backend/core/collector_manager.py:85](/home/davinci/infrasage/backend/core/collector_manager.py:85). Reference evidence at [scripts/archive/demo_worker_redis_connectivity.py:40](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:40), [scripts/demo_live_diagnostic.py:37](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:37), [backend/core/collector_manager.py:540](/home/davinci/infrasage/backend/core/collector_manager.py:540).
- `CollectorManager.verify_runtime_binding` · [backend/core/collector_manager.py:364](/home/davinci/infrasage/backend/core/collector_manager.py:364). Reference evidence at [scripts/demo_live_diagnostic.py:32](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:32), [backend/core/collector_manager.py:561](/home/davinci/infrasage/backend/core/collector_manager.py:561), [tests/test_collector_manager.py:37](/home/davinci/infrasage/tests/test_collector_manager.py:37).
- `CollectorManager.close` · [backend/core/collector_manager.py:417](/home/davinci/infrasage/backend/core/collector_manager.py:417). Reference evidence at [lab/voting_app.py:244](/home/davinci/infrasage/lab/voting_app.py:244), [scripts/archive/demo_worker_redis_connectivity.py:57](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:57), [scripts/demo_live_diagnostic.py:58](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:58).
- `CollectorManager.verify_connectivity_binding` · [backend/core/collector_manager.py:458](/home/davinci/infrasage/backend/core/collector_manager.py:458). Reference evidence at [scripts/archive/demo_worker_redis_connectivity.py:36](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:36), [backend/core/collector_manager.py:563](/home/davinci/infrasage/backend/core/collector_manager.py:563), [tests/test_live_investigation.py:279](/home/davinci/infrasage/tests/test_live_investigation.py:279).
- `CollectorManager.check_test_capability` · [backend/core/collector_manager.py:507](/home/davinci/infrasage/backend/core/collector_manager.py:507). Reference evidence at [backend/core/orchestrator.py:203](/home/davinci/infrasage/backend/core/orchestrator.py:203), [backend/core/collector_manager.py:544](/home/davinci/infrasage/backend/core/collector_manager.py:544), [tests/test_live_investigation.py:242](/home/davinci/infrasage/tests/test_live_investigation.py:242).
- `CollectorManager.execute_investigation_test` · [backend/core/collector_manager.py:537](/home/davinci/infrasage/backend/core/collector_manager.py:537). Reference evidence at [backend/core/orchestrator.py:363](/home/davinci/infrasage/backend/core/orchestrator.py:363), [tests/test_live_investigation.py:78](/home/davinci/infrasage/tests/test_live_investigation.py:78).

### `backend/core/diagnostic_adapter.py`

In-memory conversion and provenance validation. The live loop uses metadata adaptation at [backend/core/orchestrator.py:209](/home/davinci/infrasage/backend/core/orchestrator.py:209). Docker identifiers and the manager are dependencies at [backend/core/diagnostic_adapter.py:5](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:5) and [backend/core/diagnostic_adapter.py:6](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:6). Provider identity, timestamps, and Redis-specific operations are checked at [backend/core/diagnostic_adapter.py:261](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:261), [backend/core/diagnostic_adapter.py:280](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:280) and [backend/core/diagnostic_adapter.py:302](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:302). The simpler adapt wrapper is explicitly tested at [tests/test_diagnostic_adapter.py:121](/home/davinci/infrasage/tests/test_diagnostic_adapter.py:121).

- `finite_nonnegative` · [backend/core/diagnostic_adapter.py:11](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:11). Reference evidence at [backend/core/diagnostic_adapter.py:33](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:33).
- `DiagnosticAdapter` · [backend/core/diagnostic_adapter.py:18](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:18). Reference evidence at [backend/core/orchestrator.py:183](/home/davinci/infrasage/backend/core/orchestrator.py:183), [scripts/archive/demo_worker_redis_connectivity.py:42](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:42), [scripts/demo_live_diagnostic.py:38](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:38).
- `DiagnosticAdapter.adapt` · [backend/core/diagnostic_adapter.py:37](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:37). Reference evidence at [tests/test_diagnostic_adapter.py:121](/home/davinci/infrasage/tests/test_diagnostic_adapter.py:121).
- `DiagnosticAdapter.adapt_with_metadata` · [backend/core/diagnostic_adapter.py:219](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:219). Reference evidence at [backend/core/orchestrator.py:209](/home/davinci/infrasage/backend/core/orchestrator.py:209), [scripts/archive/demo_worker_redis_connectivity.py:42](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:42), [scripts/demo_live_diagnostic.py:38](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:38).

### `backend/core/models.py`

Standard-library dataclasses, enums and numerical guards at [backend/core/models.py:2](/home/davinci/infrasage/backend/core/models.py:2) and [backend/core/models.py:11](/home/davinci/infrasage/backend/core/models.py:11). Types are imported by the investigation loop, Bayesian functions and catalogue loader at [backend/core/orchestrator.py:6](/home/davinci/infrasage/backend/core/orchestrator.py:6), [backend/diagnosis/bayesian.py:3](/home/davinci/infrasage/backend/diagnosis/bayesian.py:3) and [backend/diagnosis/catalogue_loader.py:10](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:10). No direct external I/O in the model definitions.

- `validate_distribution` · [backend/core/models.py:11](/home/davinci/infrasage/backend/core/models.py:11). Reference evidence at [backend/core/orchestrator.py:35](/home/davinci/infrasage/backend/core/orchestrator.py:35), [backend/core/orchestrator.py:63](/home/davinci/infrasage/backend/core/orchestrator.py:63), [backend/core/orchestrator.py:170](/home/davinci/infrasage/backend/core/orchestrator.py:170).
- `validate_cost` · [backend/core/models.py:20](/home/davinci/infrasage/backend/core/models.py:20). Reference evidence at [backend/core/orchestrator.py:27](/home/davinci/infrasage/backend/core/orchestrator.py:27), [backend/core/orchestrator.py:28](/home/davinci/infrasage/backend/core/orchestrator.py:28), [backend/core/orchestrator.py:127](/home/davinci/infrasage/backend/core/orchestrator.py:127).
- `Hypothesis` · [backend/core/models.py:26](/home/davinci/infrasage/backend/core/models.py:26). Reference evidence at [backend/diagnosis/catalogue_loader.py:183](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:183), [backend/diagnosis/catalogue_loader.py:10](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:10), [tests/test_catalogue_loader.py:8](/home/davinci/infrasage/tests/test_catalogue_loader.py:8).
- `DiagnosticTest` · [backend/core/models.py:32](/home/davinci/infrasage/backend/core/models.py:32). Reference evidence at [backend/diagnosis/catalogue_loader.py:160](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:160), [backend/diagnosis/example.py:23](/home/davinci/infrasage/backend/diagnosis/example.py:23), [tests/test_engine.py:15](/home/davinci/infrasage/tests/test_engine.py:15).
- `ExecutionStatus` · [backend/core/models.py:54](/home/davinci/infrasage/backend/core/models.py:54). Reference evidence at [backend/core/diagnostic_adapter.py:252](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:252), [backend/core/diagnostic_adapter.py:254](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:254), [backend/core/diagnostic_adapter.py:255](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:255).
- `Observation` · [backend/core/models.py:61](/home/davinci/infrasage/backend/core/models.py:61). Reference evidence at [backend/core/diagnostic_adapter.py:209](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:209), [backend/core/orchestrator.py:95](/home/davinci/infrasage/backend/core/orchestrator.py:95), [backend/core/orchestrator.py:214](/home/davinci/infrasage/backend/core/orchestrator.py:214).
- `BeliefState` · [backend/core/models.py:81](/home/davinci/infrasage/backend/core/models.py:81). Reference evidence at [backend/core/orchestrator.py:76](/home/davinci/infrasage/backend/core/orchestrator.py:76), [backend/core/orchestrator.py:105](/home/davinci/infrasage/backend/core/orchestrator.py:105), [backend/core/orchestrator.py:179](/home/davinci/infrasage/backend/core/orchestrator.py:179).
- `TestSelection` · [backend/core/models.py:88](/home/davinci/infrasage/backend/core/models.py:88). Reference evidence at [backend/optimization/planner.py:45](/home/davinci/infrasage/backend/optimization/planner.py:45), [backend/optimization/planner.py:4](/home/davinci/infrasage/backend/optimization/planner.py:4).
- `Decision` · [backend/core/models.py:99](/home/davinci/infrasage/backend/core/models.py:99). Reference evidence at [backend/core/orchestrator.py:39](/home/davinci/infrasage/backend/core/orchestrator.py:39), [backend/core/orchestrator.py:40](/home/davinci/infrasage/backend/core/orchestrator.py:40), [backend/core/orchestrator.py:42](/home/davinci/infrasage/backend/core/orchestrator.py:42).
- `InvestigationResult` · [backend/core/models.py:106](/home/davinci/infrasage/backend/core/models.py:106). Reference evidence at [backend/core/orchestrator.py:108](/home/davinci/infrasage/backend/core/orchestrator.py:108), [backend/core/orchestrator.py:134](/home/davinci/infrasage/backend/core/orchestrator.py:134), [backend/core/orchestrator.py:375](/home/davinci/infrasage/backend/core/orchestrator.py:375).

### `backend/core/orchestrator.py`

Simulation path at [backend/core/orchestrator.py:53](/home/davinci/infrasage/backend/core/orchestrator.py:53) and live loop at [backend/core/orchestrator.py:141](/home/davinci/infrasage/backend/core/orchestrator.py:141). Both score/stop/update in memory. Live collection is indirect through the manager at [backend/core/orchestrator.py:203](/home/davinci/infrasage/backend/core/orchestrator.py:203) and [backend/core/orchestrator.py:363](/home/davinci/infrasage/backend/core/orchestrator.py:363). Uses clocks and traces at [backend/core/orchestrator.py:175](/home/davinci/infrasage/backend/core/orchestrator.py:175) and [backend/core/orchestrator.py:185](/home/davinci/infrasage/backend/core/orchestrator.py:185). Synthetic module entry and tests call the simulation at [backend/diagnosis/example.py:34](/home/davinci/infrasage/backend/diagnosis/example.py:34) and [tests/test_engine.py:6](/home/davinci/infrasage/tests/test_engine.py:6).

- `StoppingConfig` · [backend/core/orchestrator.py:13](/home/davinci/infrasage/backend/core/orchestrator.py:13). Reference evidence at [lab/voting_app.py:241](/home/davinci/infrasage/lab/voting_app.py:241), [scripts/demo_live_investigation.py:53](/home/davinci/infrasage/scripts/demo_live_investigation.py:53), [backend/core/orchestrator.py:64](/home/davinci/infrasage/backend/core/orchestrator.py:64).
- `stopping_decision` · [backend/core/orchestrator.py:31](/home/davinci/infrasage/backend/core/orchestrator.py:31). Reference evidence at [backend/core/orchestrator.py:81](/home/davinci/infrasage/backend/core/orchestrator.py:81), [tests/test_engine.py:125](/home/davinci/infrasage/tests/test_engine.py:125), [tests/test_validation.py:104](/home/davinci/infrasage/tests/test_validation.py:104).
- `run_investigation` · [backend/core/orchestrator.py:53](/home/davinci/infrasage/backend/core/orchestrator.py:53). Reference evidence at [backend/diagnosis/example.py:34](/home/davinci/infrasage/backend/diagnosis/example.py:34), [tests/test_engine.py:113](/home/davinci/infrasage/tests/test_engine.py:113), [tests/test_live_investigation.py:268](/home/davinci/infrasage/tests/test_live_investigation.py:268).
- `LiveInvestigationConfig` · [backend/core/orchestrator.py:115](/home/davinci/infrasage/backend/core/orchestrator.py:115). Reference evidence at [lab/voting_app.py:237](/home/davinci/infrasage/lab/voting_app.py:237), [scripts/demo_live_investigation.py:44](/home/davinci/infrasage/scripts/demo_live_investigation.py:44), [tests/test_live_investigation.py:31](/home/davinci/infrasage/tests/test_live_investigation.py:31).
- `LiveInvestigationResult` · [backend/core/orchestrator.py:133](/home/davinci/infrasage/backend/core/orchestrator.py:133). Reference evidence at [backend/core/orchestrator.py:380](/home/davinci/infrasage/backend/core/orchestrator.py:380).
- `run_live_investigation` · [backend/core/orchestrator.py:141](/home/davinci/infrasage/backend/core/orchestrator.py:141). Reference evidence at [lab/voting_app.py:240](/home/davinci/infrasage/lab/voting_app.py:240), [scripts/demo_live_investigation.py:52](/home/davinci/infrasage/scripts/demo_live_investigation.py:52), [tests/test_live_investigation.py:64](/home/davinci/infrasage/tests/test_live_investigation.py:64).

### `backend/diagnosis/__init__.py`

[backend/diagnosis/__init__.py:1](/home/davinci/infrasage/backend/diagnosis/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/diagnosis/bayesian.py`

Pure numerical inference and expected information gain at [backend/diagnosis/bayesian.py:14](/home/davinci/infrasage/backend/diagnosis/bayesian.py:14), [backend/diagnosis/bayesian.py:30](/home/davinci/infrasage/backend/diagnosis/bayesian.py:30) and [backend/diagnosis/bayesian.py:47](/home/davinci/infrasage/backend/diagnosis/bayesian.py:47). Called by the planner and both loops at [backend/optimization/planner.py:30](/home/davinci/infrasage/backend/optimization/planner.py:30), [backend/core/orchestrator.py:98](/home/davinci/infrasage/backend/core/orchestrator.py:98) and [backend/core/orchestrator.py:257](/home/davinci/infrasage/backend/core/orchestrator.py:257).

- `bayesian_update` · [backend/diagnosis/bayesian.py:14](/home/davinci/infrasage/backend/diagnosis/bayesian.py:14). Reference evidence at [backend/diagnosis/bayesian.py:38](/home/davinci/infrasage/backend/diagnosis/bayesian.py:38), [tests/test_engine.py:46](/home/davinci/infrasage/tests/test_engine.py:46), [tests/test_validation.py:47](/home/davinci/infrasage/tests/test_validation.py:47).
- `apply_observation` · [backend/diagnosis/bayesian.py:30](/home/davinci/infrasage/backend/diagnosis/bayesian.py:30). Reference evidence at [backend/core/orchestrator.py:98](/home/davinci/infrasage/backend/core/orchestrator.py:98), [backend/core/orchestrator.py:257](/home/davinci/infrasage/backend/core/orchestrator.py:257), [scripts/demo_real_observation.py:44](/home/davinci/infrasage/scripts/demo_real_observation.py:44).
- `entropy` · [backend/diagnosis/bayesian.py:41](/home/davinci/infrasage/backend/diagnosis/bayesian.py:41). Reference evidence at [backend/diagnosis/bayesian.py:54](/home/davinci/infrasage/backend/diagnosis/bayesian.py:54), [tests/test_engine.py:71](/home/davinci/infrasage/tests/test_engine.py:71), [tests/test_validation.py:84](/home/davinci/infrasage/tests/test_validation.py:84).
- `expected_information_gain` · [backend/diagnosis/bayesian.py:47](/home/davinci/infrasage/backend/diagnosis/bayesian.py:47). Reference evidence at [backend/core/orchestrator.py:48](/home/davinci/infrasage/backend/core/orchestrator.py:48), [backend/optimization/planner.py:30](/home/davinci/infrasage/backend/optimization/planner.py:30), [tests/test_engine.py:78](/home/davinci/infrasage/tests/test_engine.py:78).

### `backend/diagnosis/catalogue_loader.py`

Filesystem/PyYAML/JSON. Reads three named files with duplicate-key-aware parsing at [backend/diagnosis/catalogue_loader.py:90](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:90), [backend/diagnosis/catalogue_loader.py:91](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:91) and [backend/diagnosis/catalogue_loader.py:92](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:92). Used by the live CLI, direct lab investigation and standalone demos at [scripts/demo_live_investigation.py:42](/home/davinci/infrasage/scripts/demo_live_investigation.py:42), [lab/voting_app.py:234](/home/davinci/infrasage/lab/voting_app.py:234) and [scripts/demo_real_observation.py:29](/home/davinci/infrasage/scripts/demo_real_observation.py:29). Production inference **NOT IMPLEMENTED** via this loader, which requires research mode at [backend/diagnosis/catalogue_loader.py:178](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:178).

- `CatalogueError` · [backend/diagnosis/catalogue_loader.py:16](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:16). Reference evidence at [backend/diagnosis/catalogue_loader.py:28](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:28), [scripts/demo_real_observation.py:18](/home/davinci/infrasage/scripts/demo_real_observation.py:18), [tests/test_catalogue_loader.py:9](/home/davinci/infrasage/tests/test_catalogue_loader.py:9).
- `LoadedCatalogues` · [backend/diagnosis/catalogue_loader.py:68](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:68). Reference evidence at [backend/diagnosis/catalogue_loader.py:182](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:182), [backend/core/collector_manager.py:8](/home/davinci/infrasage/backend/core/collector_manager.py:8), [backend/core/orchestrator.py:156](/home/davinci/infrasage/backend/core/orchestrator.py:156).
- `load_catalogues` · [backend/diagnosis/catalogue_loader.py:77](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:77). Reference evidence at [lab/voting_app.py:234](/home/davinci/infrasage/lab/voting_app.py:234), [scripts/archive/demo_worker_redis_connectivity.py:33](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:33), [scripts/demo_live_diagnostic.py:29](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:29).

### `backend/diagnosis/example.py`

Synthetic fixture and executable module, with in-memory model and JSON stdout at [backend/diagnosis/example.py:5](/home/davinci/infrasage/backend/diagnosis/example.py:5) and [backend/diagnosis/example.py:28](/home/davinci/infrasage/backend/diagnosis/example.py:28). Tests import it at [tests/test_engine.py:9](/home/davinci/infrasage/tests/test_engine.py:9). The shell launcher dispatches a different live path at [infrasage.sh:47](/home/davinci/infrasage/infrasage.sh:47) and [scripts/launch_voting_app.py:15](/home/davinci/infrasage/scripts/launch_voting_app.py:15).

- `synthetic_model` · [backend/diagnosis/example.py:5](/home/davinci/infrasage/backend/diagnosis/example.py:5). Reference evidence at [backend/diagnosis/example.py:33](/home/davinci/infrasage/backend/diagnosis/example.py:33), [tests/test_engine.py:152](/home/davinci/infrasage/tests/test_engine.py:152), [tests/test_live_investigation.py:267](/home/davinci/infrasage/tests/test_live_investigation.py:267).

### `backend/diagnosis/probability_estimator.py`

[backend/diagnosis/probability_estimator.py:1](/home/davinci/infrasage/backend/diagnosis/probability_estimator.py:1) · Probability estimator **NOT IMPLEMENTED**. No public declarations or dependencies.

### `backend/energy/__init__.py`

[backend/energy/__init__.py:1](/home/davinci/infrasage/backend/energy/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/energy/meter.py`

[backend/energy/meter.py:1](/home/davinci/infrasage/backend/energy/meter.py:1) · Energy meter **NOT IMPLEMENTED**. No public declarations or dependencies.

### `backend/main.py`

[backend/main.py:1](/home/davinci/infrasage/backend/main.py:1) · Backend application entry point **NOT IMPLEMENTED**. No public declarations or dependencies.

### `backend/optimization/__init__.py`

[backend/optimization/__init__.py:1](/home/davinci/infrasage/backend/optimization/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/optimization/planner.py`

In-memory selection policies backed by Bayesian information gain at [backend/optimization/planner.py:5](/home/davinci/infrasage/backend/optimization/planner.py:5) and [backend/optimization/planner.py:23](/home/davinci/infrasage/backend/optimization/planner.py:23). Both loops call select at [backend/core/orchestrator.py:85](/home/davinci/infrasage/backend/core/orchestrator.py:85) and [backend/core/orchestrator.py:354](/home/davinci/infrasage/backend/core/orchestrator.py:354).

- `DiagnosticPolicy` · [backend/optimization/planner.py:9](/home/davinci/infrasage/backend/optimization/planner.py:9). Reference evidence at [backend/core/orchestrator.py:54](/home/davinci/infrasage/backend/core/orchestrator.py:54), [backend/core/orchestrator.py:142](/home/davinci/infrasage/backend/core/orchestrator.py:142), [backend/core/orchestrator.py:166](/home/davinci/infrasage/backend/core/orchestrator.py:166).
- `DiagnosticPolicy.select` · [backend/optimization/planner.py:23](/home/davinci/infrasage/backend/optimization/planner.py:23). Reference evidence at [backend/core/orchestrator.py:85](/home/davinci/infrasage/backend/core/orchestrator.py:85), [backend/core/orchestrator.py:354](/home/davinci/infrasage/backend/core/orchestrator.py:354), [tests/test_engine.py:97](/home/davinci/infrasage/tests/test_engine.py:97).

### `backend/processing/__init__.py`

[backend/processing/__init__.py:1](/home/davinci/infrasage/backend/processing/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/processing/normalizer.py`

Pure CPU observation conversion with catalogue thresholds and a fixed host CPU test identifier at [backend/processing/normalizer.py:25](/home/davinci/infrasage/backend/processing/normalizer.py:25) and [backend/processing/normalizer.py:36](/home/davinci/infrasage/backend/processing/normalizer.py:36). Directly called by the Netdata demo at [scripts/demo_real_observation.py:41](/home/davinci/infrasage/scripts/demo_real_observation.py:41) and tests at [tests/test_normalizer.py:24](/home/davinci/infrasage/tests/test_normalizer.py:24). The live loop uses the shared record type at [backend/core/orchestrator.py:157](/home/davinci/infrasage/backend/core/orchestrator.py:157) and adapter at [backend/core/orchestrator.py:209](/home/davinci/infrasage/backend/core/orchestrator.py:209).

- `NormalizedObservation` · [backend/processing/normalizer.py:15](/home/davinci/infrasage/backend/processing/normalizer.py:15). Reference evidence at [backend/core/diagnostic_adapter.py:249](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:249), [backend/core/orchestrator.py:215](/home/davinci/infrasage/backend/core/orchestrator.py:215), [backend/processing/normalizer.py:84](/home/davinci/infrasage/backend/processing/normalizer.py:84).
- `normalize_cpu_observation` · [backend/processing/normalizer.py:25](/home/davinci/infrasage/backend/processing/normalizer.py:25). Reference evidence at [scripts/demo_real_observation.py:41](/home/davinci/infrasage/scripts/demo_real_observation.py:41), [tests/test_normalizer.py:24](/home/davinci/infrasage/tests/test_normalizer.py:24), [tests/test_real_observation_integration.py:53](/home/davinci/infrasage/tests/test_real_observation_integration.py:53).

### `backend/twin/__init__.py`

[backend/twin/__init__.py:1](/home/davinci/infrasage/backend/twin/__init__.py:1) · Empty package marker. No public declarations, initialization logic, or dependencies.

### `backend/twin/manager.py`

[backend/twin/manager.py:1](/home/davinci/infrasage/backend/twin/manager.py:1) · Twin manager **NOT IMPLEMENTED**. No public declarations or dependencies.

### `lab/voting_app.py`

Launcher instantiates the lab for ownership checks and baseline verification at [scripts/launch_voting_app.py:28](/home/davinci/infrasage/scripts/launch_voting_app.py:28) and [scripts/launch_voting_app.py:54](/home/davinci/infrasage/scripts/launch_voting_app.py:54). Separate experiment path begins at [scripts/run_voting_app_experiments.py:63](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:63). Docker SDK via an injected client, Docker exec for lab-side commands, Requests for baseline HTTP, and filesystem JSON evidence at [lab/voting_app.py:80](/home/davinci/infrasage/lab/voting_app.py:80), [lab/voting_app.py:141](/home/davinci/infrasage/lab/voting_app.py:141), [lab/voting_app.py:158](/home/davinci/infrasage/lab/voting_app.py:158), [lab/voting_app.py:169](/home/davinci/infrasage/lab/voting_app.py:169) and [lab/voting_app.py:281](/home/davinci/infrasage/lab/voting_app.py:281).

- `IsolationError` · [lab/voting_app.py:32](/home/davinci/infrasage/lab/voting_app.py:32). Reference evidence at [lab/voting_app.py:38](/home/davinci/infrasage/lab/voting_app.py:38), [scripts/launch_voting_app.py:14](/home/davinci/infrasage/scripts/launch_voting_app.py:14), [tests/test_voting_app_lab.py:8](/home/davinci/infrasage/tests/test_voting_app_lab.py:8).
- `validate_manifest` · [lab/voting_app.py:36](/home/davinci/infrasage/lab/voting_app.py:36). Reference evidence at [lab/voting_app.py:82](/home/davinci/infrasage/lab/voting_app.py:82), [tests/test_voting_app_lab.py:8](/home/davinci/infrasage/tests/test_voting_app_lab.py:8).
- `evaluate_investigation` · [lab/voting_app.py:56](/home/davinci/infrasage/lab/voting_app.py:56). Reference evidence at [lab/voting_app.py:270](/home/davinci/infrasage/lab/voting_app.py:270), [tests/test_voting_app_lab.py:187](/home/davinci/infrasage/tests/test_voting_app_lab.py:187).
- `VotingAppLab` · [lab/voting_app.py:79](/home/davinci/infrasage/lab/voting_app.py:79). Reference evidence at [scripts/launch_voting_app.py:28](/home/davinci/infrasage/scripts/launch_voting_app.py:28), [scripts/run_voting_app_experiments.py:56](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:56), [scripts/setup_voting_app_lab.py:62](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:62).
- `VotingAppLab.owned_container` · [lab/voting_app.py:97](/home/davinci/infrasage/lab/voting_app.py:97). Reference evidence at [scripts/launch_voting_app.py:33](/home/davinci/infrasage/scripts/launch_voting_app.py:33), [scripts/launch_voting_app.py:36](/home/davinci/infrasage/scripts/launch_voting_app.py:36), [scripts/launch_voting_app.py:57](/home/davinci/infrasage/scripts/launch_voting_app.py:57).
- `VotingAppLab.owned_network` · [lab/voting_app.py:106](/home/davinci/infrasage/lab/voting_app.py:106). Reference evidence at [scripts/launch_voting_app.py:58](/home/davinci/infrasage/scripts/launch_voting_app.py:58), [lab/voting_app.py:116](/home/davinci/infrasage/lab/voting_app.py:116), [tests/test_launcher.py:19](/home/davinci/infrasage/tests/test_launcher.py:19).
- `VotingAppLab.validate_resources` · [lab/voting_app.py:114](/home/davinci/infrasage/lab/voting_app.py:114). Reference evidence at [scripts/launch_voting_app.py:30](/home/davinci/infrasage/scripts/launch_voting_app.py:30), [scripts/setup_voting_app_lab.py:62](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:62), [lab/voting_app.py:119](/home/davinci/infrasage/lab/voting_app.py:119).
- `VotingAppLab.snapshot` · [lab/voting_app.py:118](/home/davinci/infrasage/lab/voting_app.py:118). Reference evidence at [scripts/run_voting_app_experiments.py:59](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:59), [lab/voting_app.py:231](/home/davinci/infrasage/lab/voting_app.py:231), [tests/test_voting_app_lab.py:111](/home/davinci/infrasage/tests/test_voting_app_lab.py:111).
- `VotingAppLab.service_url` · [lab/voting_app.py:131](/home/davinci/infrasage/lab/voting_app.py:131). Reference evidence at [scripts/launch_voting_app.py:40](/home/davinci/infrasage/scripts/launch_voting_app.py:40), [scripts/launch_voting_app.py:55](/home/davinci/infrasage/scripts/launch_voting_app.py:55), [scripts/launch_voting_app.py:56](/home/davinci/infrasage/scripts/launch_voting_app.py:56).
- `VotingAppLab.redis_command` · [lab/voting_app.py:140](/home/davinci/infrasage/lab/voting_app.py:140). Reference evidence at [lab/voting_app.py:155](/home/davinci/infrasage/lab/voting_app.py:155).
- `VotingAppLab.verify_baseline` · [lab/voting_app.py:147](/home/davinci/infrasage/lab/voting_app.py:147). Reference evidence at [scripts/launch_voting_app.py:54](/home/davinci/infrasage/scripts/launch_voting_app.py:54), [lab/voting_app.py:230](/home/davinci/infrasage/lab/voting_app.py:230), [tests/test_launcher.py:40](/home/davinci/infrasage/tests/test_launcher.py:40).
- `VotingAppLab.inject` · [lab/voting_app.py:185](/home/davinci/infrasage/lab/voting_app.py:185). Reference evidence at [lab/voting_app.py:265](/home/davinci/infrasage/lab/voting_app.py:265).
- `VotingAppLab.restore` · [lab/voting_app.py:209](/home/davinci/infrasage/lab/voting_app.py:209). Reference evidence at [scripts/run_voting_app_experiments.py:60](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:60), [lab/voting_app.py:274](/home/davinci/infrasage/lab/voting_app.py:274).
- `VotingAppLab.run_scenario` · [lab/voting_app.py:246](/home/davinci/infrasage/lab/voting_app.py:246). Reference evidence at [scripts/run_voting_app_experiments.py:63](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:63), [tests/test_voting_app_experiment_cli.py:39](/home/davinci/infrasage/tests/test_voting_app_experiment_cli.py:39), [tests/test_voting_app_lab.py:79](/home/davinci/infrasage/tests/test_voting_app_lab.py:79).

### `scripts/archive/demo_worker_redis_connectivity.py`

Standalone CLI with an explicit main guard at [scripts/archive/demo_worker_redis_connectivity.py:60](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:60). No external caller/import in scope. Uses catalogue filesystem and Docker SDK indirectly through binding verification and execution, then adapts to JSON stdout at [scripts/archive/demo_worker_redis_connectivity.py:33](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:33), [scripts/archive/demo_worker_redis_connectivity.py:36](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:36) and [scripts/archive/demo_worker_redis_connectivity.py:42](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:42).

- `main` · [scripts/archive/demo_worker_redis_connectivity.py:18](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:18). CLI invocation at [scripts/archive/demo_worker_redis_connectivity.py:61](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:61). No external module reference found in scope.

### `scripts/archive/import_prometheus_candidates.py`

Standalone CLI with guard at [scripts/archive/import_prometheus_candidates.py:58](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:58). No external caller/import in scope. Reads a local rules file, parses PyYAML, and writes candidate JSON at [scripts/archive/import_prometheus_candidates.py:23](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:23), [scripts/archive/import_prometheus_candidates.py:24](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:24) and [scripts/archive/import_prometheus_candidates.py:55](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:55). Candidate catalogue ingestion into the live loader **NOT IMPLEMENTED**, whose named inputs are at [backend/diagnosis/catalogue_loader.py:90](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:90).

- `main` · [scripts/archive/import_prometheus_candidates.py:17](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:17). CLI invocation at [scripts/archive/import_prometheus_candidates.py:58](/home/davinci/infrasage/scripts/archive/import_prometheus_candidates.py:58). No external module reference found in scope.

### `scripts/build_tcp_probe_image.py`

Shell setup entry at [infrasage.sh:32](/home/davinci/infrasage/infrasage.sh:32). Reads local Dockerfile and helper bytes into a tar build context at [scripts/build_tcp_probe_image.py:17](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:17) and [scripts/build_tcp_probe_image.py:22](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:22). Uses the Docker SDK image builder at [scripts/build_tcp_probe_image.py:28](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:28) and [scripts/build_tcp_probe_image.py:30](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:30).

- `main` · [scripts/build_tcp_probe_image.py:16](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:16). CLI invocation at [scripts/build_tcp_probe_image.py:39](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:39). Also referenced at [infrasage.sh:32](/home/davinci/infrasage/infrasage.sh:32).

### `scripts/demo_live_diagnostic.py`

Standalone Redis runtime demo. Test-imported at [tests/test_collector_manager.py:172](/home/davinci/infrasage/tests/test_collector_manager.py:172). Reads catalogues through the loader, verifies a Docker target, executes again, and adapts the result for stdout at [scripts/demo_live_diagnostic.py:29](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:29), [scripts/demo_live_diagnostic.py:32](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:32), [scripts/demo_live_diagnostic.py:37](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:37) and [scripts/demo_live_diagnostic.py:42](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:42).

- `main` · [scripts/demo_live_diagnostic.py:18](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:18). CLI invocation at [scripts/demo_live_diagnostic.py:62](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:62). Also referenced at [tests/test_collector_manager.py:172](/home/davinci/infrasage/tests/test_collector_manager.py:172).

### `scripts/demo_live_investigation.py`

Both a direct CLI and launcher-imported main at [scripts/demo_live_investigation.py:68](/home/davinci/infrasage/scripts/demo_live_investigation.py:68) and [scripts/launch_voting_app.py:15](/home/davinci/infrasage/scripts/launch_voting_app.py:15). Reads catalogues through the loader, configures Docker-backed manager, calls the live loop, and emits JSON at [scripts/demo_live_investigation.py:42](/home/davinci/infrasage/scripts/demo_live_investigation.py:42), [scripts/demo_live_investigation.py:43](/home/davinci/infrasage/scripts/demo_live_investigation.py:43), [scripts/demo_live_investigation.py:52](/home/davinci/infrasage/scripts/demo_live_investigation.py:52) and [scripts/demo_live_investigation.py:55](/home/davinci/infrasage/scripts/demo_live_investigation.py:55).

- `main` · [scripts/demo_live_investigation.py:18](/home/davinci/infrasage/scripts/demo_live_investigation.py:18). CLI invocation at [scripts/demo_live_investigation.py:69](/home/davinci/infrasage/scripts/demo_live_investigation.py:69). Also referenced at [scripts/launch_voting_app.py:15](/home/davinci/infrasage/scripts/launch_voting_app.py:15), [scripts/launch_voting_app.py:69](/home/davinci/infrasage/scripts/launch_voting_app.py:69).

### `scripts/demo_real_observation.py`

Direct CLI and test-imported main at [scripts/demo_real_observation.py:73](/home/davinci/infrasage/scripts/demo_real_observation.py:73) and [tests/test_real_observation_integration.py:13](/home/davinci/infrasage/tests/test_real_observation_integration.py:13). Catalogue filesystem plus Netdata HTTP through the collector, CPU normalizer and one posterior update at [scripts/demo_real_observation.py:29](/home/davinci/infrasage/scripts/demo_real_observation.py:29), [scripts/demo_real_observation.py:35](/home/davinci/infrasage/scripts/demo_real_observation.py:35), [scripts/demo_real_observation.py:41](/home/davinci/infrasage/scripts/demo_real_observation.py:41) and [scripts/demo_real_observation.py:44](/home/davinci/infrasage/scripts/demo_real_observation.py:44).

- `main` · [scripts/demo_real_observation.py:22](/home/davinci/infrasage/scripts/demo_real_observation.py:22). CLI invocation at [scripts/demo_real_observation.py:74](/home/davinci/infrasage/scripts/demo_real_observation.py:74). Also referenced at [tests/test_real_observation_integration.py:13](/home/davinci/infrasage/tests/test_real_observation_integration.py:13).

### `scripts/launch_voting_app.py`

Public shell delegates here for start, status and investigate at [infrasage.sh:47](/home/davinci/infrasage/infrasage.sh:47). Reads local manifest, uses Docker SDK and lab helper methods, and hands off to the investigation CLI at [scripts/launch_voting_app.py:22](/home/davinci/infrasage/scripts/launch_voting_app.py:22), [scripts/launch_voting_app.py:27](/home/davinci/infrasage/scripts/launch_voting_app.py:27), [scripts/launch_voting_app.py:54](/home/davinci/infrasage/scripts/launch_voting_app.py:54) and [scripts/launch_voting_app.py:69](/home/davinci/infrasage/scripts/launch_voting_app.py:69). HTTP/DB readiness checks are delegated to [lab/voting_app.py:158](/home/davinci/infrasage/lab/voting_app.py:158) and [lab/voting_app.py:169](/home/davinci/infrasage/lab/voting_app.py:169).

- `main` · [scripts/launch_voting_app.py:18](/home/davinci/infrasage/scripts/launch_voting_app.py:18). CLI invocation at [scripts/launch_voting_app.py:82](/home/davinci/infrasage/scripts/launch_voting_app.py:82). Also referenced at [infrasage.sh:47](/home/davinci/infrasage/infrasage.sh:47), [tests/test_launcher.py:6](/home/davinci/infrasage/tests/test_launcher.py:6).

### `scripts/run_voting_app_experiments.py`

Standalone opt-in experiment CLI with pytest consumer at [scripts/run_voting_app_experiments.py:74](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:74) and [tests/test_voting_app_experiment_cli.py:8](/home/davinci/infrasage/tests/test_voting_app_experiment_cli.py:8). Docker SDK and manifest filesystem at [scripts/run_voting_app_experiments.py:46](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:46) and [scripts/run_voting_app_experiments.py:56](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:56). Optional shell subprocess at [scripts/run_voting_app_experiments.py:21](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:21). Lab performs experiment I/O and writes artifacts at [lab/voting_app.py:246](/home/davinci/infrasage/lab/voting_app.py:246) and [lab/voting_app.py:281](/home/davinci/infrasage/lab/voting_app.py:281).

- `investigate_via_launcher` · [scripts/run_voting_app_experiments.py:19](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:19). Reference evidence at [scripts/run_voting_app_experiments.py:57](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:57), [tests/test_voting_app_experiment_cli.py:15](/home/davinci/infrasage/tests/test_voting_app_experiment_cli.py:15).
- `main` · [scripts/run_voting_app_experiments.py:31](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:31). CLI invocation at [scripts/run_voting_app_experiments.py:74](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:74). Also referenced at [tests/test_voting_app_experiment_cli.py:8](/home/davinci/infrasage/tests/test_voting_app_experiment_cli.py:8).

### `scripts/setup_voting_app_lab.py`

Called by shell start for create/refresh at [infrasage.sh:41](/home/davinci/infrasage/infrasage.sh:41). Reads the image lock, uses Docker SDK for image and resource state, writes the local manifest, and runs Compose through subprocess at [scripts/setup_voting_app_lab.py:28](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:28), [scripts/setup_voting_app_lab.py:56](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:56), [scripts/setup_voting_app_lab.py:67](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:67), [scripts/setup_voting_app_lab.py:74](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:74), [scripts/setup_voting_app_lab.py:76](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:76) and [scripts/setup_voting_app_lab.py:92](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:92). Image lock helper is exercised in [tests/test_voting_app_lab.py:191](/home/davinci/infrasage/tests/test_voting_app_lab.py:191).

- `image_references` · [scripts/setup_voting_app_lab.py:24](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:24). Reference evidence at [scripts/setup_voting_app_lab.py:67](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:67), [tests/test_voting_app_lab.py:195](/home/davinci/infrasage/tests/test_voting_app_lab.py:195).
- `compose_environment` · [scripts/setup_voting_app_lab.py:38](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:38). Reference evidence at [scripts/setup_voting_app_lab.py:76](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:76).
- `main` · [scripts/setup_voting_app_lab.py:43](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:43). CLI invocation at [scripts/setup_voting_app_lab.py:101](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:101). Also referenced at [infrasage.sh:42](/home/davinci/infrasage/infrasage.sh:42), [infrasage.sh:44](/home/davinci/infrasage/infrasage.sh:44).

### `scripts/validate_catalogues.py`

Direct validator CLI at [scripts/validate_catalogues.py:65](/home/davinci/infrasage/scripts/validate_catalogues.py:65). No active importer in scope. Independently parses the YAML/JSON catalogue files from disk at [scripts/validate_catalogues.py:9](/home/davinci/infrasage/scripts/validate_catalogues.py:9) and [scripts/validate_catalogues.py:12](/home/davinci/infrasage/scripts/validate_catalogues.py:12).

- `validate` · [scripts/validate_catalogues.py:11](/home/davinci/infrasage/scripts/validate_catalogues.py:11). Reference evidence at [scripts/validate_catalogues.py:65](/home/davinci/infrasage/scripts/validate_catalogues.py:65).

### Negative reachability checks

```bash
rg -n -w 'collect_all|collect_snapshot|_execute_restart_history|_execute_worker_logs'   backend scripts lab tests -g '*.py'
rg -n 'demo_worker_redis_connectivity|import_prometheus_candidates|validate_catalogues'   backend scripts lab tests infrasage.sh -g '*.py' -g '*.sh'
```

The first search gives only the alias definition for `collect_all`, the implementation and a mock-driven test for `collect_snapshot`, and the two private branch definitions plus their dispatch sites for restart history and worker logs. The second search returned no references by module or script basename. For the standalone validator, its own guard is the only call I could attribute to that function. [backend/core/collection_orchestrator.py:49](/home/davinci/infrasage/backend/core/collection_orchestrator.py:49), [backend/core/collector_manager.py:43](/home/davinci/infrasage/backend/core/collector_manager.py:43), [tests/test_collector_manager.py:127](/home/davinci/infrasage/tests/test_collector_manager.py:127), [backend/core/collector_manager.py:152](/home/davinci/infrasage/backend/core/collector_manager.py:152), [backend/core/collector_manager.py:158](/home/davinci/infrasage/backend/core/collector_manager.py:158), [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103), [scripts/validate_catalogues.py:65](/home/davinci/infrasage/scripts/validate_catalogues.py:65).

## 2. Backend domain coupling

| Code boundary | Classification |
|---|---|
| Bayesian updates and policy scoring | **Core engine.** They use the supplied probability rows, outcomes, and estimated costs. [backend/diagnosis/bayesian.py:14](/home/davinci/infrasage/backend/diagnosis/bayesian.py:14), [backend/diagnosis/bayesian.py:47](/home/davinci/infrasage/backend/diagnosis/bayesian.py:47), [backend/optimization/planner.py:23](/home/davinci/infrasage/backend/optimization/planner.py:23) |
| Live test selection, target selection, and expected operation checks | **Lab/domain adapter.** The live “core” loop chooses from two literal IDs and maps those IDs to Redis or worker targets. The manager and adapter repeat the operation mapping. [backend/core/orchestrator.py:167](/home/davinci/infrasage/backend/core/orchestrator.py:167), [backend/core/orchestrator.py:189](/home/davinci/infrasage/backend/core/orchestrator.py:189), [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103), [backend/core/collector_manager.py:510](/home/davinci/infrasage/backend/core/collector_manager.py:510), [backend/core/diagnostic_adapter.py:280](/home/davinci/infrasage/backend/core/diagnostic_adapter.py:280) |
| CPU observation normalization and Netdata collection | **Provider adapter.** The CPU normalizer accepts one test ID. The Netdata collector sets a default loopback endpoint and names chart IDs. The collection orchestrator also fixes its provider mix. [backend/processing/normalizer.py:36](/home/davinci/infrasage/backend/processing/normalizer.py:36), [backend/collectors/netdata.py:9](/home/davinci/infrasage/backend/collectors/netdata.py:9), [backend/collectors/netdata.py:63](/home/davinci/infrasage/backend/collectors/netdata.py:63), [backend/core/collection_orchestrator.py:16](/home/davinci/infrasage/backend/core/collection_orchestrator.py:16) |
| TCP endpoint and container identity | **Provider adapter with lab vocabulary.** Redis/worker names are fields in the probe protocol. The concrete endpoint and target identity are supplied by the caller, and the helper name is generated. The helper's in-container path is a provider packaging contract. [backend/collectors/tcp_probe.py:17](/home/davinci/infrasage/backend/collectors/tcp_probe.py:17), [backend/collectors/tcp_probe.py:25](/home/davinci/infrasage/backend/collectors/tcp_probe.py:25), [backend/collectors/tcp_probe.py:67](/home/davinci/infrasage/backend/collectors/tcp_probe.py:67), [backend/collectors/tcp_probe.py:103](/home/davinci/infrasage/backend/collectors/tcp_probe.py:103), [lab/tcp-probe/Dockerfile:5](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:5), [scripts/launch_voting_app.py:57](/home/davinci/infrasage/scripts/launch_voting_app.py:57) |
| Concrete service and network names | **Lab adapter.** Compare the backend's configurable targets and probe configuration with the launcher's named Redis, worker, and Redis-tier selectors and Compose's actual service/network declarations. [backend/core/orchestrator.py:115](/home/davinci/infrasage/backend/core/orchestrator.py:115), [backend/collectors/tcp_probe.py:25](/home/davinci/infrasage/backend/collectors/tcp_probe.py:25), [scripts/launch_voting_app.py:57](/home/davinci/infrasage/scripts/launch_voting_app.py:57), [scripts/launch_voting_app.py:70](/home/davinci/infrasage/scripts/launch_voting_app.py:70), [lab/compose.yaml:6](/home/davinci/infrasage/lab/compose.yaml:6), [lab/compose.yaml:56](/home/davinci/infrasage/lab/compose.yaml:56) |
| Catalogue defaults and fixtures | **Generic loader with a bundled path, domain-specific data.** The reader accepts a directory and loads fixed filenames. Its bundled YAML/JSON content and the separate synthetic example encode the application model. [backend/diagnosis/catalogue_loader.py:12](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:12), [backend/diagnosis/catalogue_loader.py:77](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:77), [backend/diagnosis/catalogue_loader.py:90](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:90), [backend/diagnosis/catalogues/tests.yaml:2](/home/davinci/infrasage/backend/diagnosis/catalogues/tests.yaml:2), [backend/diagnosis/catalogues/knowledge.yaml:2](/home/davinci/infrasage/backend/diagnosis/catalogues/knowledge.yaml:2), [backend/diagnosis/catalogues/probabilities.json:3](/home/davinci/infrasage/backend/diagnosis/catalogues/probabilities.json:3), [backend/diagnosis/example.py:6](/home/davinci/infrasage/backend/diagnosis/example.py:6) |
| Unknown-hypothesis naming | **Core policy with a model-specific convention.** The stop rule compares the leading hypothesis to the literal `other_unknown`. The behavior belongs in core policy and the ID belongs in model configuration. [backend/core/orchestrator.py:31](/home/davinci/infrasage/backend/core/orchestrator.py:31), [backend/core/orchestrator.py:38](/home/davinci/infrasage/backend/core/orchestrator.py:38), [backend/diagnosis/example.py:7](/home/davinci/infrasage/backend/diagnosis/example.py:7) |

### Complete backend match register

The case-insensitive scan below searches all text under `backend/` with bytecode excluded. It matches the requested words as substrings, so it includes identifiers such as `worker_id`, incidental uses of `result`, and catalogue keys. The extra alternatives cover known service/network, provider, endpoint, and hardcoded path forms. Every matching source line is reproduced once with its exact path and line. Tags indicate the placement of the matched concern. **LAB** means domain fixture, catalogue data, or domain-specific routing/mapping. **ADAPTER** means infrastructure/provider concerns, including probe packaging. **CORE** means domain-neutral usage or generic file loading. For example, a line that just assigns a local `result` is not evidence of a dependency on the Voting App Result service.

1065 matching source lines. Exact search command and classified output follow.

```bash
rg --no-ignore --color never --no-heading -n -i -g '!**/__pycache__/**' -g '!*.pyc' -e 'voting|redis|postgres|worker|result|vote|netdata|database|other_unknown|host_cpu_pressure|redis-tier|db-tier|ui-tier|container_(id|name)|network_mode|helper_image|infrasage[-.]|localhost|127\.0\.0\.1|https?://|unix://|/opt/|/tmp/|/var/|/api/|/proc/|/sys/|system\.(cpu|ram|swap)|\.ya?ml\b|\.json\b|Path\(|__file__|with_name\(|catalogues' backend/
```

```text
ADAPTER backend/processing/normalizer.py:1:"""Normalize the existing Linux NetdataCollector CPU row, without provider I/O."""
ADAPTER backend/processing/normalizer.py:9:# Netdata proc.plugin removes guest from user/nice before charting. These are
ADAPTER backend/processing/normalizer.py:10:# chart percentages, NOT raw /proc/stat counters. Iowait remains separate.
ADAPTER backend/processing/normalizer.py:29:    """Map a collect() snapshot to host_cpu_pressure using catalogue thresholds.
ADAPTER backend/processing/normalizer.py:36:    if test.identifier != 'host_cpu_pressure':
ADAPTER backend/processing/normalizer.py:37:        raise ValueError('Only host_cpu_pressure normalization is supported')
ADAPTER backend/processing/normalizer.py:51:    if (config.get('metric') != 'netdata.system.cpu.activity_percent'
ADAPTER backend/processing/normalizer.py:68:        'source': 'netdata', 'target_identifier': target_identifier,
CORE    backend/processing/normalizer.py:80:    def result(status, reason, outcome=None):
ADAPTER backend/processing/normalizer.py:90:    if not isinstance(snapshot, dict) or snapshot.get('source') != 'netdata':
CORE    backend/processing/normalizer.py:91:        return result(ExecutionStatus.FAILED, 'malformed_collector_response')
CORE    backend/processing/normalizer.py:94:        return result(ExecutionStatus.FAILED, 'malformed_collector_errors')
CORE    backend/processing/normalizer.py:100:        return result(ExecutionStatus.UNAVAILABLE if unavailable else ExecutionStatus.FAILED,
CORE    backend/processing/normalizer.py:103:        return result(ExecutionStatus.UNAVAILABLE, 'missing_cpu_measurement')
CORE    backend/processing/normalizer.py:105:        return result(ExecutionStatus.FAILED, 'unsupported_cpu_shape')
CORE    backend/processing/normalizer.py:108:        return result(ExecutionStatus.FAILED, 'unsupported_cpu_dimensions')
CORE    backend/processing/normalizer.py:110:        return result(ExecutionStatus.UNAVAILABLE, 'missing_cpu_dimensions')
CORE    backend/processing/normalizer.py:112:        return result(ExecutionStatus.FAILED, 'invalid_cpu_numeric_value')
CORE    backend/processing/normalizer.py:115:        return result(ExecutionStatus.FAILED, 'invalid_cpu_total')
CORE    backend/processing/normalizer.py:121:        return result(ExecutionStatus.UNAVAILABLE, 'missing_measurement_timestamp')
CORE    backend/processing/normalizer.py:123:        return result(ExecutionStatus.FAILED, 'invalid_measurement_timestamp')
CORE    backend/processing/normalizer.py:127:        return result(ExecutionStatus.FAILED, 'invalid_measurement_timestamp')
CORE    backend/processing/normalizer.py:132:        return result(ExecutionStatus.UNAVAILABLE, 'future_measurement_timestamp')
CORE    backend/processing/normalizer.py:134:        return result(ExecutionStatus.UNAVAILABLE, 'stale_cpu_evidence')
CORE    backend/processing/normalizer.py:136:    return result(ExecutionStatus.COMPLETED, 'valid_cpu_measurement', outcome)
CORE    backend/core/models.py:106:class InvestigationResult:
ADAPTER backend/core/diagnostic_adapter.py:5:from backend.collectors.docker import valid_container_id, valid_container_name
CORE    backend/core/diagnostic_adapter.py:20:    Converts raw CollectorManager results into normalized Observations.
LAB     backend/core/diagnostic_adapter.py:26:        self.outcome_mappings = {"redis_runtime_state": {
LAB     backend/core/diagnostic_adapter.py:29:            "worker_redis_connectivity": {"type": "field", "field": "outcome",
CORE    backend/core/diagnostic_adapter.py:37:    def adapt(self, test, execution_result, target):
CORE    backend/core/diagnostic_adapter.py:39:        return self.adapt_with_metadata(test, execution_result, target).observation
LAB     backend/core/diagnostic_adapter.py:60:        if mapping_type == "worker_error_signature":
LAB     backend/core/diagnostic_adapter.py:61:            return self._resolve_worker_errors(raw_data, mapping)
LAB     backend/core/diagnostic_adapter.py:118:    # DOCKER WORKER LOGS
LAB     backend/core/diagnostic_adapter.py:121:    def _resolve_worker_errors(self, raw_data, mapping):
LAB     backend/core/diagnostic_adapter.py:137:            "redis_error": signatures.get("redis_error_count"),
LAB     backend/core/diagnostic_adapter.py:138:            "postgres_error": signatures.get("postgres_error_count"),
ADAPTER backend/core/diagnostic_adapter.py:189:        if not isinstance(target, dict) or not valid_container_id(target.get("container_id")):
ADAPTER backend/core/diagnostic_adapter.py:191:        return "docker:" + target["container_id"]
CORE    backend/core/diagnostic_adapter.py:198:        execution_result,
CORE    backend/core/diagnostic_adapter.py:206:        duration = execution_result.get("duration_seconds", 0.0)
CORE    backend/core/diagnostic_adapter.py:207:        energy = execution_result.get("measured_energy_joules")
CORE    backend/core/diagnostic_adapter.py:219:    def adapt_with_metadata(self, test, execution_result, target, *, retrieved_at=None):
CORE    backend/core/diagnostic_adapter.py:222:        if not isinstance(execution_result, dict):
CORE    backend/core/diagnostic_adapter.py:223:            raise TypeError("execution_result must be a dictionary")
ADAPTER backend/core/diagnostic_adapter.py:224:        if not isinstance(target, dict) or not any(target.get(k) for k in ("container_id", "container_name")):
ADAPTER backend/core/diagnostic_adapter.py:226:        if ((target.get("container_id") is not None and not valid_container_id(target["container_id"]))
ADAPTER backend/core/diagnostic_adapter.py:227:                or (target.get("container_name") is not None and not valid_container_name(target["container_name"]))):
ADAPTER backend/core/diagnostic_adapter.py:232:        target_id = ("docker:" + target["container_id"] if target.get("container_id")
ADAPTER backend/core/diagnostic_adapter.py:233:                     else "docker-name:" + target["container_name"])
CORE    backend/core/diagnostic_adapter.py:234:        meta = {"execution_result": deepcopy(execution_result), "source": execution_result.get("source"),
CORE    backend/core/diagnostic_adapter.py:235:                "retrieved_at": now.isoformat(), "measurement_timestamp": execution_result.get("observed_at"),
CORE    backend/core/diagnostic_adapter.py:240:            duration = execution_result.get("duration_seconds", 0.0)
CORE    backend/core/diagnostic_adapter.py:241:            energy = execution_result.get("measured_energy_joules")
CORE    backend/core/diagnostic_adapter.py:251:        if execution_result.get("test_id") != test.identifier:
CORE    backend/core/diagnostic_adapter.py:253:        status = execution_result.get("status")
CORE    backend/core/diagnostic_adapter.py:258:        if execution_result.get("error") or execution_result.get("errors"):
CORE    backend/core/diagnostic_adapter.py:259:            return finish(ExecutionStatus.FAILED, "completed_result_contains_errors")
CORE    backend/core/diagnostic_adapter.py:260:        if execution_result.get("source") != "docker":
CORE    backend/core/diagnostic_adapter.py:262:        identity = execution_result.get("target")
CORE    backend/core/diagnostic_adapter.py:263:        raw_data = execution_result.get("data")
ADAPTER backend/core/diagnostic_adapter.py:266:        cid, name = identity.get("container_id"), identity.get("container_name")
ADAPTER backend/core/diagnostic_adapter.py:267:        if (not valid_container_id(cid) or not valid_container_name(name)
ADAPTER backend/core/diagnostic_adapter.py:268:                or (target.get("container_id") is not None and target["container_id"] != cid)
ADAPTER backend/core/diagnostic_adapter.py:269:                or (target.get("container_name") is not None and target["container_name"] != name)
CORE    backend/core/diagnostic_adapter.py:271:                or execution_result.get("target_identifier") != "docker:" + cid):
CORE    backend/core/diagnostic_adapter.py:275:        binding = execution_result.get("binding")
ADAPTER backend/core/diagnostic_adapter.py:277:                or binding["container_id"] != cid or binding["container_name"] != name
CORE    backend/core/diagnostic_adapter.py:278:                or execution_result.get("docker_endpoint") != binding["docker_endpoint"]):
LAB     backend/core/diagnostic_adapter.py:280:        expected_operation = {"redis_runtime_state": "container_process_state",
LAB     backend/core/diagnostic_adapter.py:281:                              "worker_redis_connectivity": "worker_to_redis_tcp"}.get(test.identifier)
LAB     backend/core/diagnostic_adapter.py:284:        if test.identifier == "worker_redis_connectivity":
CORE    backend/core/diagnostic_adapter.py:285:            if not CollectorManager._connectivity_result_matches(execution_result, binding):
LAB     backend/core/diagnostic_adapter.py:288:                   for key in ("redis_host", "redis_port", "connection_timeout", "execution_deadline", "helper_image")):
CORE    backend/core/diagnostic_adapter.py:291:            stamp = datetime.fromisoformat(execution_result["observed_at"])
CORE    backend/core/diagnostic_adapter.py:292:            provider_retrieved = datetime.fromisoformat(execution_result["retrieved_at"])
CORE    backend/core/diagnostic_adapter.py:304:        if (not finite_nonnegative(execution_result.get("duration_seconds"))
CORE    backend/core/diagnostic_adapter.py:305:                or (execution_result.get("measured_energy_joules") is not None
CORE    backend/core/diagnostic_adapter.py:306:                    and not finite_nonnegative(execution_result["measured_energy_joules"]))):
CORE    backend/core/orchestrator.py:7:                                 InvestigationResult, Observation, validate_cost, validate_distribution)
LAB     backend/core/orchestrator.py:38:        if leader == 'other_unknown':
LAB     backend/core/orchestrator.py:39:            return Decision.ABSTAIN, 'other_unknown is most probable'
LAB     backend/core/orchestrator.py:57:                      target_identifier: str = 'synthetic-voting-app') -> InvestigationResult:
CORE    backend/core/orchestrator.py:108:    return InvestigationResult(decision, reason, diagnosed, beliefs, history, observations,
LAB     backend/core/orchestrator.py:116:    redis_target: dict | None = None
LAB     backend/core/orchestrator.py:117:    worker_target: dict | None = None
CORE    backend/core/orchestrator.py:133:class LiveInvestigationResult:
CORE    backend/core/orchestrator.py:134:    result: InvestigationResult
CORE    backend/core/orchestrator.py:141:def run_live_investigation(catalogues, manager, configuration: LiveInvestigationConfig,
CORE    backend/core/orchestrator.py:144:                           initial_evidence: Sequence = ()) -> LiveInvestigationResult:
CORE    backend/core/orchestrator.py:156:    from backend.diagnosis.catalogue_loader import LoadedCatalogues
CORE    backend/core/orchestrator.py:159:    if not isinstance(catalogues, LoadedCatalogues) or not catalogues.research_mode:
CORE    backend/core/orchestrator.py:160:        raise ValueError('Live investigations require explicit research catalogues')
CORE    backend/core/orchestrator.py:161:    if manager.catalogue is not catalogues:
LAB     backend/core/orchestrator.py:167:    supported = ('redis_runtime_state', 'worker_redis_connectivity')
CORE    backend/core/orchestrator.py:168:    tests = {tid: catalogues.tests[tid] for tid in supported if tid in catalogues.tests}
CORE    backend/core/orchestrator.py:169:    beliefs = dict(catalogues.initial_prior)
LAB     backend/core/orchestrator.py:190:        return configuration.redis_target if tid == 'redis_runtime_state' else configuration.worker_target
LAB     backend/core/orchestrator.py:193:        if tid == 'redis_runtime_state':
CORE    backend/core/orchestrator.py:199:        group = catalogues.test_metadata.get(tid, {}).get('evidence_group')
ADAPTER backend/core/orchestrator.py:212:            label = ('docker:' + str(target['container_id']) if target.get('container_id')
ADAPTER backend/core/orchestrator.py:213:                     else 'docker-name:' + str(target.get('container_name', 'unresolved')))
CORE    backend/core/orchestrator.py:215:            return NormalizedObservation(obs, {'reason': str(error), 'execution_result': raw,
CORE    backend/core/orchestrator.py:220:        raw = metadata.get('execution_result')
ADAPTER backend/core/orchestrator.py:230:                    or obs.target_identifier != 'docker:' + identity['container_id']
CORE    backend/core/orchestrator.py:313:        raw = supplied.metadata.get('execution_result')
CORE    backend/core/orchestrator.py:370:              phase=raw.get('action_phase') if isinstance(raw, dict) else 'malformed_result',
CORE    backend/core/orchestrator.py:375:    result = InvestigationResult(decision, reason, leader, beliefs, history, observations, selections, energy, latency)
CORE    backend/core/orchestrator.py:380:    return LiveInvestigationResult(result, trace, evidence, rejected, time.monotonic() - started)
LAB     backend/diagnosis/example.py:1:"""Hypothetical Voting App model; no empirical calibration or measured costs."""
LAB     backend/diagnosis/example.py:6:    prior = dict(worker_stopped=0.35, redis_unavailable=0.30,
LAB     backend/diagnosis/example.py:7:                 database_unavailable=0.25, other_unknown=0.10)
LAB     backend/diagnosis/example.py:9:        ('check_worker_state', ('stopped', 'running'), (0.98, 0.03, 0.03, 0.15), 1.0, 0.1),
LAB     backend/diagnosis/example.py:10:        ('check_redis_connectivity', ('unreachable', 'reachable'), (0.02, 0.97, 0.02, 0.15), 2.0, 0.3),
LAB     backend/diagnosis/example.py:11:        ('check_database_connectivity', ('unreachable', 'reachable'), (0.02, 0.02, 0.97, 0.15), 3.0, 0.5),
LAB     backend/diagnosis/example.py:12:        ('check_application_workflow', ('worker_failure', 'redis_failure', 'database_failure', 'unclassified'),
LAB     backend/diagnosis/example.py:34:    result = run_investigation(prior, tests, DiagnosticPolicy('weighted', lambda_energy=0.02),
LAB     backend/diagnosis/example.py:35:                               ground_truth='redis_unavailable', seed=7)
LAB     backend/diagnosis/example.py:36:    print(json.dumps(asdict(result), default=str, indent=2))
ADAPTER backend/core/collector_manager.py:6:from backend.collectors.docker import DockerCollector, valid_container_id, valid_container_name
CORE    backend/core/collector_manager.py:8:from backend.diagnosis.catalogue_loader import LoadedCatalogues
CORE    backend/core/collector_manager.py:22:    - Return raw execution results.
ADAPTER backend/core/collector_manager.py:49:            return {"netdata": None, "docker": None, "errors": {"collection": str(error)}}
CORE    backend/core/collector_manager.py:75:        if isinstance(self.catalogue, LoadedCatalogues):
CORE    backend/core/collector_manager.py:88:            return self._result(test_id, "unavailable", error="Invalid test identifier")
CORE    backend/core/collector_manager.py:91:            return self._result(test_id, "unavailable", error="Test not found or malformed catalogue definition")
CORE    backend/core/collector_manager.py:95:            return self._result(test_id, "unavailable", error="Malformed execution metadata")
CORE    backend/core/collector_manager.py:97:            return self._result(test_id, "unavailable", error="Live execution is disabled for this test")
CORE    backend/core/collector_manager.py:99:            return self._result(test_id, "unavailable", error="Test binding has not been verified")
CORE    backend/core/collector_manager.py:102:            return self._result(test_id, "unavailable", error="Malformed or missing verified live binding")
LAB     backend/core/collector_manager.py:103:        operations = {"redis_runtime_state": "container_process_state",
LAB     backend/core/collector_manager.py:104:                      "worker_redis_connectivity": "worker_to_redis_tcp"}
CORE    backend/core/collector_manager.py:109:            return self._result(test_id, "unavailable", error="Unsupported provider, test or operation")
CORE    backend/core/collector_manager.py:111:            return self._result(test_id, "unavailable", error="Missing, ambiguous or mismatched target identity")
LAB     backend/core/collector_manager.py:112:        if test_id == "worker_redis_connectivity" and any(
CORE    backend/core/collector_manager.py:114:            return self._result(test_id, "unavailable", error="Probe endpoint or configuration differs from verified binding")
CORE    backend/core/collector_manager.py:117:            return self._result(test_id, "unavailable", error="Runtime binding verification expired; verify again")
CORE    backend/core/collector_manager.py:119:            result = self._execute_docker_test(test_id, execution["logical_operation"], target)
CORE    backend/core/collector_manager.py:120:            if result.get("status") == "completed":
CORE    backend/core/collector_manager.py:121:                actual = result.get("target", {})
ADAPTER backend/core/collector_manager.py:122:                if (actual.get("container_id") != binding["container_id"]
ADAPTER backend/core/collector_manager.py:123:                        or actual.get("container_name") != binding["container_name"]
CORE    backend/core/collector_manager.py:124:                        or result.get("docker_endpoint") != binding["docker_endpoint"]):
CORE    backend/core/collector_manager.py:125:                    return {**result, "status": "failed", "binding": deepcopy(binding),
LAB     backend/core/collector_manager.py:127:                if test_id == "worker_redis_connectivity" and not self._connectivity_result_matches(result, binding):
CORE    backend/core/collector_manager.py:128:                    return {**result, "status": "failed", "binding": deepcopy(binding),
CORE    backend/core/collector_manager.py:129:                            "error": "Probe result differs from verified endpoint or namespace"}
CORE    backend/core/collector_manager.py:130:            result["binding"] = deepcopy(binding)
CORE    backend/core/collector_manager.py:131:            return result
CORE    backend/core/collector_manager.py:133:            return self._result(test_id, "failed", error=str(error))
LAB     backend/core/collector_manager.py:141:        if operation == "worker_to_redis_tcp":
LAB     backend/core/collector_manager.py:157:        if operation == "read_bounded_worker_logs":
LAB     backend/core/collector_manager.py:158:            return self._execute_worker_logs(
CORE    backend/core/collector_manager.py:163:        return self._result(
ADAPTER backend/core/collector_manager.py:173:    def _get_container_id(self, target):
ADAPTER backend/core/collector_manager.py:175:        container_id = (
ADAPTER backend/core/collector_manager.py:176:            target.get("container_id")
ADAPTER backend/core/collector_manager.py:177:            or target.get("container_name")
ADAPTER backend/core/collector_manager.py:180:        if not isinstance(container_id, str):
ADAPTER backend/core/collector_manager.py:183:        container_id = container_id.strip()
ADAPTER backend/core/collector_manager.py:185:        return container_id or None
ADAPTER backend/core/collector_manager.py:192:        # Targeted inspect only: no Netdata requests, stats or whole-host snapshot.
CORE    backend/core/collector_manager.py:193:        result = self._docker().inspect_runtime(
ADAPTER backend/core/collector_manager.py:194:            container_id=target.get("container_id"), container_name=target.get("container_name"))
CORE    backend/core/collector_manager.py:195:        return {**result, "test_id": test_id}
ADAPTER backend/core/collector_manager.py:203:        container_id = self._get_container_id(target)
ADAPTER backend/core/collector_manager.py:205:        if container_id is None:
CORE    backend/core/collector_manager.py:206:            return self._result(
CORE    backend/core/collector_manager.py:212:        result = self.collection_orchestrator.collect_on_demand(
ADAPTER backend/core/collector_manager.py:214:            container_id=container_id,
CORE    backend/core/collector_manager.py:222:        return self._convert_collection_result(
CORE    backend/core/collector_manager.py:224:            result
LAB     backend/core/collector_manager.py:228:    # WORKER LOG INSPECTION
LAB     backend/core/collector_manager.py:231:    def _execute_worker_logs(self, test_id, target):
ADAPTER backend/core/collector_manager.py:233:        container_id = self._get_container_id(target)
ADAPTER backend/core/collector_manager.py:235:        if container_id is None:
CORE    backend/core/collector_manager.py:236:            return self._result(
CORE    backend/core/collector_manager.py:242:        result = self.collection_orchestrator.collect_on_demand(
ADAPTER backend/core/collector_manager.py:244:            container_id=container_id,
CORE    backend/core/collector_manager.py:250:        return self._convert_collection_result(
CORE    backend/core/collector_manager.py:252:            result
CORE    backend/core/collector_manager.py:256:    # COLLECTION RESULT NORMALIZATION
CORE    backend/core/collector_manager.py:259:    def _convert_collection_result(self, test_id, result):
CORE    backend/core/collector_manager.py:261:        if not isinstance(result, dict):
CORE    backend/core/collector_manager.py:262:            return self._result(
CORE    backend/core/collector_manager.py:265:                error="Invalid collection result"
CORE    backend/core/collector_manager.py:268:        errors = result.get("errors") or {}
CORE    backend/core/collector_manager.py:269:        data = result.get("data")
CORE    backend/core/collector_manager.py:272:            return self._result(
CORE    backend/core/collector_manager.py:280:            return self._result(
CORE    backend/core/collector_manager.py:287:            return self._result(
CORE    backend/core/collector_manager.py:297:        return self._result(
CORE    backend/core/collector_manager.py:304:    # STANDARD RESULT
CORE    backend/core/collector_manager.py:307:    def _result(self, test_id, status, data=None, error=None):
CORE    backend/core/collector_manager.py:309:        result = {
CORE    backend/core/collector_manager.py:316:            result["error"] = error
CORE    backend/core/collector_manager.py:318:        return result
LAB     backend/core/collector_manager.py:334:        if (binding.get("provider") != "docker" or binding.get("operation") not in ("container_process_state", "worker_to_redis_tcp")
ADAPTER backend/core/collector_manager.py:335:                or not valid_container_id(binding.get("container_id"))
ADAPTER backend/core/collector_manager.py:336:                or not valid_container_name(binding.get("container_name"))
LAB     backend/core/collector_manager.py:339:        if binding["operation"] == "worker_to_redis_tcp" and not valid_probe_config(binding):
ADAPTER backend/core/collector_manager.py:357:        cid, name = target.get("container_id"), target.get("container_name")
ADAPTER backend/core/collector_manager.py:360:        return ((cid is None or (valid_container_id(cid) and cid == identity.get("container_id")))
ADAPTER backend/core/collector_manager.py:361:                and (name is None or (valid_container_name(name) and name == identity.get("container_name"))))
CORE    backend/core/collector_manager.py:372:            return self._result(None, "unavailable", error="Invalid test identifier")
CORE    backend/core/collector_manager.py:373:        if not isinstance(self.catalogue, LoadedCatalogues) or not self.catalogue.research_mode:
CORE    backend/core/collector_manager.py:374:            return self._result(test_id, "unavailable", error="Verification requires explicit loaded research catalogues")
LAB     backend/core/collector_manager.py:377:        if (test_id != "redis_runtime_state" or not isinstance(original, dict)
LAB     backend/core/collector_manager.py:382:            return self._result(test_id, "unavailable", error="Only the Redis runtime operation can be verified in Phase 2A")
ADAPTER backend/core/collector_manager.py:383:        if not isinstance(target, dict) or not any(target.get(k) for k in ("container_id", "container_name")):
CORE    backend/core/collector_manager.py:384:            return self._result(test_id, "unavailable", error="Explicit Docker target required")
CORE    backend/core/collector_manager.py:386:            result = self._execute_runtime_state(test_id, target)
CORE    backend/core/collector_manager.py:387:            if result.get("status") != "completed":
CORE    backend/core/collector_manager.py:388:                return result
CORE    backend/core/collector_manager.py:389:            identity = result.get("target", {})
CORE    backend/core/collector_manager.py:391:                return self._result(test_id, "failed", error="Provider target identity mismatch")
CORE    backend/core/collector_manager.py:392:            if result.get("data", {}).get("status") not in ("running", "exited", "restarting"):
CORE    backend/core/collector_manager.py:393:                return self._result(test_id, "unavailable", error="Docker state has no validated runtime outcome mapping")
CORE    backend/core/collector_manager.py:395:                       **identity, "verified_at": result.get("observed_at"),
CORE    backend/core/collector_manager.py:396:                       "docker_endpoint": result.get("docker_endpoint"), "freshness_max_seconds": 15}
CORE    backend/core/collector_manager.py:398:                return self._result(test_id, "failed", error="Provider returned malformed binding evidence")
CORE    backend/core/collector_manager.py:401:                return {**result, "status": "unavailable", "error": "Stale or future binding evidence"}
CORE    backend/core/collector_manager.py:402:            if (result.get("source") != "docker" or result.get("error") or result.get("errors")
ADAPTER backend/core/collector_manager.py:403:                    or result["data"].get("id") != identity.get("container_id")
ADAPTER backend/core/collector_manager.py:404:                    or result["data"].get("name") != identity.get("container_name")
ADAPTER backend/core/collector_manager.py:405:                    or result.get("target_identifier") != "docker:" + identity["container_id"]):
CORE    backend/core/collector_manager.py:406:                return {**result, "status": "failed", "error": "Inconsistent provider binding evidence"}
CORE    backend/core/collector_manager.py:412:            return {**result, "binding": deepcopy(binding), "verification_scope": "process-local research only"}
CORE    backend/core/collector_manager.py:414:            return self._result(test_id, "failed", error=str(error))
LAB     backend/core/collector_manager.py:430:            result = provider.probe_worker_redis(
ADAPTER backend/core/collector_manager.py:431:                container_id=target.get('container_id'), container_name=target.get('container_name'),
CORE    backend/core/collector_manager.py:433:            return {**result, 'test_id': test_id}
CORE    backend/core/collector_manager.py:435:            return {**self._result(test_id, 'failed', error=str(error)),
CORE    backend/core/collector_manager.py:440:    def _connectivity_result_matches(result, binding):
CORE    backend/core/collector_manager.py:441:        data, payload = result.get('data'), result.get('probe_result')
LAB     backend/core/collector_manager.py:444:        endpoint = {'host': binding['redis_host'], 'port': binding['redis_port']}
CORE    backend/core/collector_manager.py:445:        return (result.get('probe_config') == {key: binding[key] for key in CONFIG_KEYS}
ADAPTER backend/core/collector_manager.py:446:                and result.get('namespace') == 'container:' + binding['container_id']
ADAPTER backend/core/collector_manager.py:447:                and result.get('helper_image') == binding['helper_image']
CORE    backend/core/collector_manager.py:448:                and result.get('helper_removed') is True
CORE    backend/core/collector_manager.py:450:                and payload.get('protocol') == 'infrasage-tcp-v1'
CORE    backend/core/collector_manager.py:451:                and payload.get('request_id') == result.get('request_id')
LAB     backend/core/collector_manager.py:452:                and payload.get('worker_id') == binding['container_id']
CORE    backend/core/collector_manager.py:456:                and payload.get('observed_at') == result.get('observed_at'))
LAB     backend/core/collector_manager.py:458:    def verify_connectivity_binding(self, test, target, *, redis_host, redis_port,
ADAPTER backend/core/collector_manager.py:459:                                    connection_timeout=1.0, execution_deadline=8.0, helper_image,
LAB     backend/core/collector_manager.py:467:        if test_id != 'worker_redis_connectivity':
LAB     backend/core/collector_manager.py:468:            return self._result(None, 'unavailable', error='Only worker_redis_connectivity can use this verification')
CORE    backend/core/collector_manager.py:470:        if not isinstance(self.catalogue, LoadedCatalogues) or not self.catalogue.research_mode:
CORE    backend/core/collector_manager.py:471:            return self._result(test_id, 'unavailable', error='Explicit research catalogues required')
LAB     backend/core/collector_manager.py:475:                or original['execution'].get('logical_operation') != 'worker_to_redis_tcp'
CORE    backend/core/collector_manager.py:477:            return self._result(test_id, 'unavailable', error='Unsupported catalogue operation or research availability')
LAB     backend/core/collector_manager.py:478:        config = dict(redis_host=redis_host, redis_port=redis_port, connection_timeout=connection_timeout,
ADAPTER backend/core/collector_manager.py:479:                      execution_deadline=execution_deadline, helper_image=helper_image)
LAB     backend/core/collector_manager.py:482:            return self._result(test_id, 'unavailable', error='Invalid explicit worker, Redis endpoint or probe configuration')
CORE    backend/core/collector_manager.py:483:        result = self._execute_connectivity(test_id, target, config, deadline_at=_deadline_at)
CORE    backend/core/collector_manager.py:484:        if result.get('status') != 'completed':
CORE    backend/core/collector_manager.py:485:            return result
CORE    backend/core/collector_manager.py:486:        identity = result.get('target', {})
LAB     backend/core/collector_manager.py:487:        binding = {'provider': 'docker', 'operation': 'worker_to_redis_tcp', **identity, **config,
CORE    backend/core/collector_manager.py:488:                   'docker_endpoint': result.get('docker_endpoint'), 'verified_at': result.get('observed_at'),
CORE    backend/core/collector_manager.py:491:                or not self._connectivity_result_matches(result, binding)
CORE    backend/core/collector_manager.py:492:                or result.get('source') != 'docker' or result.get('error') or result.get('errors')
ADAPTER backend/core/collector_manager.py:493:                or result.get('target_identifier') != 'docker:' + binding.get('container_id', '')
ADAPTER backend/core/collector_manager.py:494:                or result.get('data', {}).get('id') != binding.get('container_id')
ADAPTER backend/core/collector_manager.py:495:                or result.get('data', {}).get('name') != binding.get('container_name')):
CORE    backend/core/collector_manager.py:496:            return {**result, 'status': 'failed', 'error': 'Malformed probe verification evidence'}
CORE    backend/core/collector_manager.py:499:            return {**result, 'status': 'unavailable', 'error': 'Stale probe verification evidence'}
CORE    backend/core/collector_manager.py:505:        return {**result, 'binding': deepcopy(binding), 'verification_scope': 'process-local research only'}
LAB     backend/core/collector_manager.py:510:        operations = {'redis_runtime_state': 'container_process_state',
LAB     backend/core/collector_manager.py:511:                      'worker_redis_connectivity': 'worker_to_redis_tcp'}
CORE    backend/core/collector_manager.py:514:        if (not isinstance(test_id, str) or test_id not in operations or not isinstance(self.catalogue, LoadedCatalogues)
CORE    backend/core/collector_manager.py:516:            return answer(False, 'unsupported test or missing research catalogues')
LAB     backend/core/collector_manager.py:525:        if test_id == 'worker_redis_connectivity' and not valid_probe_config(probe_config):
LAB     backend/core/collector_manager.py:526:            return answer(False, 'missing or invalid worker endpoint/helper/budgets')
LAB     backend/core/collector_manager.py:527:        if test_id == 'worker_redis_connectivity' and any(
LAB     backend/core/collector_manager.py:533:        if test_id == 'worker_redis_connectivity' and deadline_seconds < probe_config['execution_deadline']:
LAB     backend/core/collector_manager.py:534:            return answer(False, 'insufficient deadline for configured worker probe')
CORE    backend/core/collector_manager.py:538:        """One selected diagnostic action. Verification evidence IS its result.
CORE    backend/core/collector_manager.py:547:            return {**self._result(test_id, 'unavailable', error=capability['reason']),
LAB     backend/core/collector_manager.py:560:            if test_id == 'redis_runtime_state':
CORE    backend/core/collector_manager.py:561:                result = self.verify_runtime_binding(test, target)
CORE    backend/core/collector_manager.py:563:                result = self.verify_connectivity_binding(test, target, **probe_config,
CORE    backend/core/collector_manager.py:567:                result = {**result, 'status': 'failed', 'error': 'Selected diagnostic exceeded its execution deadline'}
CORE    backend/core/collector_manager.py:568:            return {**result, 'diagnostic_actions': 1, 'action_phase': 'binding_verification_with_evidence',
CORE    backend/core/collector_manager.py:572:            return {**self._result(test_id, 'failed', error=str(error)), 'diagnostic_actions': 1,
LAB     backend/diagnosis/catalogues/tests.yaml:2:catalogue_id: voting-app-bootstrap-tests
LAB     backend/diagnosis/catalogues/tests.yaml:5:assumption_policy: All tests are modelable; Netdata capabilities are assumed only for simulation; do not execute
LAB     backend/diagnosis/catalogues/tests.yaml:8:  redis_runtime_state:
LAB     backend/diagnosis/catalogues/tests.yaml:9:    description: Docker container/process state, via verified Netdata capability or Docker fallback
LAB     backend/diagnosis/catalogues/tests.yaml:10:    component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:12:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:13:      component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:14:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:36:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:37:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:38:    evidence_group: redis_state
LAB     backend/diagnosis/catalogues/tests.yaml:40:  redis_service_health:
LAB     backend/diagnosis/catalogues/tests.yaml:41:    description: Redis availability/health from configured integration
LAB     backend/diagnosis/catalogues/tests.yaml:42:    component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:44:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:45:      component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:46:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:49:      logical_operation: redis_health_status
LAB     backend/diagnosis/catalogues/tests.yaml:68:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:69:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:70:    evidence_group: redis_health
LAB     backend/diagnosis/catalogues/tests.yaml:72:  worker_runtime_state:
LAB     backend/diagnosis/catalogues/tests.yaml:73:    description: Worker container state
LAB     backend/diagnosis/catalogues/tests.yaml:74:    component: worker
LAB     backend/diagnosis/catalogues/tests.yaml:76:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:77:      component: worker
LAB     backend/diagnosis/catalogues/tests.yaml:78:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:100:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:101:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:102:    evidence_group: worker_state
LAB     backend/diagnosis/catalogues/tests.yaml:104:  postgres_runtime_state:
LAB     backend/diagnosis/catalogues/tests.yaml:105:    description: PostgreSQL container/process state
LAB     backend/diagnosis/catalogues/tests.yaml:108:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:110:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:132:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:133:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:134:    evidence_group: postgres_state
LAB     backend/diagnosis/catalogues/tests.yaml:136:  postgres_service_health:
LAB     backend/diagnosis/catalogues/tests.yaml:137:    description: PostgreSQL connection and health indicators
LAB     backend/diagnosis/catalogues/tests.yaml:140:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:142:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:145:      logical_operation: postgres_health_status
LAB     backend/diagnosis/catalogues/tests.yaml:164:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:165:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:168:  worker_redis_connectivity:
LAB     backend/diagnosis/catalogues/tests.yaml:169:    description: Connectivity tested specifically from worker context to Redis
LAB     backend/diagnosis/catalogues/tests.yaml:172:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:177:      logical_operation: worker_to_redis_tcp
LAB     backend/diagnosis/catalogues/tests.yaml:196:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:198:    evidence_group: worker_redis_connectivity
LAB     backend/diagnosis/catalogues/tests.yaml:200:  worker_postgres_connectivity:
LAB     backend/diagnosis/catalogues/tests.yaml:201:    description: Connectivity tested specifically from worker context to PostgreSQL
LAB     backend/diagnosis/catalogues/tests.yaml:204:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:209:      logical_operation: worker_to_postgres_tcp
LAB     backend/diagnosis/catalogues/tests.yaml:228:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:230:    evidence_group: worker_postgres_connectivity
LAB     backend/diagnosis/catalogues/tests.yaml:232:  worker_redis_endpoint:
LAB     backend/diagnosis/catalogues/tests.yaml:233:    description: Compare configured Redis endpoint to service discovery
LAB     backend/diagnosis/catalogues/tests.yaml:236:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:241:      logical_operation: inspect_worker_redis_endpoint
LAB     backend/diagnosis/catalogues/tests.yaml:259:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:261:    evidence_group: worker_redis_endpoint
LAB     backend/diagnosis/catalogues/tests.yaml:263:  worker_postgres_endpoint:
LAB     backend/diagnosis/catalogues/tests.yaml:264:    description: Compare configured PostgreSQL endpoint to service discovery
LAB     backend/diagnosis/catalogues/tests.yaml:267:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:272:      logical_operation: inspect_worker_db_endpoint
LAB     backend/diagnosis/catalogues/tests.yaml:290:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:292:    evidence_group: worker_postgres_endpoint
LAB     backend/diagnosis/catalogues/tests.yaml:294:  host_cpu_pressure:
LAB     backend/diagnosis/catalogues/tests.yaml:298:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:300:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:319:      metric: netdata.system.cpu.activity_percent
LAB     backend/diagnosis/catalogues/tests.yaml:323:        Sum these disjoint Linux Netdata system.cpu chart percentages, excluding
LAB     backend/diagnosis/catalogues/tests.yaml:324:        iowait and idle. Netdata proc.plugin subtracts guest/guest_nice from
LAB     backend/diagnosis/catalogues/tests.yaml:325:        user/nice before charting; do not apply this formula to raw /proc/stat.
LAB     backend/diagnosis/catalogues/tests.yaml:326:      semantics_source: https://github.com/netdata/netdata/blob/master/src/collectors/proc.plugin/proc_stat.c
LAB     backend/diagnosis/catalogues/tests.yaml:340:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:341:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:342:    evidence_group: host_cpu_pressure
LAB     backend/diagnosis/catalogues/tests.yaml:348:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:350:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:372:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:373:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:380:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:382:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:404:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:405:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:408:  vote_http_check:
LAB     backend/diagnosis/catalogues/tests.yaml:409:    description: Configured HTTP check for vote frontend
LAB     backend/diagnosis/catalogues/tests.yaml:410:    component: vote
LAB     backend/diagnosis/catalogues/tests.yaml:412:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:413:      component: vote
LAB     backend/diagnosis/catalogues/tests.yaml:414:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:417:      logical_operation: vote_http_health
LAB     backend/diagnosis/catalogues/tests.yaml:436:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:437:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:438:    evidence_group: vote_http_check
LAB     backend/diagnosis/catalogues/tests.yaml:440:  result_http_check:
LAB     backend/diagnosis/catalogues/tests.yaml:441:    description: Configured HTTP check for results frontend
LAB     backend/diagnosis/catalogues/tests.yaml:442:    component: result
LAB     backend/diagnosis/catalogues/tests.yaml:444:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:445:      component: result
LAB     backend/diagnosis/catalogues/tests.yaml:446:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:449:      logical_operation: result_http_health
LAB     backend/diagnosis/catalogues/tests.yaml:468:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:469:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:470:    evidence_group: result_http_check
LAB     backend/diagnosis/catalogues/tests.yaml:472:  vote_to_redis_connectivity:
LAB     backend/diagnosis/catalogues/tests.yaml:473:    description: Connectivity from vote frontend to Redis
LAB     backend/diagnosis/catalogues/tests.yaml:476:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:481:      logical_operation: vote_to_redis_tcp
LAB     backend/diagnosis/catalogues/tests.yaml:500:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:502:    evidence_group: vote_to_redis_connectivity
LAB     backend/diagnosis/catalogues/tests.yaml:504:  result_postgres_connectivity:
LAB     backend/diagnosis/catalogues/tests.yaml:505:    description: Connectivity from result frontend to database
LAB     backend/diagnosis/catalogues/tests.yaml:508:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:513:      logical_operation: result_to_postgres_tcp
LAB     backend/diagnosis/catalogues/tests.yaml:532:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:534:    evidence_group: result_postgres_connectivity
LAB     backend/diagnosis/catalogues/tests.yaml:536:  redis_restart_activity:
LAB     backend/diagnosis/catalogues/tests.yaml:538:    component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:540:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:541:      component: redis
LAB     backend/diagnosis/catalogues/tests.yaml:542:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:564:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:565:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:566:    evidence_group: redis_state
LAB     backend/diagnosis/catalogues/tests.yaml:568:  worker_error_signature:
LAB     backend/diagnosis/catalogues/tests.yaml:570:    component: worker
LAB     backend/diagnosis/catalogues/tests.yaml:572:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:573:      component: worker
LAB     backend/diagnosis/catalogues/tests.yaml:577:      logical_operation: read_bounded_worker_logs
LAB     backend/diagnosis/catalogues/tests.yaml:583:    - redis_error
LAB     backend/diagnosis/catalogues/tests.yaml:584:    - postgres_error
LAB     backend/diagnosis/catalogues/tests.yaml:597:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:599:    evidence_group: worker_error_signature
LAB     backend/diagnosis/catalogues/tests.yaml:601:  postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/tests.yaml:602:    description: PostgreSQL connection utilization, configured integration
LAB     backend/diagnosis/catalogues/tests.yaml:605:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:607:    provider: netdata
LAB     backend/diagnosis/catalogues/tests.yaml:610:      logical_operation: postgres_connections
LAB     backend/diagnosis/catalogues/tests.yaml:629:    - netdata_agent
LAB     backend/diagnosis/catalogues/tests.yaml:630:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:633:  voting_e2e_consistency:
LAB     backend/diagnosis/catalogues/tests.yaml:634:    description: Sandbox-only synthetic vote lifecycle, may mutate application state
LAB     backend/diagnosis/catalogues/tests.yaml:637:      application: voting-app
LAB     backend/diagnosis/catalogues/tests.yaml:642:      logical_operation: synthetic_vote_roundtrip
LAB     backend/diagnosis/catalogues/tests.yaml:661:    - voting_app_topology
LAB     backend/diagnosis/catalogues/tests.yaml:663:    evidence_group: voting_e2e_consistency
LAB     backend/diagnosis/catalogues/knowledge.yaml:2:catalogue_id: voting-app-bootstrap
LAB     backend/diagnosis/catalogues/knowledge.yaml:6:  application: docker-example-voting-app
LAB     backend/diagnosis/catalogues/knowledge.yaml:10:  - vote
LAB     backend/diagnosis/catalogues/knowledge.yaml:11:  - redis
LAB     backend/diagnosis/catalogues/knowledge.yaml:12:  - worker
LAB     backend/diagnosis/catalogues/knowledge.yaml:14:  - result
LAB     backend/diagnosis/catalogues/knowledge.yaml:20:- The selected metrics are candidates based on open-source documentation and topology, not a verified live Netdata
LAB     backend/diagnosis/catalogues/knowledge.yaml:23:  voting_app: https://github.com/dockersamples/example-voting-app
LAB     backend/diagnosis/catalogues/knowledge.yaml:24:  netdata: https://learn.netdata.cloud/docs/live-view
LAB     backend/diagnosis/catalogues/knowledge.yaml:25:  prometheus_alerts: https://github.com/samber/awesome-prometheus-alerts
LAB     backend/diagnosis/catalogues/knowledge.yaml:26:  prometheus_rules: https://github.com/samber/awesome-prometheus-alerts/blob/master/_data/rules.yml
LAB     backend/diagnosis/catalogues/knowledge.yaml:28:  redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:29:    component: redis
LAB     backend/diagnosis/catalogues/knowledge.yaml:30:    description: Redis container or service stopped
LAB     backend/diagnosis/catalogues/knowledge.yaml:36:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:37:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:39:  redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:40:    component: redis
LAB     backend/diagnosis/catalogues/knowledge.yaml:41:    description: Redis running but degraded/unresponsive
LAB     backend/diagnosis/catalogues/knowledge.yaml:47:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:48:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:50:  worker_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:51:    component: worker
LAB     backend/diagnosis/catalogues/knowledge.yaml:52:    description: Vote worker process/container stopped
LAB     backend/diagnosis/catalogues/knowledge.yaml:58:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:59:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:61:  postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:63:    description: PostgreSQL container or service stopped
LAB     backend/diagnosis/catalogues/knowledge.yaml:69:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:70:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:72:  postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:74:    description: Database connections exhausted or heavily saturated
LAB     backend/diagnosis/catalogues/knowledge.yaml:75:    category: database
LAB     backend/diagnosis/catalogues/knowledge.yaml:80:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:81:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:83:  worker_redis_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:85:    description: Worker cannot reach Redis despite Redis running
LAB     backend/diagnosis/catalogues/knowledge.yaml:91:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:92:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:94:  worker_postgres_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:96:    description: Worker cannot reach PostgreSQL despite DB running
LAB     backend/diagnosis/catalogues/knowledge.yaml:102:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:103:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:105:  worker_redis_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:107:    description: Worker configured with incorrect Redis endpoint
LAB     backend/diagnosis/catalogues/knowledge.yaml:113:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:114:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:116:  worker_postgres_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:118:    description: Worker configured with incorrect DB endpoint
LAB     backend/diagnosis/catalogues/knowledge.yaml:124:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:125:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:135:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:136:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:146:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:147:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:157:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:158:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:160:  vote_frontend_unavailable:
LAB     backend/diagnosis/catalogues/knowledge.yaml:161:    component: vote
LAB     backend/diagnosis/catalogues/knowledge.yaml:162:    description: Vote frontend unavailable independent of downstream services
LAB     backend/diagnosis/catalogues/knowledge.yaml:168:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:169:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:171:  result_frontend_unavailable:
LAB     backend/diagnosis/catalogues/knowledge.yaml:172:    component: result
LAB     backend/diagnosis/catalogues/knowledge.yaml:173:    description: Result frontend unavailable independent of downstream services
LAB     backend/diagnosis/catalogues/knowledge.yaml:179:    - voting_app_topology
LAB     backend/diagnosis/catalogues/knowledge.yaml:180:    - netdata_observability_patterns
LAB     backend/diagnosis/catalogues/knowledge.yaml:182:  other_unknown:
LAB     backend/diagnosis/catalogues/knowledge.yaml:192:- test_id: redis_runtime_state
LAB     backend/diagnosis/catalogues/knowledge.yaml:194:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:199:- test_id: redis_service_health
LAB     backend/diagnosis/catalogues/knowledge.yaml:201:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:204:    redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:215:- test_id: worker_runtime_state
LAB     backend/diagnosis/catalogues/knowledge.yaml:217:    worker_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:222:- test_id: postgres_runtime_state
LAB     backend/diagnosis/catalogues/knowledge.yaml:224:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:229:- test_id: postgres_service_health
LAB     backend/diagnosis/catalogues/knowledge.yaml:231:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:234:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:248:- test_id: worker_redis_connectivity
LAB     backend/diagnosis/catalogues/knowledge.yaml:250:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:253:    redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:256:    worker_redis_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:259:    worker_redis_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:264:- test_id: worker_postgres_connectivity
LAB     backend/diagnosis/catalogues/knowledge.yaml:266:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:269:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:272:    worker_postgres_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:275:    worker_postgres_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:280:- test_id: worker_redis_endpoint
LAB     backend/diagnosis/catalogues/knowledge.yaml:282:    worker_redis_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:287:- test_id: worker_postgres_endpoint
LAB     backend/diagnosis/catalogues/knowledge.yaml:289:    worker_postgres_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:294:- test_id: host_cpu_pressure
LAB     backend/diagnosis/catalogues/knowledge.yaml:315:- test_id: vote_http_check
LAB     backend/diagnosis/catalogues/knowledge.yaml:320:    vote_frontend_unavailable:
LAB     backend/diagnosis/catalogues/knowledge.yaml:325:- test_id: result_http_check
LAB     backend/diagnosis/catalogues/knowledge.yaml:327:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:333:    result_frontend_unavailable:
LAB     backend/diagnosis/catalogues/knowledge.yaml:338:- test_id: vote_to_redis_connectivity
LAB     backend/diagnosis/catalogues/knowledge.yaml:340:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:343:    redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:348:- test_id: result_postgres_connectivity
LAB     backend/diagnosis/catalogues/knowledge.yaml:350:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:353:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:358:- test_id: worker_error_signature
LAB     backend/diagnosis/catalogues/knowledge.yaml:360:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:361:      supports: redis_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:363:    redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:364:      supports: redis_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:366:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:367:      supports: postgres_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:369:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:370:      supports: postgres_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:372:    worker_redis_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:373:      supports: redis_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:375:    worker_postgres_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:376:      supports: postgres_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:378:    worker_redis_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:379:      supports: redis_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:381:    worker_postgres_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:382:      supports: postgres_error
LAB     backend/diagnosis/catalogues/knowledge.yaml:386:- test_id: postgres_connection_saturation
LAB     backend/diagnosis/catalogues/knowledge.yaml:388:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:396:- test_id: voting_e2e_consistency
LAB     backend/diagnosis/catalogues/knowledge.yaml:398:    redis_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:401:    redis_service_degraded:
LAB     backend/diagnosis/catalogues/knowledge.yaml:404:    worker_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:407:    postgres_process_stopped:
LAB     backend/diagnosis/catalogues/knowledge.yaml:410:    postgres_connection_saturation:
LAB     backend/diagnosis/catalogues/knowledge.yaml:413:    worker_redis_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:416:    worker_postgres_network_failure:
LAB     backend/diagnosis/catalogues/knowledge.yaml:419:    worker_redis_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:422:    worker_postgres_endpoint_wrong:
LAB     backend/diagnosis/catalogues/knowledge.yaml:434:    vote_frontend_unavailable:
LAB     backend/diagnosis/catalogues/knowledge.yaml:437:    result_frontend_unavailable:
ADAPTER backend/collectors/docker_events.py:17:        container_id=None,
ADAPTER backend/collectors/docker_events.py:26:            container_id (str | None): Nom ou ID du conteneur.
ADAPTER backend/collectors/docker_events.py:35:        if container_id is not None and (
ADAPTER backend/collectors/docker_events.py:36:            not isinstance(container_id, str)
ADAPTER backend/collectors/docker_events.py:37:            or not container_id.strip()
ADAPTER backend/collectors/docker_events.py:79:        if container_id is not None:
ADAPTER backend/collectors/docker_events.py:80:            filters["container"] = container_id
ADAPTER backend/collectors/docker_events.py:105:                    "container_id": container_id,
ADAPTER backend/collectors/tcp_probe.py:17:CONFIG_KEYS = ('redis_host', 'redis_port', 'connection_timeout', 'execution_deadline', 'helper_image')
ADAPTER backend/collectors/tcp_probe.py:22:    return hashlib.sha256(Path(__file__).with_name('tcp_probe_helper.py').read_bytes()).hexdigest()
ADAPTER backend/collectors/tcp_probe.py:28:    host = config.get('redis_host')
ADAPTER backend/collectors/tcp_probe.py:37:    port, timeout, deadline = (config.get(k) for k in ('redis_port', 'connection_timeout', 'execution_deadline'))
ADAPTER backend/collectors/tcp_probe.py:45:            and isinstance(config.get('helper_image'), str)
ADAPTER backend/collectors/tcp_probe.py:46:            and re.fullmatch(r'sha256:[0-9a-f]{64}', config['helper_image']) is not None)
ADAPTER backend/collectors/tcp_probe.py:49:def run_worker_probe(collector, target, config, *, deadline_at=None):
ADAPTER backend/collectors/tcp_probe.py:67:    helper_name = 'infrasage-tcp-' + uuid.uuid4().hex
CORE    backend/collectors/tcp_probe.py:68:    result = {'source': 'docker', 'status': 'failed', 'data': None, 'observed_at': None,
CORE    backend/collectors/tcp_probe.py:81:            result.update(status='unavailable', error='Invalid endpoint, timeout, deadline or pinned helper image')
CORE    backend/collectors/tcp_probe.py:82:            return result
CORE    backend/collectors/tcp_probe.py:84:        result.update({key: inspection[key] for key in ('target', 'target_identifier') if key in inspection})
ADAPTER backend/collectors/tcp_probe.py:86:            result.update(status=inspection['status'], error=inspection.get('error', 'Worker unavailable'))
CORE    backend/collectors/tcp_probe.py:87:            return result
ADAPTER backend/collectors/tcp_probe.py:89:            result.update(status='unavailable', error='Worker container is not running')
CORE    backend/collectors/tcp_probe.py:90:            return result
ADAPTER backend/collectors/tcp_probe.py:91:        worker_id = inspection['target']['container_id']
ADAPTER backend/collectors/tcp_probe.py:92:        image = call(client.images.get, config['helper_image'])
ADAPTER backend/collectors/tcp_probe.py:94:        if (image.id != config['helper_image'] or labels.get('org.infrasage.tcp-probe') != 'v1'
ADAPTER backend/collectors/tcp_probe.py:95:                or labels.get('org.infrasage.tcp-probe.sha256') != helper_source_sha()):
CORE    backend/collectors/tcp_probe.py:96:            result.update(status='unavailable', error='Local helper image is not the configured probe build')
CORE    backend/collectors/tcp_probe.py:97:            return result
CORE    backend/collectors/tcp_probe.py:99:        result['request_id'] = request_id
ADAPTER backend/collectors/tcp_probe.py:100:        request = {**config, 'worker_id': worker_id, 'request_id': request_id,
ADAPTER backend/collectors/tcp_probe.py:103:                      entrypoint=['python3', '-I', '/opt/infrasage-tcp-probe.py'],
ADAPTER backend/collectors/tcp_probe.py:104:                      name=helper_name, network_mode='container:' + worker_id,
ADAPTER backend/collectors/tcp_probe.py:108:                      labels={'org.infrasage.tcp-probe.helper': request_id},
ADAPTER backend/collectors/tcp_probe.py:110:        result['helper_id'] = helper.id
ADAPTER backend/collectors/tcp_probe.py:111:        if helper.id == worker_id:
ADAPTER backend/collectors/tcp_probe.py:113:            raise RuntimeError('Docker returned the worker as the helper identity')
ADAPTER backend/collectors/tcp_probe.py:115:        if (helper.attrs.get('HostConfig', {}).get('NetworkMode') != 'container:' + worker_id
ADAPTER backend/collectors/tcp_probe.py:117:            raise RuntimeError('Helper image or worker network namespace mismatch')
CORE    backend/collectors/tcp_probe.py:122:            raise RuntimeError('Missing or oversized probe result')
ADAPTER backend/collectors/tcp_probe.py:125:                or payload.get('request_id') != request_id or payload.get('worker_id') != worker_id
ADAPTER backend/collectors/tcp_probe.py:126:                or payload.get('endpoint') != {'host': config['redis_host'], 'port': config['redis_port']}):
CORE    backend/collectors/tcp_probe.py:127:            raise RuntimeError('Malformed or mismatched helper result')
CORE    backend/collectors/tcp_probe.py:128:        result['probe_result'] = payload
CORE    backend/collectors/tcp_probe.py:131:            raise RuntimeError(payload.get('error', 'Probe failed without a valid socket result'))
ADAPTER backend/collectors/tcp_probe.py:140:        # The worker must still be the same running target after the socket attempt.
ADAPTER backend/collectors/tcp_probe.py:141:        after = call(collector.inspect_runtime, container_id=worker_id)
ADAPTER backend/collectors/tcp_probe.py:144:            raise RuntimeError('Worker changed or became unavailable during probe')
CORE    backend/collectors/tcp_probe.py:145:        result.update(status='completed', observed_at=payload['observed_at'],
ADAPTER backend/collectors/tcp_probe.py:146:                      namespace='container:' + worker_id, helper_image=image.id,
ADAPTER backend/collectors/tcp_probe.py:147:                      data={'id': worker_id, 'name': inspection['target']['container_name'],
CORE    backend/collectors/tcp_probe.py:149:        return result
CORE    backend/collectors/tcp_probe.py:151:        result.update(status='failed' if 'request_id' in locals() else 'unavailable', error=f'Docker target or local helper image unavailable: {error}')
CORE    backend/collectors/tcp_probe.py:152:        return result
CORE    backend/collectors/tcp_probe.py:154:        result.update(status='failed', error=f'Probe execution failed: {error}')
CORE    backend/collectors/tcp_probe.py:155:        return result
ADAPTER backend/collectors/tcp_probe.py:159:            # an orphaned create can still be cleaned up. Never touch the worker.
ADAPTER backend/collectors/tcp_probe.py:160:            if helper is None and result.get('helper_id') is None and 'request_id' in locals():
ADAPTER backend/collectors/tcp_probe.py:163:                    if (candidate.id == worker_id or candidate.attrs.get('Config', {}).get('Labels', {}).get(
ADAPTER backend/collectors/tcp_probe.py:164:                            'org.infrasage.tcp-probe.helper') != request_id):
ADAPTER backend/collectors/tcp_probe.py:171:                result['helper_removed'] = True
CORE    backend/collectors/tcp_probe.py:173:            result['execution_error'] = result.get('error')
CORE    backend/collectors/tcp_probe.py:174:            result.update(status='failed', cleanup_error=str(error),
CORE    backend/collectors/tcp_probe.py:178:            result['retrieved_at'] = datetime.now(timezone.utc).isoformat()
CORE    backend/collectors/tcp_probe.py:179:            result['duration_seconds'] = time.monotonic() - start
LAB     backend/diagnosis/catalogues/probabilities.json:3:  "model_id": "voting-app-synthetic-bootstrap",
LAB     backend/diagnosis/catalogues/probabilities.json:21:    "redis_process_stopped": 0.099009901,
LAB     backend/diagnosis/catalogues/probabilities.json:22:    "redis_service_degraded": 0.069306931,
LAB     backend/diagnosis/catalogues/probabilities.json:23:    "worker_process_stopped": 0.089108911,
LAB     backend/diagnosis/catalogues/probabilities.json:24:    "postgres_process_stopped": 0.089108911,
LAB     backend/diagnosis/catalogues/probabilities.json:25:    "postgres_connection_saturation": 0.059405941,
LAB     backend/diagnosis/catalogues/probabilities.json:26:    "worker_redis_network_failure": 0.069306931,
LAB     backend/diagnosis/catalogues/probabilities.json:27:    "worker_postgres_network_failure": 0.069306931,
LAB     backend/diagnosis/catalogues/probabilities.json:28:    "worker_redis_endpoint_wrong": 0.04950495,
LAB     backend/diagnosis/catalogues/probabilities.json:29:    "worker_postgres_endpoint_wrong": 0.04950495,
LAB     backend/diagnosis/catalogues/probabilities.json:33:    "vote_frontend_unavailable": 0.04950495,
LAB     backend/diagnosis/catalogues/probabilities.json:34:    "result_frontend_unavailable": 0.04950495,
LAB     backend/diagnosis/catalogues/probabilities.json:35:    "other_unknown": 0.089108911
LAB     backend/diagnosis/catalogues/probabilities.json:38:    "redis_runtime_state": {
LAB     backend/diagnosis/catalogues/probabilities.json:39:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:44:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:49:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:54:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:59:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:64:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:69:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:74:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:79:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:99:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:104:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:109:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:115:    "redis_service_health": {
LAB     backend/diagnosis/catalogues/probabilities.json:116:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:121:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:126:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:131:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:136:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:141:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:146:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:151:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:156:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:176:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:181:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:186:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:192:    "worker_runtime_state": {
LAB     backend/diagnosis/catalogues/probabilities.json:193:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:198:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:203:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:208:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:213:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:218:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:223:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:228:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:233:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:253:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:258:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:263:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:269:    "postgres_runtime_state": {
LAB     backend/diagnosis/catalogues/probabilities.json:270:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:275:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:280:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:285:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:290:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:295:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:300:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:305:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:310:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:330:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:335:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:340:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:346:    "postgres_service_health": {
LAB     backend/diagnosis/catalogues/probabilities.json:347:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:352:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:357:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:362:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:367:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:372:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:377:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:382:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:387:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:407:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:412:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:417:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:423:    "worker_redis_connectivity": {
LAB     backend/diagnosis/catalogues/probabilities.json:424:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:429:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:434:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:439:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:444:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:449:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:454:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:459:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:464:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:484:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:489:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:494:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:500:    "worker_postgres_connectivity": {
LAB     backend/diagnosis/catalogues/probabilities.json:501:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:506:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:511:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:516:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:521:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:526:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:531:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:536:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:541:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:561:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:566:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:571:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:577:    "worker_redis_endpoint": {
LAB     backend/diagnosis/catalogues/probabilities.json:578:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:582:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:586:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:590:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:594:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:598:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:602:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:606:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:610:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:626:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:630:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:634:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:639:    "worker_postgres_endpoint": {
LAB     backend/diagnosis/catalogues/probabilities.json:640:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:644:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:648:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:652:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:656:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:660:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:664:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:668:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:672:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:688:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:692:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:696:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:701:    "host_cpu_pressure": {
LAB     backend/diagnosis/catalogues/probabilities.json:702:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:707:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:712:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:717:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:722:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:727:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:732:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:737:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:742:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:762:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:767:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:772:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:779:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:784:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:789:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:794:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:799:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:804:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:809:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:814:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:819:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:839:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:844:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:849:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:856:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:861:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:866:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:871:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:876:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:881:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:886:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:891:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:896:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:916:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:921:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:926:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:932:    "vote_http_check": {
LAB     backend/diagnosis/catalogues/probabilities.json:933:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:938:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:943:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:948:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:953:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:958:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:963:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:968:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:973:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:993:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:998:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1003:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1009:    "result_http_check": {
LAB     backend/diagnosis/catalogues/probabilities.json:1010:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1015:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1020:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1025:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1030:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1035:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1040:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1045:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1050:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1070:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1075:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1080:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1086:    "vote_to_redis_connectivity": {
LAB     backend/diagnosis/catalogues/probabilities.json:1087:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1092:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1097:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1102:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1107:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1112:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1117:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1122:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1127:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1147:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1152:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1157:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1163:    "result_postgres_connectivity": {
LAB     backend/diagnosis/catalogues/probabilities.json:1164:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1169:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1174:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1179:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1184:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1189:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1194:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1199:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1204:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1224:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1229:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1234:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1240:    "redis_restart_activity": {
LAB     backend/diagnosis/catalogues/probabilities.json:1241:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1246:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1251:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1256:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1261:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1266:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1271:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1276:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1281:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1301:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1306:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1311:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1317:    "worker_error_signature": {
LAB     backend/diagnosis/catalogues/probabilities.json:1318:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1320:        "redis_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1321:        "postgres_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1324:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1326:        "redis_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1327:        "postgres_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1330:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1332:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1333:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1336:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1338:        "redis_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1339:        "postgres_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1342:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1344:        "redis_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1345:        "postgres_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1348:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1350:        "redis_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1351:        "postgres_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1354:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1356:        "redis_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1357:        "postgres_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1360:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1362:        "redis_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1363:        "postgres_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1366:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1368:        "redis_error": 0.0333333,
LAB     backend/diagnosis/catalogues/probabilities.json:1369:        "postgres_error": 0.9,
LAB     backend/diagnosis/catalogues/probabilities.json:1374:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1375:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1380:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1381:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1386:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1387:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1390:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1392:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1393:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1396:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1398:        "redis_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1399:        "postgres_error": 0.04,
LAB     backend/diagnosis/catalogues/probabilities.json:1402:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1404:        "redis_error": 0.25,
LAB     backend/diagnosis/catalogues/probabilities.json:1405:        "postgres_error": 0.25,
LAB     backend/diagnosis/catalogues/probabilities.json:1409:    "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1410:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1415:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1420:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1425:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1430:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1435:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1440:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1445:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1450:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1470:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1475:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1480:      "other_unknown": {
LAB     backend/diagnosis/catalogues/probabilities.json:1486:    "voting_e2e_consistency": {
LAB     backend/diagnosis/catalogues/probabilities.json:1487:      "redis_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1492:      "redis_service_degraded": {
LAB     backend/diagnosis/catalogues/probabilities.json:1497:      "worker_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1502:      "postgres_process_stopped": {
LAB     backend/diagnosis/catalogues/probabilities.json:1507:      "postgres_connection_saturation": {
LAB     backend/diagnosis/catalogues/probabilities.json:1512:      "worker_redis_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1517:      "worker_postgres_network_failure": {
LAB     backend/diagnosis/catalogues/probabilities.json:1522:      "worker_redis_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1527:      "worker_postgres_endpoint_wrong": {
LAB     backend/diagnosis/catalogues/probabilities.json:1547:      "vote_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1552:      "result_frontend_unavailable": {
LAB     backend/diagnosis/catalogues/probabilities.json:1557:      "other_unknown": {
CORE    backend/collectors/base.py:6:    Classe de base pour tous les collectors d'InfraSage.
CORE    backend/diagnosis/catalogue_loader.py:12:DEFAULT_CATALOGUE_DIR = Path(__file__).resolve().parent / 'catalogues'
CORE    backend/diagnosis/catalogue_loader.py:25:    result = {}
CORE    backend/diagnosis/catalogue_loader.py:27:        if key in result:
CORE    backend/diagnosis/catalogue_loader.py:29:        result[key] = value
CORE    backend/diagnosis/catalogue_loader.py:30:    return result
CORE    backend/diagnosis/catalogue_loader.py:68:class LoadedCatalogues:
CORE    backend/diagnosis/catalogue_loader.py:77:def load_catalogues(directory: str | Path = DEFAULT_CATALOGUE_DIR, *,
CORE    backend/diagnosis/catalogue_loader.py:78:                    research_mode: bool = False) -> LoadedCatalogues:
CORE    backend/diagnosis/catalogue_loader.py:89:        base = Path(directory)
CORE    backend/diagnosis/catalogue_loader.py:90:        knowledge = yaml.load((base / 'knowledge.yaml').read_text(), Loader=_UniqueSafeLoader)
CORE    backend/diagnosis/catalogue_loader.py:91:        definitions = yaml.load((base / 'tests.yaml').read_text(), Loader=_UniqueSafeLoader)
CORE    backend/diagnosis/catalogue_loader.py:92:        model = json.loads((base / 'probabilities.json').read_text(), object_pairs_hook=_unique_pairs)
CORE    backend/diagnosis/catalogue_loader.py:182:        return LoadedCatalogues(
ADAPTER backend/collectors/tcp_probe_helper.py:10:PROTOCOL = 'infrasage-tcp-v1'
ADAPTER backend/collectors/tcp_probe_helper.py:18:    """No shell, no Redis commands, no payload: resolve and attempt one TCP endpoint."""
CORE    backend/collectors/tcp_probe_helper.py:19:    result = {'protocol': PROTOCOL, 'request_id': config['request_id'],
ADAPTER backend/collectors/tcp_probe_helper.py:20:              'worker_id': config['worker_id'],
ADAPTER backend/collectors/tcp_probe_helper.py:21:              'endpoint': {'host': config['redis_host'], 'port': config['redis_port']}}
ADAPTER backend/collectors/tcp_probe_helper.py:23:        addresses = socket.getaddrinfo(config['redis_host'], config['redis_port'],
CORE    backend/collectors/tcp_probe_helper.py:39:                result['resolved_address'] = list(address)
CORE    backend/collectors/tcp_probe_helper.py:51:        result.update(status='completed', outcome=outcome)
CORE    backend/collectors/tcp_probe_helper.py:53:        result.update(status='failed', error=f'DNS resolution failed: {error}')
CORE    backend/collectors/tcp_probe_helper.py:55:        result.update(status='failed', error='Helper execution deadline exceeded without a reliable socket result')
CORE    backend/collectors/tcp_probe_helper.py:57:        result.update(status='failed', error=f'Internal probe error: {error}')
CORE    backend/collectors/tcp_probe_helper.py:58:    result['observed_at'] = datetime.now(timezone.utc).isoformat()
CORE    backend/collectors/tcp_probe_helper.py:59:    return result
CORE    backend/collectors/tcp_probe_helper.py:69:        result = run_probe(config)
CORE    backend/collectors/tcp_probe_helper.py:72:    print(json.dumps(result, allow_nan=False), flush=True)
CORE    backend/collectors/tcp_probe_helper.py:73:    return 0 if result['status'] == 'completed' else 2
ADAPTER backend/core/collection_orchestrator.py:2:from backend.collectors.netdata import NetdataCollector
ADAPTER backend/core/collection_orchestrator.py:18:        self.netdata_collector = NetdataCollector()
CORE    backend/core/collection_orchestrator.py:27:        results = {
ADAPTER backend/core/collection_orchestrator.py:28:            "netdata": None,
ADAPTER backend/core/collection_orchestrator.py:33:        # Collecte Netdata
ADAPTER backend/core/collection_orchestrator.py:35:            results["netdata"] = self.netdata_collector.collect()
ADAPTER backend/core/collection_orchestrator.py:38:            results["errors"]["netdata"] = str(error)
CORE    backend/core/collection_orchestrator.py:42:            results["docker"] = self.docker_collector.collect()
CORE    backend/core/collection_orchestrator.py:45:            results["errors"]["docker"] = str(error)
CORE    backend/core/collection_orchestrator.py:47:        return results
CORE    backend/core/collection_orchestrator.py:73:        results = {
CORE    backend/core/collection_orchestrator.py:84:            results["errors"][collector_name or "unknown"] = (
CORE    backend/core/collection_orchestrator.py:87:            return results
CORE    backend/core/collection_orchestrator.py:93:            results["data"] = data
CORE    backend/core/collection_orchestrator.py:100:                results["errors"][collector_name] = data.get(
CORE    backend/core/collection_orchestrator.py:106:            results["errors"][collector_name] = str(error)
CORE    backend/core/collection_orchestrator.py:108:        return results
ADAPTER backend/collectors/docker.py:6:def valid_container_id(value):
ADAPTER backend/collectors/docker.py:10:def valid_container_name(value):
CORE    backend/collectors/docker.py:26:        results = []
CORE    backend/collectors/docker.py:78:                results.append(data)
CORE    backend/collectors/docker.py:84:        return results
ADAPTER backend/collectors/docker.py:107:    def inspect_runtime(self, *, container_id=None, container_name=None):
CORE    backend/collectors/docker.py:114:        result = {"source": "docker", "status": "unavailable", "data": None,
ADAPTER backend/collectors/docker.py:118:            if ((container_id is None and container_name is None)
ADAPTER backend/collectors/docker.py:119:                    or (container_id is not None and not valid_container_id(container_id))
ADAPTER backend/collectors/docker.py:120:                    or (container_name is not None and not valid_container_name(container_name))):
CORE    backend/collectors/docker.py:121:                result["error"] = "An exact container name or full container ID is required; prefixes are ambiguous"
CORE    backend/collectors/docker.py:122:                return result
ADAPTER backend/collectors/docker.py:123:            container = self.client.containers.get(container_id or container_name)
ADAPTER backend/collectors/docker.py:128:            if not valid_container_id(actual_id) or not valid_container_name(actual_name):
CORE    backend/collectors/docker.py:129:                result.update(status="failed", error="Malformed Docker identity")
CORE    backend/collectors/docker.py:130:                return result
ADAPTER backend/collectors/docker.py:131:            if ((container_id is not None and container_id != actual_id)
ADAPTER backend/collectors/docker.py:132:                    or (container_name is not None and container_name != actual_name)):
CORE    backend/collectors/docker.py:133:                result["error"] = "Container identity mismatch or ambiguous prefix"
CORE    backend/collectors/docker.py:134:                return result
CORE    backend/collectors/docker.py:137:                result.update(status="failed", error="Malformed Docker runtime state")
CORE    backend/collectors/docker.py:138:                return result
CORE    backend/collectors/docker.py:140:            result.update(
ADAPTER backend/collectors/docker.py:141:                status="completed", target={"container_id": actual_id, "container_name": actual_name},
CORE    backend/collectors/docker.py:149:            return result
CORE    backend/collectors/docker.py:151:            result["error"] = f"Container not found: {error}"
CORE    backend/collectors/docker.py:152:            return result
CORE    backend/collectors/docker.py:154:            result.update(status="failed", error=f"Docker inspection failed: {error}")
CORE    backend/collectors/docker.py:155:            return result
CORE    backend/collectors/docker.py:157:            result["retrieved_at"] = datetime.now(timezone.utc).isoformat()
CORE    backend/collectors/docker.py:158:            result["duration_seconds"] = perf_counter() - start
LAB     backend/collectors/docker.py:160:    def probe_worker_redis(self, *, container_id=None, container_name=None,
LAB     backend/collectors/docker.py:161:                           redis_host, redis_port, connection_timeout=1.0,
ADAPTER backend/collectors/docker.py:162:                           execution_deadline=8.0, helper_image, _deadline_at=None):
LAB     backend/collectors/docker.py:163:        """Execute the fixed TCP helper inside the explicit worker network context."""
LAB     backend/collectors/docker.py:164:        from backend.collectors.tcp_probe import run_worker_probe
ADAPTER backend/collectors/docker.py:165:        target = {k: v for k, v in {'container_id': container_id,
ADAPTER backend/collectors/docker.py:166:                                   'container_name': container_name}.items() if v is not None}
LAB     backend/collectors/docker.py:167:        config = dict(redis_host=redis_host, redis_port=redis_port,
ADAPTER backend/collectors/docker.py:169:                      helper_image=helper_image)
LAB     backend/collectors/docker.py:170:        return run_worker_probe(self, target, config, deadline_at=_deadline_at)
ADAPTER backend/collectors/docker_logs.py:14:        container_id,
ADAPTER backend/collectors/docker_logs.py:23:            container_id (str): Nom ou ID du conteneur.
ADAPTER backend/collectors/docker_logs.py:32:        if not isinstance(container_id, str) or not container_id.strip():
ADAPTER backend/collectors/docker_logs.py:48:            container = self.client.containers.get(container_id)
ADAPTER backend/collectors/docker_logs.py:118:                "error": f"Container '{container_id}' not found"
ADAPTER backend/collectors/netdata.py:7:class NetdataCollector(BaseCollector):
ADAPTER backend/collectors/netdata.py:9:    def __init__(self, base_url="http://localhost:19999"):
ADAPTER backend/collectors/netdata.py:14:        url = f"{self.base_url}/api/v1/data"
CORE    backend/collectors/netdata.py:29:        result = response.json()
CORE    backend/collectors/netdata.py:31:        if not result.get("data"):
CORE    backend/collectors/netdata.py:34:        return dict(zip(result["labels"], result["data"][0]))
ADAPTER backend/collectors/netdata.py:37:        url = f"{self.base_url}/api/v1/charts"
CORE    backend/collectors/netdata.py:42:        charts = response.json().get("charts", {})
CORE    backend/collectors/netdata.py:51:        results = {
ADAPTER backend/collectors/netdata.py:52:            "source": "netdata",
ADAPTER backend/collectors/netdata.py:64:            "cpu": "system.cpu",
ADAPTER backend/collectors/netdata.py:65:            "ram": "system.ram",
CORE    backend/collectors/netdata.py:72:                results[category] = self._get_chart_data(chart_id)
CORE    backend/collectors/netdata.py:74:                if results[category] is None:
CORE    backend/collectors/netdata.py:75:                    results["errors"][category] = "No data available"
CORE    backend/collectors/netdata.py:83:                results["errors"][category] = str(error)
CORE    backend/collectors/netdata.py:98:                        results["errors"][bandwidth_chart] = (
CORE    backend/collectors/netdata.py:102:                        results["network"][bandwidth_chart] = data
CORE    backend/collectors/netdata.py:110:                    results["errors"][bandwidth_chart] = str(error)
CORE    backend/collectors/netdata.py:124:                results["network_details"][interface] = {}
CORE    backend/collectors/netdata.py:131:                            results["errors"][chart_id] = (
CORE    backend/collectors/netdata.py:135:                            results["network_details"][interface][
CORE    backend/collectors/netdata.py:145:                        results["errors"][chart_id] = str(error)
CORE    backend/collectors/netdata.py:153:            results["errors"]["network_discovery"] = str(error)
CORE    backend/collectors/netdata.py:156:        results["derived"] = {
CORE    backend/collectors/netdata.py:157:            "cpu": self._derive_cpu_metrics(results["cpu"]),
CORE    backend/collectors/netdata.py:159:                results["ram"],
CORE    backend/collectors/netdata.py:160:                results["available"]
CORE    backend/collectors/netdata.py:162:            "swap": self._derive_swap_metrics(results["swap"]),
CORE    backend/collectors/netdata.py:164:                results["network"],
CORE    backend/collectors/netdata.py:165:                results["network_details"]
CORE    backend/collectors/netdata.py:169:        return results
```

## 3. Packaging, entry points and duplication

### Why the two pytest invocations differ

- **Root packaging/test configuration NOT IMPLEMENTED** in the inspected config paths. Shell existence checks reported absent `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg`, `setup.py`, root and test `conftest.py`, and `tests/__init__.py`. `backend/__init__.py` exists and is empty. The test modules import repository packages by absolute name and require the root on `sys.path`. [backend/__init__.py:1](/home/davinci/infrasage/backend/__init__.py:1), [tests/test_catalogue_loader.py:8](/home/davinci/infrasage/tests/test_catalogue_loader.py:8), [tests/test_launcher.py:6](/home/davinci/infrasage/tests/test_launcher.py:6), [tests/test_voting_app_lab.py:8](/home/davinci/infrasage/tests/test_voting_app_lab.py:8), [requirements.txt:1](/home/davinci/infrasage/requirements.txt:1).
- The active bare executable is `.venv/bin/pytest`. Its script entry calls pytest's console main. With the default prepend import mode and non-package test files, pytest's fallback prepends the individual test file's parent, `tests/`. That leaves the repository root missing when the console script starts without it. The module invocation from the repository root puts the working directory on Python's import path before the same pytest console main runs. [.venv/bin/pytest:1](/home/davinci/infrasage/.venv/bin/pytest:1), [.venv/bin/pytest:5](/home/davinci/infrasage/.venv/bin/pytest:5), [.venv/lib/python3.12/site-packages/_pytest/main.py:221](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/main.py:221), [.venv/lib/python3.12/site-packages/_pytest/python.py:526](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/python.py:526), [.venv/lib/python3.12/site-packages/_pytest/pathlib.py:621](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/pathlib.py:621), [.venv/lib/python3.12/site-packages/_pytest/pathlib.py:626](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/pathlib.py:626), [.venv/lib/python3.12/site-packages/_pytest/pathlib.py:636](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/pathlib.py:636), [.venv/lib/python3.12/site-packages/pytest/__main__.py:9](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/pytest/__main__.py:9).
- The following CLI startup blocks insert the repo root only when run in script context. The archived connectivity CLI uses `parents[2]`; direct scripts under `scripts/` use their immediate parent above the scripts directory. The caller's imports in pytest precede any such CLI bootstrap. [scripts/build_tcp_probe_image.py:9](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:9), [scripts/demo_live_diagnostic.py:9](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:9), [scripts/demo_live_investigation.py:9](/home/davinci/infrasage/scripts/demo_live_investigation.py:9), [scripts/demo_real_observation.py:12](/home/davinci/infrasage/scripts/demo_real_observation.py:12), [scripts/launch_voting_app.py:8](/home/davinci/infrasage/scripts/launch_voting_app.py:8), [scripts/run_voting_app_experiments.py:9](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:9), [scripts/setup_voting_app_lab.py:12](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:12), [scripts/archive/demo_worker_redis_connectivity.py:9](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:9), [tests/test_launcher.py:6](/home/davinci/infrasage/tests/test_launcher.py:6).
- The diagnostic override confirms the missing path. Pytest's `pythonpath` option prepends the configured directory. These are collection results, not execution of the tests. [.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1543](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1543), [.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1722](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1722).

| Read-only collection probe from repository root | Observed |
|---|---|
| `PYTHONDONTWRITEBYTECODE=1 pytest --collect-only -q -p no:cacheprovider tests` | 12 collection errors, including missing `backend`, `scripts`, and `lab`. Import examples at [tests/test_catalogue_loader.py:8](/home/davinci/infrasage/tests/test_catalogue_loader.py:8), [tests/test_launcher.py:6](/home/davinci/infrasage/tests/test_launcher.py:6), [tests/test_voting_app_lab.py:8](/home/davinci/infrasage/tests/test_voting_app_lab.py:8). |
| `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest --collect-only -q -p no:cacheprovider tests` | 373 tests collected through [.venv/lib/python3.12/site-packages/pytest/__main__.py:9](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/pytest/__main__.py:9). |
| `PYTHONDONTWRITEBYTECODE=1 pytest -o pythonpath=. --collect-only -q -p no:cacheprovider tests` | 373 tests collected with [.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1546](/home/davinci/infrasage/.venv/lib/python3.12/site-packages/_pytest/config/__init__.py:1546). |

### Public shell call chain

1. **Dispatch.** The shell changes to its own directory, defaults to `start`, exits early for help, and performs Docker CLI and interpreter checks. [infrasage.sh:4](/home/davinci/infrasage/infrasage.sh:4), [infrasage.sh:18](/home/davinci/infrasage/infrasage.sh:18), [infrasage.sh:20](/home/davinci/infrasage/infrasage.sh:20), [infrasage.sh:24](/home/davinci/infrasage/infrasage.sh:24), [infrasage.sh:36](/home/davinci/infrasage/infrasage.sh:36).
2. **Setup.** Shell venv/pip and Compose version check → `build_tcp_probe_image.main` → source archive and `helper_source_sha` → Docker SDK build. The image copies the Python helper and declares its entry point. [infrasage.sh:29](/home/davinci/infrasage/infrasage.sh:29), [infrasage.sh:30](/home/davinci/infrasage/infrasage.sh:30), [infrasage.sh:31](/home/davinci/infrasage/infrasage.sh:31), [infrasage.sh:32](/home/davinci/infrasage/infrasage.sh:32), [scripts/build_tcp_probe_image.py:16](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:16), [scripts/build_tcp_probe_image.py:19](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:19), [scripts/build_tcp_probe_image.py:30](/home/davinci/infrasage/scripts/build_tcp_probe_image.py:30), [backend/collectors/tcp_probe.py:21](/home/davinci/infrasage/backend/collectors/tcp_probe.py:21), [lab/tcp-probe/Dockerfile:5](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:5), [lab/tcp-probe/Dockerfile:7](/home/davinci/infrasage/lab/tcp-probe/Dockerfile:7).
3. **Start provisioning.** Shell checks the local manifest → `setup_voting_app_lab.main` with refresh or create → refresh ownership validation if applicable → image lookup/pull → Compose subprocess → enumerate resources and write manifest. [infrasage.sh:39](/home/davinci/infrasage/infrasage.sh:39), [infrasage.sh:41](/home/davinci/infrasage/infrasage.sh:41), [scripts/setup_voting_app_lab.py:43](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:43), [scripts/setup_voting_app_lab.py:59](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:59), [scripts/setup_voting_app_lab.py:67](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:67), [scripts/setup_voting_app_lab.py:76](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:76), [scripts/setup_voting_app_lab.py:77](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:77), [scripts/setup_voting_app_lab.py:92](/home/davinci/infrasage/scripts/setup_voting_app_lab.py:92).
4. **Status, start, investigate.** Shell execs `launch_voting_app.main` → Docker SDK → manifest-backed lab ownership validation. Status prints owned container states and available UI URLs and returns. Start also verifies the baseline vote before investigation. Start and investigate check the local helper build, resolve owned Redis/worker identities, and choose whether a TCP endpoint is available. [infrasage.sh:47](/home/davinci/infrasage/infrasage.sh:47), [scripts/launch_voting_app.py:18](/home/davinci/infrasage/scripts/launch_voting_app.py:18), [scripts/launch_voting_app.py:22](/home/davinci/infrasage/scripts/launch_voting_app.py:22), [scripts/launch_voting_app.py:27](/home/davinci/infrasage/scripts/launch_voting_app.py:27), [scripts/launch_voting_app.py:30](/home/davinci/infrasage/scripts/launch_voting_app.py:30), [scripts/launch_voting_app.py:31](/home/davinci/infrasage/scripts/launch_voting_app.py:31), [scripts/launch_voting_app.py:43](/home/davinci/infrasage/scripts/launch_voting_app.py:43), [scripts/launch_voting_app.py:45](/home/davinci/infrasage/scripts/launch_voting_app.py:45), [scripts/launch_voting_app.py:52](/home/davinci/infrasage/scripts/launch_voting_app.py:52), [lab/voting_app.py:147](/home/davinci/infrasage/lab/voting_app.py:147), [lab/voting_app.py:164](/home/davinci/infrasage/lab/voting_app.py:164), [lab/voting_app.py:169](/home/davinci/infrasage/lab/voting_app.py:169), [scripts/launch_voting_app.py:57](/home/davinci/infrasage/scripts/launch_voting_app.py:57), [scripts/launch_voting_app.py:64](/home/davinci/infrasage/scripts/launch_voting_app.py:64).
5. **Investigate and emit results.** The launcher calls the imported demo's `main` → research catalogue loader → `CollectorManager`, configuration and policy → `run_live_investigation`. The loop checks eligibility, computes stopping and selects an affordable check, then calls the manager's single-action execution. The manager chooses Redis runtime verification → Docker inspect, or TCP binding verification → Docker probe wrapper → helper process. Adapter output is validated and accounted for by the loop, which updates posterior beliefs on admitted evidence and returns its trace. The CLI prints JSON and closes the manager. [scripts/launch_voting_app.py:15](/home/davinci/infrasage/scripts/launch_voting_app.py:15), [scripts/launch_voting_app.py:69](/home/davinci/infrasage/scripts/launch_voting_app.py:69), [scripts/demo_live_investigation.py:42](/home/davinci/infrasage/scripts/demo_live_investigation.py:42), [scripts/demo_live_investigation.py:52](/home/davinci/infrasage/scripts/demo_live_investigation.py:52), [backend/core/orchestrator.py:333](/home/davinci/infrasage/backend/core/orchestrator.py:333), [backend/core/orchestrator.py:345](/home/davinci/infrasage/backend/core/orchestrator.py:345), [backend/core/orchestrator.py:354](/home/davinci/infrasage/backend/core/orchestrator.py:354), [backend/core/orchestrator.py:363](/home/davinci/infrasage/backend/core/orchestrator.py:363), [backend/core/collector_manager.py:560](/home/davinci/infrasage/backend/core/collector_manager.py:560), [backend/core/collector_manager.py:364](/home/davinci/infrasage/backend/core/collector_manager.py:364), [backend/collectors/docker.py:107](/home/davinci/infrasage/backend/collectors/docker.py:107), [backend/core/collector_manager.py:458](/home/davinci/infrasage/backend/core/collector_manager.py:458), [backend/core/collector_manager.py:430](/home/davinci/infrasage/backend/core/collector_manager.py:430), [backend/collectors/docker.py:160](/home/davinci/infrasage/backend/collectors/docker.py:160), [backend/collectors/tcp_probe.py:102](/home/davinci/infrasage/backend/collectors/tcp_probe.py:102), [backend/core/orchestrator.py:209](/home/davinci/infrasage/backend/core/orchestrator.py:209), [backend/core/orchestrator.py:257](/home/davinci/infrasage/backend/core/orchestrator.py:257), [backend/core/orchestrator.py:380](/home/davinci/infrasage/backend/core/orchestrator.py:380), [scripts/demo_live_investigation.py:55](/home/davinci/infrasage/scripts/demo_live_investigation.py:55), [scripts/demo_live_investigation.py:65](/home/davinci/infrasage/scripts/demo_live_investigation.py:65).

### Duplicated or bypassed orchestration

| Finding | Code evidence |
|---|---|
| **Two live configuration entry paths.** The public CLI and direct lab investigator each load catalogues, create the manager, build targets, set policy and budgets, and serialize the result. Both reuse the same engine. They differ at least in connection timeout defaults (1.0 vs 0.5 seconds) and endpoint sourcing (current endpoint with runtime-only fallback vs pre-scenario endpoint). An explicit experiment mode shells back through the public route. | [scripts/demo_live_investigation.py:29](/home/davinci/infrasage/scripts/demo_live_investigation.py:29), [scripts/demo_live_investigation.py:42](/home/davinci/infrasage/scripts/demo_live_investigation.py:42), [scripts/demo_live_investigation.py:52](/home/davinci/infrasage/scripts/demo_live_investigation.py:52), [lab/voting_app.py:233](/home/davinci/infrasage/lab/voting_app.py:233), [lab/voting_app.py:238](/home/davinci/infrasage/lab/voting_app.py:238), [lab/voting_app.py:254](/home/davinci/infrasage/lab/voting_app.py:254), [lab/voting_app.py:268](/home/davinci/infrasage/lab/voting_app.py:268), [scripts/launch_voting_app.py:63](/home/davinci/infrasage/scripts/launch_voting_app.py:63), [scripts/run_voting_app_experiments.py:21](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:21), [scripts/run_voting_app_experiments.py:57](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:57) |
| **Repeated probe build check.** Launcher and experiment CLI both retrieve a helper image and compare its protocol and source labels. The probe wrapper validates the configured helper too. | [scripts/launch_voting_app.py:45](/home/davinci/infrasage/scripts/launch_voting_app.py:45), [scripts/launch_voting_app.py:49](/home/davinci/infrasage/scripts/launch_voting_app.py:49), [scripts/run_voting_app_experiments.py:50](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:50), [scripts/run_voting_app_experiments.py:52](/home/davinci/infrasage/scripts/run_voting_app_experiments.py:52), [backend/collectors/tcp_probe.py:92](/home/davinci/infrasage/backend/collectors/tcp_probe.py:92), [backend/collectors/tcp_probe.py:94](/home/davinci/infrasage/backend/collectors/tcp_probe.py:94) |
| **Two action semantics.** Standalone demos issue verify followed by execute. The live loop consumes the verification result as the selected action. | [scripts/demo_live_diagnostic.py:32](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:32), [scripts/demo_live_diagnostic.py:37](/home/davinci/infrasage/scripts/demo_live_diagnostic.py:37), [scripts/archive/demo_worker_redis_connectivity.py:36](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:36), [scripts/archive/demo_worker_redis_connectivity.py:40](/home/davinci/infrasage/scripts/archive/demo_worker_redis_connectivity.py:40), [backend/core/collector_manager.py:537](/home/davinci/infrasage/backend/core/collector_manager.py:537), [backend/core/collector_manager.py:568](/home/davinci/infrasage/backend/core/collector_manager.py:568) |
| **Two Bayesian loop bodies with shared primitives.** Simulation and live each own selection, belief-history/accounting and result construction. They share the planner, Bayesian update, and `stopping_decision`. Simulation can sample observations and live adds provider eligibility, provenance and deadlines. | [backend/core/orchestrator.py:53](/home/davinci/infrasage/backend/core/orchestrator.py:53), [backend/core/orchestrator.py:81](/home/davinci/infrasage/backend/core/orchestrator.py:81), [backend/core/orchestrator.py:85](/home/davinci/infrasage/backend/core/orchestrator.py:85), [backend/core/orchestrator.py:98](/home/davinci/infrasage/backend/core/orchestrator.py:98), [backend/core/orchestrator.py:108](/home/davinci/infrasage/backend/core/orchestrator.py:108), [backend/core/orchestrator.py:141](/home/davinci/infrasage/backend/core/orchestrator.py:141), [backend/core/orchestrator.py:218](/home/davinci/infrasage/backend/core/orchestrator.py:218), [backend/core/orchestrator.py:257](/home/davinci/infrasage/backend/core/orchestrator.py:257), [backend/core/orchestrator.py:333](/home/davinci/infrasage/backend/core/orchestrator.py:333), [backend/core/orchestrator.py:345](/home/davinci/infrasage/backend/core/orchestrator.py:345), [backend/core/orchestrator.py:354](/home/davinci/infrasage/backend/core/orchestrator.py:354), [backend/core/orchestrator.py:375](/home/davinci/infrasage/backend/core/orchestrator.py:375) |
| **Snapshot and diagnostic orchestration coexist.** Snapshot collects broad Netdata/Docker data through `CollectionOrchestrator`; targeted live verification does not call that wrapper. The compatibility alias `collect_all` has only its definition in the in-scope `rg` scan. Two extra on-demand branches are behind an allowlist that excludes their operations. | [backend/core/collection_orchestrator.py:21](/home/davinci/infrasage/backend/core/collection_orchestrator.py:21), [backend/core/collection_orchestrator.py:49](/home/davinci/infrasage/backend/core/collection_orchestrator.py:49), [backend/core/collector_manager.py:43](/home/davinci/infrasage/backend/core/collector_manager.py:43), [tests/test_collector_manager.py:127](/home/davinci/infrasage/tests/test_collector_manager.py:127), [backend/core/collector_manager.py:103](/home/davinci/infrasage/backend/core/collector_manager.py:103), [backend/core/collector_manager.py:151](/home/davinci/infrasage/backend/core/collector_manager.py:151), [backend/core/collector_manager.py:157](/home/davinci/infrasage/backend/core/collector_manager.py:157), [backend/core/collector_manager.py:560](/home/davinci/infrasage/backend/core/collector_manager.py:560) |
| **Two catalogue validation paths.** The validator independently parses and checks the files, with a `1e-6` sum tolerance. The runtime loader validates typed models through core guards, including a separate distribution tolerance. The standalone validator's banner describes static catalogue state; runtime research verification remains callable. | [scripts/validate_catalogues.py:12](/home/davinci/infrasage/scripts/validate_catalogues.py:12), [scripts/validate_catalogues.py:42](/home/davinci/infrasage/scripts/validate_catalogues.py:42), [scripts/validate_catalogues.py:62](/home/davinci/infrasage/scripts/validate_catalogues.py:62), [backend/diagnosis/catalogue_loader.py:90](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:90), [backend/diagnosis/catalogue_loader.py:10](/home/davinci/infrasage/backend/diagnosis/catalogue_loader.py:10), [backend/core/models.py:11](/home/davinci/infrasage/backend/core/models.py:11), [backend/core/collector_manager.py:560](/home/davinci/infrasage/backend/core/collector_manager.py:560) |
