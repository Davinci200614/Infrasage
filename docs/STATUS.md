# Integration status — 2026-12-09

Open work and the next step live in `docs/INTEGRATION_GAPS.md`.

**Any application — 2026-12-10 (measured live):**

- App registry (`INFRASAGE_APP`, `./infrasage.sh --app NAME serve|watch`): live chats with
  an LLM on all three apps. flask-mysql healthy: HEALTHY 0.999 after the agent's check;
  flask-mysql db frozen: DIAGNOSED `db_process_frozen` 0.996 via the check; Compose
  project healthy: HEALTHY 0.995.
- Generic Compose adapter on the flask-mysql compose file (`infrasage-c-flaskgen`, 11
  generated hypotheses, 15 probes): exhaustive runs diagnosed db, backend and proxy
  stopped, db frozen and backend detached (0.995-0.9999); the adaptive round got 4/5
  and the agent check caught the frozen db (0.979). Healthy: HEALTHY 0.90, 0.997 checked.
- Watchdog `--agent` on the Compose project: db stop -> incident DIAGNOSED `db_stopped`,
  agent answer stored (13.4 s, 7 steps).
- flask-mysql calibration: 24/24 valid runs (12 calibration, 12 held out), every
  exhaustive verdict correct.
- Findings: the vendored sample keeps one MySQL connection, so after a db restart, freeze
  or network cut it fails until the backend restarts; restore now restarts clients and
  verifies the app serves. Under load the TCP helper's Docker calls can time out; such
  probes are reported unavailable, never as evidence.

**Sandbox campaign with the agent check — 2026-12-10, 24 evaluation runs (seeds 401-407), all valid:**

| Fault | Engine | After the agent's HEALTHY check |
| --- | --- | --- |
| worker stopped ×4 | 4 correct | 4 correct |
| redis network unreachable ×4 | 4 correct | 4 correct |
| postgres unavailable ×4 | 2 correct, 2 abstain | unchanged |
| redis stopped ×4 | 1 correct, 3 abstain | unchanged |
| unknown cause ×4 | 4 false HEALTHY | 4 ABSTAIN (no false all-clear) |
| latent wrong endpoint ×4 | 4 false HEALTHY | 2 ABSTAIN, 2 still HEALTHY |

The check removed 6 of 8 false HEALTHY verdicts and changed no correct one.

**Fits run 2026-12-10 (operator allowed; nothing promoted):**

- flask-mysql: 52 rows fitted from 12 calibration runs; validates. On the 12 held-out runs
  both the engineering estimate and the fit are 12/12 correct (true-cause posterior
  0.995 vs 0.996): the estimate was already adequate for these five faults.
- Voting App wrong endpoint: 19 rows fitted from the 6 endpoint calibration runs only,
  starting from `probabilities.prior.json`; validates. On 58 held-out twin runs it stops
  every false verdict (wrong endpoint 15/15 and unknown 8/8 become ABSTAIN, wrong-diagnosis
  rate 0.30 -> 0) but loses the other faults' calibration (correct on fault runs 0.50 ->
  0.08, abstention 0.17 -> 0.93). Not promotable: the fit needs the original 90 demo-lab
  runs plus the endpoint runs in one training set.

**Commands used:**

```sh
D=experiments/data/apps/flask_mysql
python3 -m backend.diagnosis.probability_estimator --input $D/calibration \
  --catalogues backend/diagnosis/catalogues/flask_mysql \
  --baseline-probabilities backend/diagnosis/catalogues/flask_mysql/probabilities.json \
  --alpha 0.1 --prior-strength 5 --output $D/candidate.json
python3 scripts/validate_catalogues.py backend/diagnosis/catalogues/flask_mysql --probabilities $D/candidate.json
python3 scripts/score_held_out.py --input $D/evaluation --catalogues backend/diagnosis/catalogues/flask_mysql \
  --model estimate=backend/diagnosis/catalogues/flask_mysql/probabilities.json --model fitted=$D/candidate.json
```

The twin endpoint fit commands are below (unchanged).

**Second application, agent-check campaign, endpoint runs — 2026-12-10:**

- `./infrasage.sh --app flask-mysql` (vendored awesome-compose `nginx-flask-mysql`): db,
  backend and proxy stopped and the backnet detach diagnosed on the first round
  (0.81-0.91). The frozen db reads HEALTHY 0.858; `--agent-check` runs 5 refuting probes
  and reaches `db_process_frozen` 0.998. A healthy lab stays HEALTHY (0.999).
- `run_sandbox_calibration.py --agent-check`, seeds 301-305: latent wrong endpoint ×3
  stays `no_fault` after the check (model gap confirmed with the probe run); redis stopped
  2 correct and 1 abstain, unchanged.
