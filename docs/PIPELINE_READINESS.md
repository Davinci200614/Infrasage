# Pipeline readiness assessment

The original assessment below records the 15 November 2026 launcher runs.
The December 8 follow-up used the direct-engine experiment harness.

The pipeline starts and collects real evidence, but it is **not ready for reliable
automatic root-cause diagnosis**. These tests distinguish successful execution,
observed faults, and correct diagnosis. A successful shell exit is not proof of a
correct diagnosis.

## What was tested

Four controlled scenarios ran through the public `./infrasage.sh investigate`
command against the manifest-owned Docker Voting App. Each scenario started with
a verified vote reaching PostgreSQL. The harness injected the fault, captured
container state and diagnostic output, restored Redis/network/worker state, and
verified another vote reached PostgreSQL. No unrelated containers were targeted.

| Scenario | Collected evidence | Final decision | Assessment |
| --- | --- | --- | --- |
| Healthy | Redis running; worker TCP connected | ABSTAIN | Both supported checks passed; no explicit healthy verdict exists |
| Redis stopped | Redis stopped; TCP skipped because Redis has no current IP | ABSTAIN | Outage observed; Redis stopped leads at 53.2%, below the 95% threshold |
| Redis TCP listener disabled | Redis running; worker TCP refused | ABSTAIN | Failure observed; wrong endpoint leads at 42.3%, despite the known disabled listener |
| Worker disconnected from Redis network | Redis running; helper reports OS error 101, network unreachable | ABSTAIN | Network symptom is discarded as execution failure; only runtime evidence updates beliefs |

All four application restorations passed functional voting checks. None of the
three injected faults produced a root-cause diagnosis. These are individual runs,
not accuracy estimates or evidence of reliability across environments.

## Fixes made during this assessment

- The public launcher previously exited with `Cannot resolve the owned Redis-tier
  endpoint` during the Redis stop scenario. The launcher resolves the endpoint
  before looking up the TCP helper. If Redis has no current IP or the helper
  image is missing or outdated, the launcher runs the Redis runtime diagnostic
  alone and reports the TCP skip reason. TCP execution still requires a current
  source-verified helper image.
- The experiment runner now resolves a helper image tag to its immutable local
  image ID and verifies its build labels before injecting a fault. Previously a tag
  silently made TCP probing ineligible. Restoration remains available without the
  helper image.
- Added `--via-launcher` to the fault harness. Engine-only experiments retain a
  pre-fault IP and therefore could not expose the public launcher's IP dependency.
- Added regression coverage for absent/ambiguous endpoints, image resolution,
  helper validation, launcher failures, and restoration without a helper.

## Improvements in priority order

1. **Verify the reported findings live.** The CLI now presents verified observations,
   skipped checks and execution failures alongside the verdict. Verify the output
   for each controlled scenario, including runtime-only fallback.
2. **Verify the expanded socket vocabulary in the lab.** The source-validated
   helper now distinguishes DNS failure and network/host unreachable from TCP
   refusal and socket timeout. Rebuild the helper image before repeating the
   archived scenarios. Docker failures and overall helper deadlines remain
   execution failures.
3. **Validate the new discrimination against real faults.** The planner now has
   worker runtime and a canonical TCP Redis PING check. PING and worker TCP use
   distinct evidence groups. Synthetic verification covers listener failure,
   network loss and a supplied wrong endpoint. Automatic verification of the
   worker's configured endpoint, PostgreSQL checks, and vote-path diagnosis
   remain open. The functional vote still verifies the lab baseline and restoration.
4. **Revise the model's scope.** The current prior covers 15 fault hypotheses and
   has no explicit healthy state. Healthy checks redistribute probability toward
   unchecked failures. Model healthy operation and unknown faults deliberately,
   and handle cascading failures: Redis loss can also stop the worker. Preserve
   uncertainty about the initiating cause rather than assuming every symptom is
   an independent single failure.
5. **Expand independent calibration coverage.** Offline likelihood estimation
   and held-out replay are implemented. Collect unknown and wrong-endpoint
   controls and repeat across deployments, images, startup timing and fault
   duration. The live catalogue and energy estimates remain provisional.
6. **Add an operational lifecycle.** Continuous checks, incident triggers,
   timestamped persisted investigation traces, bounded retry policy, service
   shutdown, and usable status summaries are needed for ongoing operation. Keep
   duplicate/retried evidence from being counted twice. API/dashboard files remain
   placeholders; their implementation is separate work.