- `connectivity_or_endpoint` sandbox runs for calibration: seeds 200-210 (6 calibration)
  and 201-207 (4 evaluation), all valid. Not yet exported or fitted. To do it (writes
  under `experiments/data/twin/`, bundled model untouched):

  ```sh
  T=experiments/data/twin/endpoint-2026-12-10
  python3 -m backend.twin.scoring.export_traces --split calibration --output $T/calibration
  python3 -m backend.twin.scoring.export_traces --split evaluation --output $T/evaluation
  python3 -m backend.diagnosis.probability_estimator --input $T/calibration \
    --baseline-probabilities backend/diagnosis/catalogues/probabilities.prior.json \
    --alpha 0.1 --prior-strength 5 --output $T/candidate.json
  python3 scripts/validate_catalogues.py --probabilities $T/candidate.json
  python3 scripts/score_held_out.py --input $T/evaluation \
    --model bundled=backend/diagnosis/catalogues/probabilities.json --model twin=$T/candidate.json
  ```

**Silent faults through the agent — 2026-12-10 (measured, demo lab, one run each):**
New demo scenarios `worker_frozen` (SIGSTOP) and `worker_redis_endpoint_wrong`
(`/etc/hosts` override), restored and verified after each run.

| Scenario | Round 1 | HEALTHY check refine (12 probes) | Final |
| --- | --- | --- | --- |
| `worker_frozen` | HEALTHY 0.815 | `worker_process_state` = frozen | ABSTAIN `other_unknown` 1.0, broaden — **caught** |
| `worker_redis_endpoint_wrong` | HEALTHY 0.815 | `worker_redis_endpoint` = incorrect | HEALTHY 0.9891, accept — **missed (model gap)** |

The first frozen-worker run ended with a one-line plan instead of an answer (tool
steps exhausted); fixed with a wrap-up message and 14 steps. Neither run reached
`validate_in_twin`.

**Sandbox campaign rerun — 2026-12-10 (seed 303, engine only):** 6/6 valid. Correct:
postgres, Redis network, worker stopped. `redis_process_stopped` ABSTAIN with the right
leader at 0.445 (the worker had not crashed yet when probed). Frozen worker and wrong
endpoint HEALTHY 0.815 again: the campaign calls `investigate()` and has no agent check.

**HEALTHY check — 2026-12-09 (code, tests, one live check without a fault):**
`assess_investigation` no longer accepts HEALTHY while an unused bindable probe could
refute `no_fault`; it suggests a `run_all_included` refine over all of them. On the
healthy demo lab: 7 probes → HEALTHY 0.815, then 12 more in 20.3 s → HEALTHY 0.995 →
accept. Resumed chains now carry consumed probes across every round (a third round
could previously target a first-round probe). The frozen-worker campaign rerun that
would measure the miss rate is pending an explicit fault-injection request.

**Agent twin validation, live — 2026-12-09 (measured):**
`scripts/agent_validation_smoke.py --scenario redis_stopped` on the demo lab, with the
configured LLM. The agent chose list_services, get_recent_events, inspect_service (×2),
get_logs, run_investigation (DIAGNOSED `redis_process_stopped` 0.9623, runner-up
`worker_redis_endpoint_wrong` 0.0146), assess_investigation (accept, margin 0.9477)
and validate_in_twin: `confirmed`, reproduced in a sandbox in 55.6 s with no
differing probes. The reply kept the sandbox evidence separate from the posterior and
named the 12 skipped probes as collection gaps. The demo lab was restored with a
verified baseline vote; no sandbox was left.

**Evaluation campaign — 2026-12-09 (6 runs, seed 301, measured):**
`run_sandbox_calibration.py --start-seed 301 --count 1`: 6/6 runs valid, evaluation
split, launcher stopping, one fresh sandbox each. Frozen verdicts:

| Fault | Decision | Top posterior | Result |
| --- | --- | --- | --- |
| `redis_process_stopped` | `redis_process_stopped` | 0.962 | correct |
| `postgres_unavailable` | `postgres_process_stopped` | 0.944 | correct |
| `worker_process_stopped` | `worker_process_stopped` | 0.865 | correct |
| `redis_network_unreachable` | `worker_redis_network_failure` | 0.882 | correct |
| `connectivity_or_endpoint` | HEALTHY (`no_fault`) | 0.815 | missed; latent by design |
| `other_unknown` (worker SIGSTOP) | HEALTHY (`no_fault`) | 0.815 | **missed** |

`scripts/score_held_out.py` on these 6 traces: bundled model 4/5 fault runs correct
(0.80), unknown-control false positive 1/1; the engineering prior diagnoses 1/5 and
abstains on the rest. The twin-fitted model was not scored here (it lives under
`experiments/data/`, outside this session's read scope).

**Finding: the planner never reaches the silent-failure probes in launcher mode.**
Both misses ran 7 probes and stopped at HEALTHY 0.815 without selecting
`worker_process_state` or `worker_redis_endpoint`, the two probes that see a frozen
worker and a wrong endpoint. They work when run (exhaustive and smoke checks).

**Agent evaluation on the new runs:** the 6 runs exported as scenarios scored 5/6 with
`deepseek/deepseek-v4.1-flash-1017`; the failure quoted one number (2.825) absent from
tool output. The stale 15-scenario set scored 11/15.

**Adaptive-loop hardening — 2026-12-09 (code and tests; no live action):**
On `feat/adaptive-hardening`. All offline; 897 tests pass.

- `assess_investigation` (15th tool) gives the agent a deterministic critique of a
  stored result and a recommended action (accept, refine, broaden, abstain). Rounds
  record the assessment; synchronous `/api/chat` is traced like chat runs.
- **Fixed:** a resumed round re-opened `other_unknown` at the stored posterior, so
  splitting evidence across rounds changed the posterior (0.9959 vs 0.9976 in the
  test). `InvestigationRequest.open_world_prior` now carries the catalogue prior.
- **Fixed:** the injector accepted any Compose project; it now allows only
  `infrasage-lab` and `infrasage-sbx-<id>`. One live investigation or probe runs at a
  time across every entry point.
- Application names come from `lab/voting_app_descriptor.py`; a guard test keeps
  tools, agent and console free of name literals.

**T1 healthy parity at 19 probes — 2026-12-09 (measured):**
A fresh matched sandbox and the demo lab both ran every bound probe. All 19
outcomes were equal, including `worker_redis_endpoint = correct` on both, and
the sandbox left no container, volume or network. Fault parity still stands at
18/18, because that run predates the endpoint probe.

**Open-world controls are not fitted — 2026-12-09 (finding):**
The five `other_unknown` traces (worker `SIGSTOP`) are scored as unknown
controls and contribute no training row. So `worker_process_state` keeps its
engineering estimates even in the twin model: `frozen` stays 0.8 for
`other_unknown` and 0.066 for the others. This is by design, because the
open-world hypothesis is a catch-all and not a calibrated cause.

**Redis endpoint probe — 2026-12-09 (bound and confirmed live):**
`worker_redis_endpoint` compares `getent hosts redis` inside the worker with the
owned Redis address. It has its own evidence group: a running worker caches its
first connection, so configuration and reachability are different facts. A
failed lookup stays out of the likelihood update.

| Check | Result |
| --- | --- |
| Healthy demo lab, exhaustive | `worker_redis_endpoint = correct`, 19 probes |
| Matched sandbox, `connectivity_or_endpoint` | `worker_redis_endpoint = incorrect` |
| Same run, `worker_redis_connectivity` | `connected` |
| Same run, posterior | `no_fault` 0.989, decision abstain |

The misconfiguration is real and now visible, but the fault is latent: the
worker keeps its cached connection, so every runtime probe is healthy and 18
healthy rows outweigh one `incorrect` row. The verdict stays `no_fault`, which
is honest for an application that still works. No likelihood row was changed to
force a diagnosis, and this scenario stays out of the calibration set.

**Sandbox calibration campaign — 2026-12-09 (30 runs, twin model fit):**
`scripts/run_sandbox_calibration.py` ran 6 faults × 5 even seeds on the matched
T1 sandbox. All 30 runs were valid, with 18 probes each. The
`connectivity_or_endpoint` runs were quarantined to
`experiments/runs/quarantine/`: the `/etc/hosts` override leaves no probe
symptom, because the worker resolves Redis to an IP at startup and keeps that
connection. One duplicate seed-100 run and three stale seed-42 records were
quarantined as well. That leaves 25 traces, five per scenario.

Fit: `probability_estimator` from `probabilities.prior.json`, `alpha=0.1`,
prior strength 5, written to `experiments/data/twin_model/`. Validation passes.

| Check | Provisional | Twin-calibrated |
| --- | ---: | ---: |
| Held-out top-1 accuracy (10 runs) | 0.80 | 0.80 |
| Held-out correct on fault runs | 0.75 | 1.00 |
| Held-out false positive on `other_unknown` | 1.00 | 0.00 |
| 3-fold: correct on fault runs (20) | 0.85 | 1.00 |
| 3-fold: selective accuracy | 0.77 | 1.00 |
| 3-fold: log-loss | 1.35 | 1.58 |

The calibrated model abstains on all five `other_unknown` controls and names
every real fault. Log-loss is worse because an abstention leaves the true
`other_unknown` label at low posterior. The twin lab has one `back-tier`
network where the demo lab has two, so this model is not promoted.

**Agent evaluation on twin scenarios — 2026-12-09 (measured):**
The 15 evaluation runs were exported and scored with the configured LLM. After
the grounding prompt and a fairer rounding tolerance, the score is 11/15. The
remaining failures are two derived numbers and two replies without an
uncertainty sentence. The synthetic suite remains 9/9. The scenario shape uses
the agent's default 0.8 threshold and a 10-step cap.

**Sandbox calibration runner — 2026-12-09 (code and first run):**
`backend/twin/runner/sandbox.py` gives the experiment runner a matched T1
sandbox lifecycle. `scripts/run_sandbox_calibration.py` runs even-seed
calibration experiments, one fresh sandbox per run, and requires
`--allow-fault-injection`. `experiment.run` now accepts a lifecycle, a project
and a callable target. First run: `redis_process_stopped`, seed 100, valid,
18 probes, label and record written.

**Open-world evidence — 2026-12-09 (done):**
`backend/diagnosis/bayesian.py` re-opens the hypotheses named in
`StoppingConfig.unknown_hypotheses` at their initial prior when the observed
outcome is below 0.01 under the prior-weighted mixture of named causes.
Healthy outcomes reserve no mass for the open-world causes, so the calibrated
healthy and fault posteriors are unchanged. The rule is domain-agnostic: the
adapter declares the names (`other_unknown` for the Voting App).

**Worker process-state probe — 2026-12-09 (code, tests and live checks):**
`worker_process_state` reads PID 1 state, so a `SIGSTOP`ped worker is visible
where Docker state still says `running`. The outcomes are `running`, `frozen`,
`stopped` and `restarting`. It runs alongside `worker_runtime_state` with its
own evidence group. The running, stopped and restarting rows are deliberately
neutral, so the only evidence is the frozen outcome. The `frozen` rows are
engineering estimates (0.80 for `other_unknown`, 1e-6 elsewhere); calibration
is pending.

Live healthy check: the demo lab returns `worker_process_state = running`, both
worker-state probes run, and `other_unknown` stays near zero.

Live frozen check: a `SIGSTOP` in the sandbox gave
`worker_process_state = frozen` while `worker_runtime_state = running`. With
the open-world rule above, `other_unknown` reached 1.0 and `no_fault` 0.0, so
the false HEALTHY is gone.

**Agent names from the adapter — 2026-12-09 (done):**
`backend/tools/schemas.py` derives the five service names from
`lab/compose.yaml` and the 18 probe names from
`lab.voting_app_probes.LIVE_PROBES`. The console builds its service list from
the `/api/status` response instead of a fixed array. No second list remains in
the validation path. The prompt keeps the Voting App pipeline description; it
is context, not validation.

**Twin runs as agent scenarios — 2026-12-09 (done):**
`backend/agent/evaluation.scenario_from_run` turns a frozen twin run into a
replay scenario with the recorded decision, posterior, probes, failed checks and
trace. It does not use the ground-truth label, so a wrong diagnosis stays
visible instead of becoming an answer key. The scorer checks the reply for the
decision, the leader's service and every quoted decimal.

`scripts/export_agent_scenarios.py` writes one scenario per valid evaluation
run, and `scripts/eval_agent.py --fixtures DIR` scores them. The current 15
exports abstain, because the stored evaluation runs used the old three-probe
model.

**T2 confirmation sandbox — 2026-12-09 (code, tests and live smoke):**
`backend/twin/confirmation.py` takes an abstained result, picks the strongest
suspects and reproduces each in its own fresh T1 sandbox. It compares the probe
pattern and reports only a single match as conclusive. A suspect with no
catalogued fault is reported, not guessed. The evidence is labelled and never
enters the likelihood update. `scripts/confirm_sandbox.py` requires
`--allow-fault-injection`.

Live smoke: the observed pattern came from one sandbox Redis stop (17 probes).
A controlled abstention scored `redis_process_stopped` at 0.445 and
`redis_service_degraded` at 0.30. A fresh sandbox reproduced
`redis_process_stopped` on 17 of 17 probes, reported `redis_service_degraded`
as `no_fault`, and the run was conclusive in 12.4 s with no sandbox left.
A genuine abstention from the demo lab is still rare: it diagnoses its six
catalogued faults with high confidence.

**T1 matched sandbox — 2026-12-09 (done: 17/17 healthy and fault parity):**
`backend/twin/topology.py` reads the real lab's services, image IDs, networks,
internal flags, restart policies, health checks and environment key names from
Docker and the manifest. `backend/twin/sandbox.py` generates
`infrasage-sbx-<id>` from that snapshot: same image IDs, commands, health checks
and network roles. Environment values come only from the declared
`lab/compose.yaml`, so no container value is read. Any other running key fails
closed. Each network keeps the real `internal` flag, and vote/result publish a
random loopback port, as the real lab does. The module starts one sandbox at a
time, waits, and removes it with volumes. A dirty residue is refused.

`backend/twin/parity.py` compares every probe outcome of two investigations.
Healthy parity: 19 of 19 outcomes equal on the real lab and the sandbox,
including `worker_redis_endpoint = correct` on both.
Fault parity: 18 of 18 equal, with `redis_process_stopped` at 0.9999 on both sides for `redis_process_stopped` in the sandbox and
`redis_stopped` in the demo lab. Both runs used a warm-up vote before
injection: a fresh worker keeps running when Redis stops, while an active one
exits. The worker log signature depends on recent log history, so both worker
logs must be clean before the comparison.

The injector now resolves the worker's shared network from redis, so it targets
any project and the revert still finds the network after the worker is
disconnected. Tests: `test_{topology,sandbox,sandbox_lifecycle,parity}.py`.

**Twin on the calibrated engine — 2026-12-08 (code and tests; no live run yet):**
`fix/clean-baseline` was merged into this branch. That brought in the pure
Core V1, 17 runtime-bound probes, the `no_fault` HEALTHY baseline, the calibrated model,
the LLM tools, the API and the watchdog. The changes:

- **Removed:** the old `backend/core/{collector_manager,diagnostic_adapter,collection_orchestrator}.py`,
  because they broke Core purity. Their replacements live in `backend/collectors/` and
  `lab/voting_app_diagnostics.py`.
- **Bridge rewritten:** `backend/api/investigate.py` keeps the twin contract and now:
  - resolves all five services and the networks by Compose labels;
  - binds every live probe;
  - adds `exhaustive=True` for calibration-split runs and `LabTarget.redis_host`. The runner
    captures that pre-fault Redis endpoint before injection, which fixes the "stopped Redis
    drops the connectivity test" limit below;
  - returns the full engine payload. The runner saves it as
    `experiments/runs/investigations/<run_id>.json`.
- **One estimator:** the α=1 likelihood aggregator is gone. `backend.twin.scoring.export_traces`
  converts verified runs for `backend.diagnosis.probability_estimator`.
- **Topology caveat:** the twin lab has one `back-tier` network, so both probe network roles
  map to it. Twin runs test how well the calibrated model transfers. Evaluate them on their own
  before deciding to merge them into the bundled model.
- **Pending:** twin calibration-split runs. They inject faults and need explicit approval. Older
  entries below describe the pre-merge engine.

**Twin transfer test — 2026-12-08 (live):**

- **Setup:** one evaluation-split run per catalogued fault (seed 421), using the launcher's
  stopping rules (at most 8 probes, threshold 0.80). Runs went one at a time with full teardown
  in between.
- **Validity:** all 6 runs were `valid`. Every injection was verified and reverted, and no
  containers were left behind.
- **Port clash:** the host already runs Netdata on 19999, so the twin's Netdata is published on
  `INFRASAGE_TWIN_NETDATA_PORT=19998`.

| Fault (label) | Decision | Top posterior | Result |
|---|---|---|---|
| `worker_process_stopped` | `worker_process_stopped` | 0.865 | correct |
| `redis_network_unreachable` (`worker_redis_network_failure`) | `worker_redis_network_failure` | 0.882 | correct |
| `redis_process_stopped` | abstain | `redis_process_stopped` 0.445 | safe abstain |
| `postgres_unavailable` (`postgres_process_stopped`) | abstain → `postgres_process_stopped` after fix 1 | `no_fault` 0.556 → 0.944 | safe abstain → correct |
| `connectivity_or_endpoint` (`worker_redis_endpoint_wrong`) | `no_fault` (HEALTHY) | 0.815 | latent misconfiguration; probe now reads `incorrect` |
| `other_unknown` (worker `kill -STOP`) | `no_fault` (HEALTHY) | 0.815 | **missed fault** |

Overall: 2 correct, 2 abstentions and 2 HEALTHY verdicts on faulted labs. There were no wrong
fault diagnoses.

Findings to carry forward:

1. **Probe failures that are really symptoms.** When db is stopped, `postgres_service_health`
   reports "Database container is not running" and `result_http_check` gets a connection reset.
   Both are recorded as acquisition failures, so they are kept out of the Bayesian update.
   The planner then used its 8 attempts without selecting `postgres_runtime_state`.
   **Fixed (HTTP):** HTTP checks now report every transport failure as `unreachable`: refused,
   reset mid-read, write or close errors, timeouts and malformed replies. That matches the
   calibrated demo-lab data, where `result_http_check` was `unreachable` in 10 of 10 runs with db
   stopped. An offline replay of this run on the real adapter, planner and engine reproduces the
   live abstention under the old mapping. Under the new mapping it diagnoses
   `postgres_process_stopped` at 0.944 after 5 probes. A health check on a stopped container
   deliberately stays unavailable, as for Redis: the runtime probe owns that fact, and counting it
   twice would double the evidence. **Confirmed live:** rerunning all 6 faults diagnosed
   `postgres_unavailable` as `postgres_process_stopped` at 0.944 after 5 probes. The other 5
   faults gave the same results as the first run, so this table now reads 3 correct, 1
   abstention and 2 HEALTHY verdicts on faulted labs.
2. **The worker's restart policy changes the Redis-stop pattern.** The twin's
   `restart: unless-stopped` keeps the worker `running` while Redis is down, but the calibrated
   demo lab had a crashed worker. The 8 selected probes did not include
   `worker_redis_connectivity` or `worker_error_signature`.
3. **A frozen process looks healthy.** A `SIGSTOP`ped worker is still `running` to Docker, and no
   probe measures pipeline progress (votes reaching db). That produced a false HEALTHY. A
   throughput probe, such as a vote round-trip or a db row count increasing, would cover this.
4. **The DNS override has no runtime effect.** This matches the earlier coupling finding: the
   worker keeps its open Redis connection. A HEALTHY verdict reflects what was observable, but the
   fault needs a reconnect step to be testable.
5. **The HEALTHY margin is thin.** Every HEALTHY verdict had exactly 0.815, the same value as the
   demo lab's healthy run. Small evidence changes flip HEALTHY and ABSTAIN.

The integration uses `lab/compose.twin.yaml` for the twin and `lab/compose.yaml`
for the demo lab. Native test outcomes are preserved by the public API; helpers
resolve locally; worker runtime checks and optional energy accounting use the
shared pipeline. The combined tests and live results are recorded below.
Isolation passes as a runtime check. Fault-symptom coupling records one miss:
`connectivity_or_endpoint` cannot break the worker's open Redis connection.

**Merge state — 2026-12-08 (done):** the branch was reconciled onto `main`.
`backend/api/investigate.py`, `core/orchestrator.py`, `backend/twin/runner/*`,
`backend/twin/scoring/aggregate.py`, `backend/twin/validation.py`, the lab
compose files, `infrasage.sh`, `pytest.ini` and `tests/test_live_investigation.py`
match `main`. The branch keeps the 2 live tests in `tests.yaml` and the trimmed
`requirements.txt`. `pytest -q` passes (755 tests).

**Live lab record — 2026-12-08:** the stack ran from `lab/compose.twin.yaml` and
`lab/docker-compose.infrasage.yml` as project `infrasage-lab`. `./test_twin.sh`
passed: the baseline vote landed, `redis_process_stopped` was injected and
reverted, run `redis_process_stopped-10000` has `lab_status: valid`, and the
stack tore down with no residue. `investigate(LabTarget())` on the healthy
stack returned:

| Test | Outcome | Status | Latency |
|---|---|---|---|
| `redis_runtime_state` | `running` | `completed` | 0 ms |
| `worker_runtime_state` | `running` | `completed` | 0 ms |
| `worker_redis_connectivity` | `connected` | `completed` | 1024 ms |

Both live tests now have a real lab record. The decision is `abstain` because
`experiments/aggregates/likelihoods.json` is `{}` in this merge. The Phase 6 row
below describes the pre-merge branch, not this state.

Known limit: `_probe_config` in `backend/api/investigate.py` returns `None` when
the Redis container has no network IP. A stopped Redis therefore removes
`worker_redis_connectivity` from the investigation, and the fault run above
records only the two runtime tests. Docker DNS may also fail to resolve a
stopped service. Resolve this before the connectivity test is trusted to detect
a stopped Redis.

**Product path — 2026-12-08:** `./infrasage.sh setup` and `start` created the
demo lab from the pinned official images. The synthetic vote reached PostgreSQL,
and the investigation ran the three live checks: Redis `running`, worker
`running`, worker-to-Redis `connected`. The decision was `ABSTAIN` with reason
"maximum test count reached", which the README documents. A second `start`
(manifest refresh) and `status` exited 0. With Redis stopped by hand,
`investigate` recorded Redis and worker `stopped`, skipped the TCP check, and
abstained with "no remaining usable tests". `start` restored the vote path.
`stop` removed the demo lab, its volumes and the manifest.

**Twin self-validation — 2026-12-08:** 6 of 7 checks pass.
- Pass: reproducibility (5 runs), reset correctness, injection verification
  (6 faults × 3 attempts), isolation, label separation, seed determinism.
- Fail with a recorded miss: fault-symptom coupling. Five faults stop votes
  reaching PostgreSQL and recover after the revert. `connectivity_or_endpoint`
  does not: the worker opens one Redis connection at startup and only re-resolves
  when that connection drops, so a DNS override cannot break an open connection.
  The check reports the miss and does not weaken its criterion. Fixing the fault
  needs a worker restart or a different injection, which is a catalogue change.

Isolation is now a runtime check. It inspects every published port (loopback
only), every container on a lab network (project-owned only), and one live
diagnosis (no ground-truth field).

The first suite run failed reproducibility because fixed validation run IDs hit
the write-once ground-truth store. Run IDs now carry a timestamp. It also failed
`other_unknown` because the chaos check started a new `docker exec` process
instead of reading the stopped PID 1. Both are fixed. The DNS revert and the
repair `dns_correct` check assumed the `172.18.` subnet; they now compare with
Redis's real lab address. Results are in `experiments/validation/`.

---

# Digital twin status

Phase tracker for `docs/DIGITAL_TWIN_DEVELOPMENT_GUIDE.md` §18. Update
this file when a phase passes: it is the handoff for the next coding session.

Host: this device (Docker 29.10.1, Compose v5.8.0). Lab data is capped by the
15 GiB ext4 loop mounted at `/var/lib/docker` (see `docs/LAB.md`).

## Phase 1 — scaffolding and pinned lab stack (done)

- `opencode.json`: ponytail plugin + MCP servers.
- `AGENTS.md`, `.gitignore`, `.env.example`, `requirements.txt`, `.venv/`.
- Lab vendored at `63e9150` (`lab/target.lock`); upstream compose kept verbatim,
  changes only in `lab/docker-compose.infrasage.yml`; ports loopback-only.
- `backend/api/investigate.py`: Q3 contract shim, still `NotImplementedError`.
- `backend/twin/catalogues/workloads.yaml`: timeouts + workload definition.

## Phase 2 — lab manager, workload, injector, ground truth (done 2026-11-13)

| §18 step | Artifact | Pass criterion | Result |
|---|---|---|---|
| 1 Lab manager | `backend/twin/runner/lab.py` | 5 × reset→baseline→down, no residue | **pass** (5/5) |
| 2 Workload | `backend/twin/workload/generator.py` | baseline vote within timeout, 10/10 | **pass** (10/10) |
| 3 Injector | `backend/twin/injector/injector.py` | injection verified, clean revert | **pass** (4/4 trials) |
| 4 Ground truth | `backend/twin/ground_truth/store.py`, `tests/test_isolation.py` | write-once `0600`, import guard | **pass** (unit tests) |

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 19 passed
```

- Step 1: real build + 5 cycles, `PASS: 5 clean cycles`, residue empty every time.
- Step 2: `10/10 baseline votes landed` (each a unique voter_id found in `votes`).
- Step 3: `redis_process_stopped` and `postgres_unavailable`, 2 trials each —
  `inject=verified`, symptom observed, `revert=verified`, stack healthy again.
- Step 4: label file is `0600` and refuses a second write; AST guard rejects any
  `backend.twin` import in `api/collectors/core/diagnosis/optimization/energy`.

Faults implemented: `docker_stop` / `docker_start` for `redis` and `db` only.

## Phase 3 — experiment runner (§18 step 5) (done 2026-11-14)

Do not start step 6 before step 5 passes.

1. `backend/twin/runner/experiment.py`: implement §8.1 steps 1–11 with a
   **stub diagnostic** (fixed answer; must not read the label). Reuse
   `lab.reset/check_baseline`, `injector.apply/revert`, `ground_truth.store`.
2. Per step: timeout from `workloads.yaml`, failure => `execution_status: error`
   and a run status (`invalid_baseline`, `injection_failed`, `dirty`, `error`);
   no silent retries (§8.2).
3. Ordering that tests must prove: label written after verified injection and
   before `investigate(...)`; `ground_truth_label` appears in the record only
   after the diagnosis is frozen (§8.1 steps 6–9).
4. Run record: build the §11 shape now (write it to `experiments/runs/<run_id>.json`);
   the formal JSON schema is §18 step 9.
5. One fault per run, one run at a time, `down -v` between runs; release the
   stack on every exit path.
6. Tests: fake docker CLI + local HTTP stub (see `backend/twin/tests/conftest.py`),
   stub diagnostic, assert `lab_status`, label timing, and teardown on failure.

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 26 passed
```

- `backend/twin/runner/experiment.py` wires §8.1 steps 2–11 (reset → baseline →
  warm-up → inject → label → investigate → freeze → score → revert → teardown →
  persist) with the fixed-answer stub from `backend/twin/runner/experiment.py`.
- Failures map to `invalid_baseline` / `injection_failed` / `error` / `dirty`;
  no silent retries.
- Label is written after verified injection and before `investigate(...)`; the
  run record only gains `ground_truth_label` + `scored` after the diagnosis is
  frozen.

## Phase 4 — real diagnostic entry point (done 2026-11-15)

1. `backend/api/investigate.py`: implemented `investigate(LabTarget) -> InvestigationResult`
   wiring catalogues, collectors, Bayesian engine, planner.
2. Diagnostic backend merged from teammate branch: catalogues, collectors, Bayesian,
   planner, orchestrator, diagnostic adapter.
3. Twin now calls real `investigate()` instead of stub.

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 26 passed
```

## Phase 5 — additional fault types (done 2026-11-15)

| Fault | Method | Target | Label | Verified |
|---|---|---|---|---|
| `worker_process_stopped` | `docker_stop` | worker | `worker_process_stopped` | ✅ |
| `redis_network_unreachable` | `network_partition` | worker | `worker_redis_network_failure` | ✅ |
| `connectivity_or_endpoint` | `dns_override` | worker | `worker_redis_endpoint_wrong` | ✅ |
| `other_unknown` | `chaos` (STOP/CONT) | worker | `other_unknown` | ✅ |

- Live tests enabled: `worker_runtime_state`, `worker_redis_connectivity` (Docker-backed)
- Injector extended with network partition, DNS override, chaos injection
- All 4 new faults: apply → verify → revert cycle works

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 26 passed
```

## Phase 6 — schema, aggregates, calibration/evaluation splits (done 2026-11-15)

| Artifact | Location | Status |
|---|---|---|
| Run record JSON schema | `experiments/schema/run_record.schema.json` | ✅ |
| All 17 run records validated | `experiments/runs/` | ✅ 17/17 valid |
| Per-fault aggregates | `experiments/aggregates/` | ✅ |
| Likelihood tables (smoothed) | `experiments/aggregates/likelihoods.json` | ✅ |
| Calibration/evaluation split | seed % 2 (even=cal, odd=eval) | ✅ |

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 26 passed
python -m backend.twin.scoring.aggregate  # aggregates generated
```

## Phase 7 — Repair validator (done 2026-11-15)

| Artifact | Location | Status |
|---|---|---|
| Repair catalogue | `backend/twin/catalogues/repairs.yaml` | ✅ 6 repairs |
| Repair validator | `backend/twin/repair/validator.py` | ✅ |
| All repairs tested with real lab | 6/6 faults → restored | ✅ |
| Unit tests | `backend/twin/tests/test_repair.py` | ✅ 6 passed |

Evidence:

```sh
.venv/bin/python -m pytest backend/twin/tests -q      # 32 passed
```

## Later phases (§18)

| Phase | Steps | Scope |
|---|---|---|
| 8 | 12 | Energy measurement after latency is reliable |
| 9 | 13 | Twin self-validation, results in `experiments/validation/` |

## Findings to carry forward

- **Worker cascade:** stopping `redis` or `db` makes the worker exit(1)
  (`worker/Program.cs` catches and returns). `worker/restart: unless-stopped` is
  now in the override, so a fault no longer kills the worker permanently. Manual
  `docker stop worker` (a future fault) is still respected.
- **`connectivity_or_endpoint` cannot be env-injected:** the worker hardcodes
  `Server=db` and `redis`; it needs DNS/`/etc/hosts` or network-level injection.
- **Override needs Compose ≥ 2.24:** `!override` replaces the base port list;
  Compose appends otherwise, exposing the lab on `0.0.0.0`.
- **Vote verification is the DB row, not the UI:** `result` renders counts over
  socket.io, so baseline polls `votes` in database `postgres` (table `votes`).
- **Do not run Docker as the agent's default user:** this session needs
  `sg docker -c '...'` until opencode is restarted after `usermod -aG docker`.
- **Storage cap:** 15 GiB at `/var/lib/docker`; containerd's root points at
  `/var/lib/docker/containerd` so images and build cache are inside the cap.
  `docker system df` before large builds; prune build cache if it fills.

## Out of scope until later

`frontend/`, upstream service source, and `backend/twin/repair/` (Phase 7).