## Readiness gates

- A stopped Redis container is reported clearly even with no IP or TCP helper.
  Unit tests cover both fallbacks. The readiness gate is open until a live
  public-launcher run verifies the result with the helper image absent.
- Healthy operation produces a scoped health summary without implying that every
  untested component is healthy.
- Stopped Redis, disabled listener, wrong endpoint, and worker network loss have
  distinguishable evidence and expected integration-test outcomes.
- Every test verifies restoration and halts fault injection if restoration fails.
- Known probe failure modes appear explicitly in output rather than being treated
  as successful negative evidence.
- Repeated held-out experiments meet agreed diagnosis/false-alarm/latency targets;
  no such production targets or validation currently exist.

## December 8 calibration dataset

The local dataset has six runs per scenario, all from one project and image
set. All 24 investigations abstained and all restorations succeeded.

| Scenario | Verified outcomes across six runs | Unavailable attempts | Recorded leader |
| --- | --- | ---: | --- |
| Healthy | Redis and worker running, PING healthy, TCP connected | 0 | `postgres_process_stopped`, 17.46% |
| Redis stopped | Redis stopped ×6, worker stopped ×3 and running ×3, TCP timeout ×3 | 9 | `redis_process_stopped`, 64.95–73.50% |
| Redis port unavailable | Redis and worker running, PING unreachable, TCP refused | 0 | `redis_service_degraded`, 91.54% |
| Worker network interruption | Redis and worker running, PING healthy, TCP network unreachable | 0 | `worker_redis_network_failure`, 80.89% |

The nine unavailable attempts were six Redis PINGs when Redis was stopped and
three TCP probes when the worker was stopped. The other 87 attempts supplied
admitted evidence. The harness recorded no skipped or failed attempts and no DNS
errors. These direct-engine exports use `investigation.evidence_records` and
`investigation.rejected_evidence`; launcher summary fields are absent.

Three-fold replay ranked all 18 fault traces correctly with both catalogues.
The provisional/fitted multiclass Brier scores were 0.059391/0.133061 and the
log-loss values were 0.223429/0.385197. Both models abstained on all runs.
There were no false-positive diagnoses on the six healthy controls. The dataset
contains no unknown or wrong-endpoint runs. The fitted artifact updates 11 of
300 likelihood distributions and remains offline. Repeated signatures within the
same deployment limit what the held-out replay can establish.
See the [estimator options](MATHEMATICAL_ENGINE.md#offline-likelihood-calibration).

## Reproduce

Run only on the dedicated Voting App lab. Fault scenarios temporarily interrupt it.

```bash
./infrasage.sh setup
./infrasage.sh start
.venv/bin/python scripts/run_voting_app_experiments.py \
  --helper-image infrasage-tcp-probe:phase2b1 \
  --scenario all --allow-fault-injection --via-launcher \
  --output experiments/data/readiness-rerun
./infrasage.sh status
```

Emergency restoration of the ownership-checked lab, if a test is interrupted:

```bash
.venv/bin/python scripts/run_voting_app_experiments.py \
  --helper-image infrasage-tcp-probe:phase2b1 \
  --restore-only --allow-fault-injection
```

## Evidence

The final runs include raw launcher output, admitted/rejected evidence, posterior
history, verified injected state, and functional restoration:

- [Healthy](archive/experiments/readiness-2026-11-15/launcher-after/048a2aaebf6349b3a56870098aff25de-healthy.json)
- [Stopped Redis](archive/experiments/readiness-2026-11-15/launcher-after/6f532bb337304130a1e5ba697a38aa28-redis_stopped.json)
- [Disabled Redis listener](archive/experiments/readiness-2026-11-15/launcher-after/700621927c59498c844aed3e1a1e9dde-redis_port_unavailable.json)
- [Worker network interruption](archive/experiments/readiness-2026-11-15/launcher-after/405f6c5599414446a75c63a6bfe17689-worker_network_interruption.json)
- [Original public-launcher Redis-stop failure](archive/experiments/readiness-2026-11-15/launcher-before/cb65abe6b5864c13bd3bda47008e6698-redis_stopped.json)

The four initial engine-only artifacts in the parent evidence directory used an
image tag before the runner fix and skipped connectivity. They are retained for
audit and excluded from the final scenario results above.
